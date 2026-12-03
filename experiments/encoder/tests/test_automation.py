import json
import sqlite3
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

import automate
import intake
from dataset import digest
from model import tv_perturb,validation_view
from policy import apply_policy,fit_policy,validation_rows
import install_automation


@pytest.fixture
def library(tmp_path,monkeypatch):
    monkeypatch.setattr(intake,'now',lambda:'2026-12-03T00:00:00+00:00')
    con=sqlite3.connect(tmp_path/'goldfish-brain.db')
    con.executescript('''CREATE TABLE shows(show_id TEXT,status TEXT);
    CREATE TABLE characters(character_id TEXT,show_id TEXT,actor_name TEXT,actor_tmdb_id INTEGER);
    INSERT INTO shows VALUES('train-show','ready'),('future-show','ready');
    INSERT INTO characters VALUES('a','train-show','A',1),('b','future-show','B',2);''');con.close()
    (tmp_path/'eval/frames').mkdir(parents=True);(tmp_path/'eval/labels').mkdir()
    manifest={'_sha256':'frozen','seed':41,'references':[{'actor_id':'tmdb:1','show_id':'train-show','split':'train'}],
              'development_faces':[]}
    return tmp_path,manifest,tmp_path/'research/queue.json'


def frame(root,sid='train-show',episode=1,when='2026-12-04T00:00:00+00:00',raw=None):
    fid=str(uuid4());raw=raw or fid.encode();directory=root/'eval/frames'
    (directory/(fid+'.jpg')).write_bytes(raw)
    (directory/(fid+'.json')).write_text(json.dumps({'id':fid,'show_id':sid,'season':1,'episode':episode,
        'captured_at':when,'image_sha256':digest(raw)}))
    return fid


def label(root,fid,identity='a',complete=False,reveal=False):
    (root/'eval/labels'/(fid+'.jsonl')).write_text(json.dumps({'event':'label','revision':1,
        'prediction_revealed':reveal,'complete':complete,'faces':[{'identity':identity,'bbox':[0,0,10,10]}]})+'\n')


def test_intake_freezes_future_episode_roles_before_human_labels(library):
    root,m,path=library;intake.refresh_queue(root,m,path)
    fid=frame(root);before=intake.refresh_queue(root,m,path)['frames'][fid]
    label(root,fid)
    after=intake.refresh_queue(root,m,path)['frames'][fid]
    assert before['role']==after['role'] and after['status']=='labelled'
    assert after['eligible_faces']==1 and after['label_sha256']


def test_reserved_final_is_never_training_and_requires_complete_labels(library):
    root,m,path=library;intake.refresh_queue(root,m,path)
    fid=frame(root,sid='future-show');label(root,fid,identity='b')
    e=intake.refresh_queue(root,m,path)['frames'][fid]
    assert e['role']=='reserved_final' and e['status']=='final_needs_complete_labels'
    label(root,fid,identity='b',complete=True)
    assert intake.refresh_queue(root,m,path)['frames'][fid]['status']=='final_ready'
    assert automate.new_labels(intake.refresh_queue(root,m,path),{})['train_faces']==0


def test_historical_frames_and_revealed_labels_never_become_new_training(library):
    root,m,path=library
    old=frame(root,when='2026-12-01T00:00:00+00:00');label(root,old)
    intake.refresh_queue(root,m,path)
    new=frame(root,episode=2);label(root,new,reveal=True)
    q=intake.refresh_queue(root,m,path)
    assert q['frames'][old]['role']=='historical_development'
    assert q['frames'][new]['status']=='excluded_prediction_revealed'
    assert automate.new_labels(q,{})['train_faces']==0


def test_duplicate_episode_capture_and_tampering_are_blocked(library):
    root,m,path=library;intake.refresh_queue(root,m,path)
    a=frame(root,episode=1,raw=b'same');b=frame(root,episode=2,raw=b'same')
    label(root,a);label(root,b)
    q=intake.refresh_queue(root,m,path)
    assert q['frames'][a]['status']==q['frames'][b]['status']=='blocked_duplicate_episode'
    (root/'eval/frames'/(a+'.jpg')).write_bytes(b'changed')
    with pytest.raises(ValueError):intake.refresh_queue(root,m,path)


def test_deleted_frames_and_changed_labels_do_not_retrain_forever(library):
    root,m,path=library;intake.refresh_queue(root,m,path)
    fid=frame(root);label(root,fid)
    q=intake.refresh_queue(root,m,path);e=q['frames'][fid]
    assert all(v==0 for v in automate.new_labels(q,{fid:e['label_sha256']}).values())
    (root/'eval/frames'/(fid+'.json')).unlink()
    assert intake.refresh_queue(root,m,path)['frames'][fid]['status']=='deleted'


def test_policy_uses_unknowns_and_can_reject_an_ambiguous_high_score():
    rows=[{'score':.45,'margin':.2,'correct_top1':True,'unknown':False,'actor_id':'known','source':'known'},
          *[{'score':.6,'margin':.01,'correct_top1':False,'unknown':True,'actor_id':str(i),'source':str(i)} for i in range(5)]]
    policy=fit_policy(rows);scored=apply_policy(rows,policy)
    assert scored[0]['accepted'] and not any(r['accepted'] for r in scored[1:])
    assert policy['validation']['wrong_accepted']==0
    with pytest.raises(ValueError):fit_policy(rows[:2])


def test_winner_selection_ignores_development_numbers_and_prefers_baseline_on_tie():
    def result(b,c):
        return {'policies':{'baseline':{'validation':{'correct_accepted':b,'wrong_accepted':0}},
                            'candidate':{'validation':{'correct_accepted':c,'wrong_accepted':0}}},
                'development_accuracy':999}
    winner=automate.select_validation({'control':result(10,10),'tv':result(10,9)})
    assert winner['encoder']=='baseline' and winner['run']=='control'
    assert automate.select_validation({'control':result(10,10),'tv':result(10,11)})['run']=='tv'


def test_scheduled_checks_do_not_read_datasets_or_train_with_app_closed(tmp_path,monkeypatch):
    monkeypatch.setattr(automate,'app_ready',lambda:False)
    def forbidden(*a,**kw):pytest.fail('An inactive app must not start dataset work.')
    monkeypatch.setattr(automate,'load_manifest',forbidden)
    assert automate.cycle(tmp_path/'missing',tmp_path/'work',tmp_path,require_app=True)['state']=='waiting_for_app'


def test_augmentation_is_reproducible_and_does_not_mutate_source():
    image=np.arange(112*112*3,dtype=np.uint8).reshape(112,112,3);original=image.copy()
    assert np.array_equal(tv_perturb(image,42),tv_perturb(image,42))
    assert np.array_equal(image,original)
    for condition in ['clean','dark','compressed','shifted']:
        assert validation_view(image,condition).shape==image.shape


def test_per_user_scheduler_install_and_remove_preserve_private_artifacts(tmp_path,monkeypatch):
    root=tmp_path/'repo';python=root/'data/training/env/bin/python';python.parent.mkdir(parents=True);python.write_text('fixture')
    monkeypatch.setattr(install_automation,'ROOT',root)
    monkeypatch.setattr(Path,'home',lambda:tmp_path/'home')
    calls=[];monkeypatch.setattr(install_automation.subprocess,'run',lambda c,**kw:calls.append(c))
    install_automation.install()
    path=Path.home()/'Library/LaunchAgents'/(install_automation.LABEL+'.plist')
    import plistlib
    payload=plistlib.loads(path.read_bytes())
    assert payload['StartInterval']==900 and '--require-app' in payload['ProgramArguments']
    assert calls[-1][:2]==['launchctl','bootstrap']
    private=root/'data/training/automation/keep.txt';private.write_text('private research')
    install_automation.install(uninstall=True)
    assert not path.exists() and private.read_text()=='private research'


def test_validation_enrollment_never_uses_unknown_calibration_faces():
    arrays={'split':np.array(['train','train','validation','calibration_unknown']),
        'labels':np.array([0,1,0,-1]),'original':np.ones(4,dtype=bool),
        'source':np.array(['a','b','v','u']),'actor_id':np.array(['a','b','a','unknown']),
        'condition':np.array(['clean']*4)}
    vectors=np.array([[1.,0.],[0.,1.],[1.,0.],[.7,.7]])
    rows=validation_rows(arrays,vectors)
    assert len(rows)==2 and rows[0]['correct_top1'] and rows[1]['unknown']
    assert rows[1]['margin']==pytest.approx(0)


def test_changing_research_code_midcycle_blocks_publication():
    with pytest.raises(RuntimeError,match='source changed'):
        automate.check_sources({'source_hashes':{'model.py':'not-the-frozen-hash'}})
