#!/usr/bin/env python3
"""Epoch-based, isolated fine-tuning. Never changes the app model or gallery."""
from __future__ import annotations

import argparse
from datetime import datetime,timezone
import csv
import json
import os
from pathlib import Path
import platform
import random
import subprocess
import time

import cv2
import numpy as np
import torch
from torch.nn import functional as F

from dataset import crop_path,file_hash,load_manifest,write_json
from model import ArcFace,EmbeddingTail,FrozenPrefix,choose_device,export_tail,input_blob,perturb,tv_perturb,validation_view


def cache_features(root,manifest,base,out,augmentations=2,batch_size=8,profile='mild',stress_validation=False):
    prefix=FrozenPrefix(base);classes=sorted({r['actor_id'] for r in manifest['references'] if r['split']=='train'})
    pending=[]
    for i,row in enumerate(manifest['references']):
        split=row['split'];unknown=split=='calibration_unknown' or (stress_validation and split=='enrollment_only'
            and row['actor_id'] not in set(classes)|set(manifest['held_out_actors']))
        if split not in ('train','validation') and not unknown:continue
        if split=='train':pending.extend((i,v,'train') for v in range(1+augmentations))
        else:
            conditions=['clean','dark','compressed','shifted'] if stress_validation else ['clean']
            pending.extend((i,c,'calibration_unknown' if unknown else 'validation') for c in conditions)
    features=[];anchors=[];labels=[];splits=[];original=[];sources=[];conditions=[];actors=[];enrollment=[]
    torch_tail=EmbeddingTail.from_onnx(base).eval();worst_cos=1.;max_error=0.
    for start in range(0,len(pending),batch_size):
        chunk=pending[start:start+batch_size];images=[]
        for index,variant,split in chunk:
            row=manifest['references'][index];crop=cv2.imread(str(crop_path(root,row)))
            if crop is None or crop.shape!=(112,112,3):raise ValueError('Expected frozen aligned 112px face crops.')
            if split=='train' and variant:
                crop=(tv_perturb if profile=='tv' else perturb)(crop,int(row['crop_sha256'][:8],16)+variant+manifest['seed'])
            elif split!='train':crop=validation_view(crop,variant)
            images.append(crop)
            labels.append(classes.index(row['actor_id']) if split!='calibration_unknown' else -1)
            splits.append(split);original.append(variant==0 or variant=='clean')
            sources.append(row['source_sha256']);conditions.append(str(variant));actors.append(row['actor_id'])
            enrollment.append(row.get('enrollment',True))
        x,baseline=prefix(input_blob(images));features.append(x);anchors.append(baseline)
        with torch.no_grad():converted=torch_tail(torch.from_numpy(x)).numpy()
        cos=(converted*baseline).sum(1)/(np.linalg.norm(converted,axis=1)*np.linalg.norm(baseline,axis=1)).clip(1e-12)
        worst_cos=min(worst_cos,float(cos.min()));max_error=max(max_error,float(np.abs(converted-baseline).max()))
        print(json.dumps({'stage':'frozen_feature_cache','done':min(start+batch_size,len(pending)),
            'total':len(pending),'min_tail_parity_cosine':worst_cos}),flush=True)
    if worst_cos<.99999 or not np.isfinite(max_error):raise ValueError('PyTorch embedding tail does not reproduce pretrained ONNX output.')
    result={'features':np.concatenate(features),'anchors':np.concatenate(anchors),'labels':np.array(labels),
            'split':np.array(splits),'original':np.array(original),'source':np.array(sources),
            'condition':np.array(conditions),'actor_id':np.array(actors),'enrollment':np.array(enrollment)}
    np.savez(out/'frozen_features.npz',**result)
    return result,classes,{'minimum_cosine':worst_cos,'max_absolute_error':max_error}


def checkpoint(path,tail,head,epoch,config):
    temp=path.with_suffix('.tmp')
    torch.save({'schema_version':1,'epoch':epoch,'config':config,
        'tail':{k:v.detach().cpu().clone() for k,v in tail.state_dict().items()},
        'arcface_head':{k:v.detach().cpu().clone() for k,v in head.state_dict().items()}},temp)
    temp.chmod(0o600);temp.replace(path)


def fit(tail,head,arrays,out,config,device):
    torch.manual_seed(config['seed']);random.seed(config['seed']);np.random.seed(config['seed'])
    if device=='mps':torch.mps.manual_seed(config['seed'])
    x=torch.from_numpy(arrays['features']).to(device)
    y=torch.from_numpy(arrays['labels']).long().to(device)
    anchors=F.normalize(torch.from_numpy(arrays['anchors']).to(device),dim=1)
    train=np.flatnonzero(arrays['split']=='train');val=np.flatnonzero(arrays['split']=='validation')
    reference=np.flatnonzero((arrays['split']=='train')&arrays['original']&arrays.get('enrollment',np.ones(len(x),dtype=bool)))
    if not len(train) or not len(val):raise ValueError('Both training and validation photos are required.')
    tail.to(device);head.to(device)
    initial={k:v.detach().cpu().clone() for k,v in tail.state_dict().items()}
    opt=torch.optim.AdamW([{'params':tail.parameters(),'lr':config['encoder_lr']},
                          {'params':head.parameters(),'lr':config['head_lr']}],weight_decay=config['weight_decay'])
    scheduler=torch.optim.lr_scheduler.CosineAnnealingLR(opt,T_max=config['max_epochs'])
    rng=np.random.default_rng(config['seed']);history=[];best=float('inf');best_epoch=0;stale=0

    @torch.no_grad()
    def measure(indices):
        tail.eval();head.eval();indices=torch.as_tensor(indices,device=device)
        z=tail(x[indices]);arc=F.cross_entropy(head(z,y[indices]),y[indices])
        anchor=(1-F.cosine_similarity(z,anchors[indices],dim=1)).mean()
        train_z=F.normalize(tail(x[torch.as_tensor(reference,device=device)]),dim=1)
        ref_y=y[torch.as_tensor(reference,device=device)]
        centres=torch.stack([F.normalize(train_z[ref_y==c].mean(0),dim=0) for c in range(head.weight.shape[0])])
        accuracy=(F.normalize(z,dim=1)@centres.T).argmax(1).eq(y[indices]).float().mean()
        return {'arcface_loss':float(arc.cpu()),'anchor_loss':float(anchor.cpu()),'retrieval_top1':float(accuracy.cpu())}

    baseline=measure(val);best=baseline['arcface_loss']
    checkpoint(out/'best.pt',tail,head,0,config)
    history.append({'epoch':0,'train_arcface_loss':None,'train_anchor_loss':None,'val_arcface_loss':best,
                    'val_retrieval_top1':baseline['retrieval_top1'],'encoder_lr':config['encoder_lr'],'seconds':0.})
    for epoch in range(1,config['max_epochs']+1):
        started=time.monotonic();tail.train();head.train();loss_sum=anchor_sum=0.;count=0
        order=rng.permutation(train)
        for start in range(0,len(order),config['batch_size']):
            index=torch.as_tensor(order[start:start+config['batch_size']],device=device)
            opt.zero_grad(set_to_none=True)
            z=tail(x[index]);arc=F.cross_entropy(head(z,y[index]),y[index])
            anchor=(1-F.cosine_similarity(z,anchors[index],dim=1)).mean()
            loss=arc+config['anchor_weight']*anchor
            if not torch.isfinite(loss):raise ValueError('Non-finite training loss; experiment stopped.')
            loss.backward();torch.nn.utils.clip_grad_norm_(list(tail.parameters())+list(head.parameters()),5.)
            opt.step();n=len(index);count+=n;loss_sum+=float(arc.detach().cpu())*n;anchor_sum+=float(anchor.detach().cpu())*n
        validation=measure(val)
        record={'epoch':epoch,'train_arcface_loss':loss_sum/count,'train_anchor_loss':anchor_sum/count,
            'val_arcface_loss':validation['arcface_loss'],'val_retrieval_top1':validation['retrieval_top1'],
            'encoder_lr':opt.param_groups[0]['lr'],'seconds':time.monotonic()-started}
        history.append(record);print(json.dumps(record),flush=True)
        # Relative tolerance remains meaningful when a pretrained model's loss is already near zero.
        if validation['arcface_loss']<best-max(1e-12,abs(best)*config['min_delta']):
            best=validation['arcface_loss'];best_epoch=epoch;stale=0;checkpoint(out/'best.pt',tail,head,epoch,config)
        else:stale+=1
        scheduler.step()
        write_json(out/'history.json',history)
        checkpoint(out/'last.pt',tail,head,epoch,config)
        if stale>=config['patience']:break
    delta=float(torch.linalg.vector_norm(tail.linear.weight.detach().cpu()-initial['linear.weight']))
    if delta<=0 or not np.isfinite(delta):raise ValueError('Encoder weights did not receive a real finite update.')
    export_tail(config['base_model'],tail,out/'last.onnx')
    best_state=torch.load(out/'best.pt',map_location='cpu',weights_only=True)
    best_tail=EmbeddingTail.from_onnx(config['base_model']);best_tail.load_state_dict(best_state['tail'])
    export_tail(config['base_model'],best_tail,out/'best.onnx')
    result={'epochs_completed':history[-1]['epoch'],'best_epoch':best_epoch,'early_stopped':history[-1]['epoch']<config['max_epochs'],
        'initial_validation_arcface_loss':baseline['arcface_loss'],'best_validation_arcface_loss':best,
        'initial_validation_retrieval_top1':baseline['retrieval_top1'],
        'last_validation_retrieval_top1':history[-1]['val_retrieval_top1'],
        'encoder_weight_delta_l2':delta,'trainable_encoder_parameters':sum(p.numel() for p in tail.parameters()),
        'trainable_classifier_parameters':sum(p.numel() for p in head.parameters()),'deployed':False,
        'best_model_sha256':file_hash(out/'best.onnx'),'last_model_sha256':file_hash(out/'last.onnx')}
    write_json(out/'training_summary.json',result)
    with (out/'history.csv').open('w',newline='') as f:
        writer=csv.DictWriter(f,fieldnames=list(history[0]));writer.writeheader();writer.writerows(history)
    return result,history


def plot(history,path):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig,axes=plt.subplots(1,2,figsize=(11,4),layout='constrained')
    xs=[h['epoch'] for h in history]
    axes[0].plot(xs,[h['train_arcface_loss'] for h in history],label='Training')
    axes[0].plot(xs,[h['val_arcface_loss'] for h in history],label='Validation')
    axes[0].set(xlabel='Epoch',ylabel='ArcFace cross-entropy',title='Learning curves');axes[0].legend()
    axes[1].plot(xs,[100*h['val_retrieval_top1'] for h in history],color='#245a8d')
    axes[1].set(xlabel='Epoch',ylabel='Top-1 (%)',title='Held-out reference-photo validation',ylim=(0,101))
    for ax in axes:ax.grid(alpha=.2)
    fig.suptitle('Embedding-layer fine-tuning pilot — validation is not real-frame test accuracy',fontsize=10)
    fig.savefig(path,dpi=180);fig.savefig(Path(path).with_suffix('.svg'));plt.close(fig)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',type=Path,required=True);p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--base-model',type=Path);p.add_argument('--epochs',type=int,default=20)
    p.add_argument('--batch-size',type=int,default=16);p.add_argument('--patience',type=int,default=5)
    p.add_argument('--device',choices=['auto','cpu','mps'],default='auto')
    p.add_argument('--profile',choices=['mild','tv'],default='mild')
    p.add_argument('--stress-validation',action='store_true')
    a=p.parse_args()
    if not 1<=a.epochs<=100 or not 1<=a.batch_size<=128 or not 1<=a.patience<=100:p.error('Invalid epoch/batch/patience range.')
    if a.out_dir.exists():p.error('Use a fresh run directory; no existing artifacts are overwritten.')
    manifest=load_manifest(a.dataset);base=a.base_model or Path(manifest['base_model_path'])
    if file_hash(base)!=manifest['base_model_sha256']:p.error('Pretrained model hash changed.')
    a.out_dir.mkdir(parents=True,mode=0o700)
    device=choose_device(a.device);torch.set_num_threads(2)
    config={'schema_version':1,'seed':manifest['seed'],'max_epochs':a.epochs,'batch_size':a.batch_size,
        'patience':a.patience,'min_delta':.0001,'encoder_lr':.000005,'head_lr':.001,
        'weight_decay':.0001,'anchor_weight':.5,'arcface_margin':.2,'arcface_scale':32.,
        'optimizer':'AdamW','scheduler':'CosineAnnealingLR','train_augmentations_per_source':2,
        'base_model':str(base.resolve()),'base_model_sha256':file_hash(base),
        'dataset_manifest_sha256':manifest['_sha256'],'device':device,
        'python':platform.python_version(),'torch':str(torch.__version__),'deterministic_bitwise_guarantee':False,
        'started_at':datetime.now(timezone.utc).isoformat(),
        'augmentation_profile':a.profile,'stress_validation':a.stress_validation,
        'selection':'minimum reference-photo validation ArcFace loss; real development frames never select epochs',
        'early_stopping_delta_policy':'relative fraction of best validation loss, with 1e-12 absolute floor',
        'scope':'fine-tuned existing embedding Gemm and final BN affine parameters; convolutional weights/statistics frozen'}
    write_json(a.out_dir/'config.json',config)
    (a.out_dir/'environment.txt').write_text(subprocess.check_output([__import__('sys').executable,'-m','pip','freeze'],text=True))
    arrays,classes,parity=cache_features(a.dataset,manifest,base,a.out_dir,profile=a.profile,stress_validation=a.stress_validation)
    write_json(a.out_dir/'classes.json',classes);write_json(a.out_dir/'pretrained_parity.json',parity)
    tail=EmbeddingTail.from_onnx(base)
    centres=[]
    for c in range(len(classes)):
        values=arrays['anchors'][(arrays['labels']==c)&(arrays['split']=='train')&arrays['original']]
        centres.append(values.mean(0))
    head=ArcFace(torch.from_numpy(np.stack(centres)),margin=config['arcface_margin'],scale=config['arcface_scale'])
    result,history=fit(tail,head,arrays,a.out_dir,config,device)
    plot(history,a.out_dir/'learning_curves.png')
    print(json.dumps(result,indent=2))


if __name__=='__main__':main()
