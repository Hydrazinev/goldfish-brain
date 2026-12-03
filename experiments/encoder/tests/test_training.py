from pathlib import Path
import json

import numpy as np
import onnx
from onnx import helper,numpy_helper,TensorProto
import pytest
import torch
from torch.nn import functional as F

from dataset import crop_path,digest,file_hash,partition,source_groups
from model import ArcFace,EmbeddingTail,FrozenPrefix,export_tail
from train import fit


def tiny_model(path):
    rng=np.random.default_rng(2)
    values={'w':rng.normal(size=(3,4)).astype(np.float32),'b':np.zeros(3,np.float32),
        'scale':np.ones(3,np.float32),'offset':np.zeros(3,np.float32),
        'mean':np.zeros(3,np.float32),'var':np.ones(3,np.float32)}
    nodes=[helper.make_node('Flatten',['x'],['features'],axis=1),
           helper.make_node('Gemm',['features','w','b'],['z'],transB=1),
           helper.make_node('BatchNormalization',['z','scale','offset','mean','var'],['out'],epsilon=1e-5)]
    graph=helper.make_graph(nodes,'fixture',[helper.make_tensor_value_info('x',TensorProto.FLOAT,['batch',1,2,2])],
        [helper.make_tensor_value_info('out',TensorProto.FLOAT,['batch',3])],
        initializer=[numpy_helper.from_array(v,n) for n,v in values.items()])
    m=helper.make_model(graph,opset_imports=[helper.make_opsetid('',11)]);m.ir_version=7
    onnx.save(m,str(path));return path


def test_pretrained_torch_tail_matches_onnx_and_export_preserves_baseline(tmp_path):
    path=tiny_model(tmp_path/'base.onnx');before=file_hash(path)
    x=np.random.default_rng(1).normal(size=(4,1,2,2)).astype(np.float32)
    features,baseline=FrozenPrefix(path)(x)
    tail=EmbeddingTail.from_onnx(path)
    with torch.no_grad():actual=tail(torch.from_numpy(features)).numpy()
    np.testing.assert_allclose(actual,baseline,rtol=1e-5,atol=1e-5)
    with torch.no_grad():tail.linear.bias.add_(.1)
    export_tail(path,tail,tmp_path/'changed.onnx')
    assert file_hash(path)==before
    assert not np.allclose(FrozenPrefix(tmp_path/'changed.onnx')(x)[1],baseline)


def test_arcface_applies_margin_only_to_target_and_backpropagates():
    head=ArcFace(torch.eye(3),margin=.2,scale=32)
    z=torch.tensor([[1.,.2,.1],[.1,1.,.2]],requires_grad=True);labels=torch.tensor([0,1])
    plain=head(z);margin=head(z,labels)
    assert torch.all(margin[range(2),labels]<plain[range(2),labels])
    assert torch.allclose(margin[0,1:],plain[0,1:])
    F.cross_entropy(margin,labels).backward()
    assert torch.isfinite(z.grad).all() and float(z.grad.abs().sum())>0


def test_real_epoch_steps_change_encoder_weights_and_export_loadable_checkpoints(tmp_path):
    base=tiny_model(tmp_path/'base.onnx');tail=EmbeddingTail.from_onnx(base)
    x=np.array([[1.,0,0,0],[.8,.1,0,0],[0,1,0,0],[.1,.8,0,0],[.9,.05,0,0],[.05,.9,0,0]],np.float32)
    with torch.no_grad():anchors=tail(torch.from_numpy(x)).numpy()
    labels=np.array([0,0,1,1,0,1]);split=np.array(['train']*4+['validation']*2)
    centres=torch.from_numpy(np.stack([anchors[:2].mean(0),anchors[2:4].mean(0)]))
    head=ArcFace(centres);out=tmp_path/'run';out.mkdir()
    config={'seed':41,'encoder_lr':.001,'head_lr':.01,'weight_decay':.0001,'max_epochs':2,
        'batch_size':2,'anchor_weight':.5,'patience':3,'min_delta':.0001,'base_model':str(base)}
    means=tail.norm.running_mean.clone()
    result,history=fit(tail,head,{'features':x,'anchors':anchors,'labels':labels,'split':split,
        'original':np.ones(6,dtype=bool)},out,config,'cpu')
    assert result['epochs_completed']==2 and result['encoder_weight_delta_l2']>0
    assert [h['epoch'] for h in history]==[0,1,2]
    assert torch.equal(tail.norm.running_mean,means)
    assert torch.load(out/'last.pt',weights_only=True)['epoch']==2
    assert len(FrozenPrefix(out/'best.onnx')(x.reshape(-1,1,2,2))[1])==6
    assert result['deployed'] is False


def photos(actor,show):
    hashes=[0xF10021ACD33870E9,0x2309E13FA083C27B,0x7A8001F2BCDE9523,0xA56130CE48F7B290]
    return [{'actor_id':actor,'show_id':show,'character_id':actor,'source_sha256':actor+str(i),'dhash':h}
            for i,h in enumerate(hashes)]


def test_actor_holdout_follows_same_person_across_shows_and_groups_source_photos():
    rows=photos('a','training')+photos('b','training')+photos('held','training')+photos('held','held-show')
    result=partition(rows,['held-show'],{'held'})
    assert not any(r['actor_id']=='held' and r['split']!='enrollment_only' for r in result)
    a={r['source_sha256'] for r in result if r['split']=='train'}
    b={r['source_sha256'] for r in result if r['split']=='validation'}
    assert a and b and not a&b
    assert result==partition(rows,['held-show'],{'held'})


def test_near_duplicate_photos_remain_one_group():
    a=photos('a','show')[0];b={**a,'source_sha256':'other','dhash':a['dhash']^3}
    assert len(source_groups([a,b]))==1


def test_frozen_crop_rejects_tampering_traversal_and_symlinks(tmp_path):
    f=tmp_path/'crop.png';f.write_bytes(b'fixture')
    row={'crop':'crop.png','crop_sha256':file_hash(f)}
    assert crop_path(tmp_path,row)==f
    f.write_bytes(b'changed')
    with pytest.raises(ValueError):crop_path(tmp_path,row)
    with pytest.raises(ValueError):crop_path(tmp_path,{'crop':'../elsewhere','crop_sha256':''})
    (tmp_path/'link.png').symlink_to(f)
    with pytest.raises(ValueError):crop_path(tmp_path,{'crop':'link.png','crop_sha256':file_hash(f)})
