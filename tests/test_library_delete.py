"""Show deletion uses only temporary rows/files; protects other shows and independent captures."""
import json
from types import SimpleNamespace
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
import api_routes,config_store,show_library
import role_sources,recall
from database import CharacterDB
from test_api import FakeKeys,FakeRunner


@pytest.fixture
def library(tmp_path):
    data=tmp_path/'data';data.mkdir()
    db=CharacterDB(data/'fixture.db')
    for sid in ('one','other'):
        db.add_show(sid,sid.title(),tmdb_id=123 if sid=='one' else 456)
        db.update_show_status(sid,'ready')
        db.add_character(sid+'-person',sid,sid.title()+' Person',first_season=1,first_episode=1)
        db.replace_user_arcs(sid+'-person',[{'season':1,'episode':1,'current_arc':'My edited note for '+sid}],'My biography')
        db.store_episode_sources(sid,[{'season':1,'episode':1,'overview':sid+' arrives.'}])
        db.save_story_role(sid+'-person',1,1,'Station doctor for '+sid)
        url='https://en.wikipedia.org/wiki/Fixture#ep1';text=sid+' Person is the doctor.'
        db.store_role_sources(sid,[{'source_id':role_sources.source_id(sid,1,1,url),'season':1,'episode':1,
            'source_url':url,'overview':text,'source_sha256':recall.digest(text),'revision':123}])
        folder=data/'shows'/sid;folder.mkdir(parents=True);(folder/'embeddings.faiss').write_bytes(sid.encode())
    for folder in ('eval','feedback'):
        path=data/folder;path.mkdir();(path/'keep.jpg').write_bytes(b'private-test-data')
    config=data/'config.json'
    config_store.update_config(config,{'show_id':'one','season':2,'episode':3,
        'positions':{'one':{'season':2,'episode':3},'other':{'season':1,'episode':2}},'buddy':{'name':'Alex'}})
    runner=FakeRunner();unloaded=[]
    app=FastAPI();api_routes.install(app,api_routes.ApiDeps(config_path=config,env_path=data/'.env',
        get_db=lambda:db,keystore=FakeKeys(TMDB_API_KEY='fixture'),key_check=None,runner=runner,
        tmdb_get=lambda *a:{},permissions=lambda:{},data_dir=data,on_show_deleted=unloaded.append))
    yield SimpleNamespace(db=db,data=data,config=config,runner=runner,unloaded=unloaded,
                          client=TestClient(app,base_url='http://127.0.0.1:8000'))
    db.close()


def remove(env,sid='one',confirmation=None):
    return env.client.request('DELETE','/api/shows/'+sid,json={'confirmation':sid if confirmation is None else confirmation})


def test_delete_current_show_removes_its_rows_gallery_and_position_only(library):
    e=library
    assert remove(e).status_code==200
    assert e.db.get_show('one') is None and e.db.get_character('one-person') is None
    assert e.db.get_user_arcs('one-person')==[] and e.db.get_episode_sources('one')==[]
    assert e.db.get_story_role_before('one-person',9,9) is None
    assert e.db.get_story_role_before('other-person',9,9)['text']=='Station doctor for other'
    assert e.db.get_role_sources('one',(9,9))==[]
    assert e.db.get_role_sources('other',(9,9))[0]['overview']=='other Person is the doctor.'
    assert not (e.data/'shows/one').exists()
    assert (e.data/'shows/other/embeddings.faiss').read_bytes()==b'other'
    assert e.db.get_user_arcs('other-person')[0]['current_arc']=='My edited note for other'
    cfg=json.loads(e.config.read_text())
    assert cfg['show_id'] is None and 'one' not in cfg['positions']
    assert cfg['positions']['other']=={'season':1,'episode':2} and cfg['buddy']=={'name':'Alex'}
    assert (e.data/'eval/keep.jpg').exists() and (e.data/'feedback/keep.jpg').exists()
    assert e.unloaded==['one']
    state=e.client.get('/api/state').json()
    assert state['current']['show_id'] is None
    assert [s['show_id'] for s in state['shows']]==['other']
    assert e.client.post('/api/position',json={'show_id':'one','season':1,'episode':1}).status_code==404


def test_delete_noncurrent_show_preserves_active_position(library):
    assert remove(library,'other').status_code==200
    cfg=json.loads(library.config.read_text())
    assert (cfg['show_id'],cfg['season'],cfg['episode'])==('one',2,3)


def test_cancellation_or_wrong_confirmation_does_not_delete(library):
    assert remove(library,confirmation='other').status_code==400
    assert library.db.get_show('one') and (library.data/'shows/one').exists()
    assert not library.unloaded


def test_broken_config_rolls_back_notes_and_gallery(library):
    library.config.write_text('{broken')
    assert remove(library).status_code==409
    assert library.config.read_text()=='{broken'
    assert library.db.get_user_arcs('one-person')[0]['current_arc']=='My edited note for one'
    assert library.db.get_role_sources('one',(9,9))[0]['overview']=='one Person is the doctor.'
    assert (library.data/'shows/one/embeddings.faiss').exists()
    assert not library.unloaded


def test_config_write_failure_rolls_back_database_and_gallery(library,monkeypatch):
    original=library.config.read_bytes()
    def fail(*a):raise OSError('fixture disk failure')
    monkeypatch.setattr(config_store,'_write_atomic',fail)
    assert remove(library).status_code==500
    assert library.db.get_show('one')
    assert (library.data/'shows/one/embeddings.faiss').exists()
    assert library.config.read_bytes()==original


def test_running_setup_blocks_delete(library):
    library.runner._status={'show_id':'one','state':'running'}
    assert remove(library).status_code==409
    assert library.db.get_show('one') and (library.data/'shows/one').exists()


def test_symlink_gallery_is_not_followed_or_deleted(library,tmp_path):
    import shutil
    folder=library.data/'shows/one';shutil.rmtree(folder)
    outside=tmp_path/'outside';outside.mkdir();(outside/'keep').write_text('keep')
    folder.symlink_to(outside,target_is_directory=True)
    assert remove(library).status_code==400
    assert (outside/'keep').read_text()=='keep' and library.db.get_show('one')


def test_delete_missing_show_is_safe_and_does_not_unload_other_shows(library):
    assert remove(library,'missing').status_code==404
    assert not library.unloaded and library.db.get_show('one')


def test_path_traversal_is_rejected_before_any_mutation(library):
    with pytest.raises(ValueError):
        show_library.delete_show(library.db,library.config,library.data,library.runner,'../other')
    assert library.db.get_show('other')
