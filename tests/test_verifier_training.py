import numpy as np
import pytest
import verifier_training as training


def rows():
    result=[]
    for episode in range(1,4):
        for index in range(8):
            y=index%2
            result.append({'frame_id':f'{episode}-{index}','image_sha256':f'hash-{episode}-{index}',
                'group':f's:E{episode}','show_id':'s','features':[.3+.4*y+.005*index,.03+.2*y],
                'correct':y})
    return result


def test_episode_split_and_scaling_do_not_use_test_data():
    data=rows();train,test=training.split(data)
    assert not {r['group'] for r in train}&{r['group'] for r in test}
    model=training.fit(train)
    changed=[dict(r,features=[100,100]) for r in test]
    again=training.fit(train)
    assert model['mean']==again['mean']
    assert np.allclose(model['mean'],np.mean([r['features'] for r in train],axis=0))
    assert changed[0]['features']!=train[0]['features']


def test_training_learns_a_verifier_and_stays_offline_from_app():
    model,report=training.run(rows())
    assert model['converged'] and model['iterations']<=50
    assert report['training']['log_loss']<np.log(2)
    assert report['test_verifier']['wrong_accepted']==0
    assert report['deployment_recommended'] is False


def test_single_class_and_duplicate_test_images_are_rejected():
    with pytest.raises(ValueError):training.fit([dict(r,correct=1) for r in rows()])
    data=rows()
    for r in data:r['image_sha256']='same-image'
    with pytest.raises(ValueError,match='leakage'):training.split(data)


def test_dataset_uses_one_target_per_labelled_face_and_excludes_exposure(tmp_path):
    import config_store,eval_store
    cfg=tmp_path/'config.json';config_store.update_config(cfg,{'eval_mode':True})
    def capture(raw):
        return eval_store.save_capture(tmp_path,cfg,raw,100,100,{'show_id':'s','season':1,'episode':1,
            'thresholds':{'detector':.5},'gallery':{'character_ids':['a','b']},'faces':[
                {'bbox':[0,0,10,10],'detector_confidence':.9,'candidates':[
                    {'character_id':'a','score':.7},{'character_id':'b','score':.4}]}]})
    fid=capture(b'first-fake-image')
    body={'base_revision':0,'faces':[{'bbox':[0,0,10,10],'identity':'a'}],'complete':False}
    eval_store.append_event(tmp_path,cfg,fid,body)
    revealed=capture(b'second-fake-image')
    eval_store.append_event(tmp_path,cfg,revealed,{'base_revision':0},reveal=True)
    eval_store.append_event(tmp_path,cfg,revealed,{**body,'base_revision':1})
    data,excluded=training.dataset(tmp_path)
    assert len(data)==1 and data[0]['correct']==1 and data[0]['complete_frame'] is False
    assert np.allclose(data[0]['features'],[.7,.3])
    assert excluded['revealed_frames']==1
    eval_store.frame_path(tmp_path,fid,'.jpg').write_bytes(b'changed')
    with pytest.raises(ValueError,match='changed'):training.dataset(tmp_path)
