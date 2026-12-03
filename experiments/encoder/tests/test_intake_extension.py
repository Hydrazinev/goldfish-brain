import json
from pathlib import Path
import sqlite3
from uuid import uuid4

import cv2
import numpy as np
import pytest

from dataset import file_hash,load_manifest,write_json
from extend_dataset import extend
from intake import read_label


def fixture(tmp_path):
    data=tmp_path/'data';data.mkdir()
    con=sqlite3.connect(data/'goldfish-brain.db')
    con.executescript('''CREATE TABLE shows(show_id TEXT,status TEXT);
        CREATE TABLE characters(character_id TEXT,show_id TEXT,actor_name TEXT,actor_tmdb_id INTEGER);
        INSERT INTO shows VALUES('train','ready');
        INSERT INTO characters VALUES('a','train','A',1);''');con.close()
    (data/'eval/frames').mkdir(parents=True);(data/'eval/labels').mkdir()
    base=tmp_path/'base';(base/'crops').mkdir(parents=True)
    (base/'w600k_r50.onnx').write_bytes(b'encoder fixture')
    (base/'det_10g.onnx').write_bytes(b'detector fixture')
    refs=[]
    for i,split in enumerate(['train','validation']):
        p=base/'crops'/f'{i}.png';cv2.imwrite(str(p),np.full((112,112,3),20+i,np.uint8))
        refs.append({'actor_id':'tmdb:1','show_id':'train','split':split,'source_sha256':str(i),
            'crop':'crops/'+p.name,'crop_sha256':file_hash(p)})
    m={'schema_version':1,'seed':41,'references':refs,'development_faces':[],
        'held_out_actors':[],'held_out_shows':[],'base_model_path':str(base/'w600k_r50.onnx'),
        'base_model_sha256':file_hash(base/'w600k_r50.onnx'),'detector_sha256':file_hash(base/'det_10g.onnx')}
    write_json(base/'manifest.json',m);m=load_manifest(base)
    entries={}
    for i,role in enumerate(['train','validation']):
        fid=str(uuid4());p=data/'eval/frames'/(fid+'.jpg')
        cv2.imwrite(str(p),np.full((112,112,3),80+10*i,np.uint8))
        label={'event':'label','revision':1,'prediction_revealed':False,
            'faces':[{'identity':'a','bbox':[0,0,50,50]}]}
        (data/'eval/labels'/(fid+'.jsonl')).write_text(json.dumps(label)+'\n')
        entries[fid]={'role':role,'status':'labelled','image_sha256':file_hash(p),'show_id':'train',
            'group':f'train:S1E{i+1}','label_sha256':read_label(data,fid)[1]}
    # No image or label exists for this final entry. Any attempted access must fail the test.
    entries[str(uuid4())]={'role':'reserved_final','status':'final_ready'}
    q=tmp_path/'queue.json';write_json(q,{'base_dataset_sha256':m['_sha256'],'training_actors':['tmdb:1'],'frames':entries})
    return data,base,q


class Detector:
    def detect(self,image):return np.array([[0,0,50,50,.99]]),np.zeros((1,5,2))


def test_human_scene_intake_keeps_episode_roles_and_never_opens_reserved_final(tmp_path):
    data,base,queue=fixture(tmp_path)
    result=extend(base,data,queue,tmp_path/'extended',lambda _:Detector(),
        lambda image,*a,**kw:cv2.resize(image,(112,112)),lambda predicted,truth:{0:0})
    assert result['train']==1 and result['validation']==1
    m=load_manifest(tmp_path/'extended')
    added=[r for r in m['references'] if r.get('label_source')=='human_labelled_scene']
    assert len(added)==2 and all(r['enrollment'] is False for r in added)
    assert m['automated_scene_intake']['reserved_final_used'] is False


def test_scene_intake_refuses_changed_human_labels(tmp_path):
    data,base,queue=fixture(tmp_path)
    journal=next((data/'eval/labels').glob('*.jsonl'));content=json.loads(journal.read_text());content['revision']=2
    journal.write_text(json.dumps(content)+'\n')
    with pytest.raises(ValueError,match='Labels changed'):
        extend(base,data,queue,tmp_path/'extended',lambda _:Detector(),lambda image,*a,**kw:image,
            lambda predicted,truth:{0:0})
