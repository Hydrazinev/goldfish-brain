"""Source-backed recall: no model, network, real database or fabricated examples presented as facts."""
import base64
import hashlib
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient

from database import CharacterDB
import recall


@pytest.fixture
def library(tmp_path):
    db = CharacterDB(tmp_path/'fixture.db')
    db.add_show('fixture','Fictional fixture',tmdb_id=123)
    db.update_show_status('fixture','ready')
    for cid,name,first in [('maya','Maya Reed',1),('alex','Alex Lane',1),('ben','Ben Stone',5)]:
        db.add_character(cid,'fixture',name,first_season=1,first_episode=first,
                         relationship_summary='Unverified legacy biography')
        db.add_character_arc(cid,1,first,status='alive',current_arc='Legacy AI claim')
    yield db
    db.close()


GUIDE = [
    {'season':1,'episode':1,'name':'Arrival','overview':'Maya and Alex recover the bag at the station.'},
    {'season':1,'episode':2,'name':'Decision','overview':'Maya returns the bag. Alex waits outside.'},
    {'season':1,'episode':3,'name':'Later','overview':'Maya reveals the secret to Alex.'},
]


def test_only_exact_completed_episode_evidence_is_shown(library):
    library.store_episode_sources('fixture',GUIDE)
    result=recall.for_character(library,library.get_character('maya'),1,3)
    assert result['previously'][0]['quote']==GUIDE[1]['overview']
    assert result['previously'][0]['episode']==2
    assert 'secret' not in str(result)
    quote=result['previously'][0]
    assert quote['source_url']=='https://www.themoviedb.org/tv/123/season/1/episode/2'
    assert quote['source_sha256']==hashlib.sha256(GUIDE[1]['overview'].encode()).hexdigest()
    assert 'Unverified legacy biography' not in str(result)


def test_first_episode_has_no_earlier_context(library):
    library.store_episode_sources('fixture',GUIDE)
    result=recall.for_character(library,library.get_character('maya'),1,1)
    assert result['previously']==[] and result['connections']==[]


def test_saved_fallback_is_labelled_and_uses_prior_episode_only(library):
    library.add_character_arc('maya',1,3,status='alive',current_arc='Current episode secret')
    result=recall.saved_notes_for_character(library,library.get_character('maya'),1,3)
    assert result['current_arc']=='Legacy AI claim'
    assert result['origin']=='ai' and result['policy']=='completed_episodes_only'
    assert 'secret' not in str(result)


def test_saved_fallback_drops_hidden_two_letter_names(library):
    library.add_character('al','fixture','Al Grant',first_season=1,first_episode=5)
    library.replace_user_arcs('maya',[{'season':1,'episode':1,'current_arc':'Maya meets Al at the station.'}],'')
    assert recall.saved_notes_for_character(library,library.get_character('maya'),1,3) is None


def test_saved_fallback_labels_user_text_honestly(library):
    library.replace_user_arcs('maya',[{'season':1,'episode':1,'current_arc':'Maya leaves the station.'}],'My background note')
    result=recall.saved_notes_for_character(library,library.get_character('maya'),1,3)
    assert result['origin']=='user' and result['current_arc']=='Maya leaves the station.'


def test_shared_context_never_invents_a_relationship_label(library):
    library.store_episode_sources('fixture',GUIDE)
    result=recall.for_character(library,library.get_character('maya'),1,2)
    link=result['connections'][0]
    assert link['character_id']=='alex' and link['name']=='Alex Lane'
    assert link['context']['quote']==GUIDE[0]['overview']
    assert link['label']=='Shared episode context'
    assert 'brother' not in str(result) and 'friend' not in str(result)


def test_recall_returns_distinct_past_episodes_without_repeating_provider_text(library):
    guide=GUIDE+[
        {'season':1,'episode':4,'overview':GUIDE[1]['overview']},
        {'season':1,'episode':5,'overview':'Maya finally opens the bag.'},
    ]
    library.store_episode_sources('fixture',guide)
    result=recall.for_character(library,library.get_character('maya'),1,5)
    assert [p['episode'] for p in result['previously']]==[4,3,1]
    assert len({p['quote'] for p in result['previously']})==3
    assert 'finally opens' not in str(result)


def test_saved_history_reads_existing_safe_notes_without_changing_database(library):
    library.add_character_arc('maya',1,2,current_arc='Maya searches the station.',
        last_seen_description='Maya leaves a message for Alex.')
    library.add_character_arc('maya',1,3,current_arc='Maya returns home.',
        last_seen_description='Maya closes the shop.')
    library.add_character_arc('maya',1,4,current_arc='Unseen current episode secret')
    before=list(library._conn.iterdump())
    result=recall.saved_notes_for_character(library,library.get_character('maya'),1,4)
    assert result['current_arc']=='Maya returns home.'
    assert result['history'][0]['text']=='Maya searches the station.'
    assert [r['episode'] for r in result['history']]==[2,1]
    assert 'Unseen current' not in str(result)
    assert list(library._conn.iterdump())==before


def test_history_filters_hidden_names_hindsight_and_duplicate_notes(library):
    library.add_character_arc('maya',1,2,current_arc='Maya meets Ben at the station.')
    library.add_character_arc('maya',1,3,current_arc='Maya will later reveal the truth.')
    library.add_character_arc('maya',1,4,current_arc='Legacy AI claim')
    result=recall.saved_notes_for_character(library,library.get_character('maya'),1,5)
    assert result['history']==[]
    assert 'Ben' not in str(result) and 'reveal' not in str(result)


def test_history_keeps_user_provenance_and_handles_season_boundary(library):
    library.replace_user_arcs('maya',[
        {'season':1,'episode':8,'current_arc':'Maya opens the station.'},
        {'season':1,'episode':9,'current_arc':'Maya closes the station.'},
    ],'Untimed global biography must never appear')
    result=recall.saved_notes_for_character(library,library.get_character('maya'),2,1)
    assert (result['season'],result['episode'])==(1,9)
    assert result['history'][0]=={'text':'Maya opens the station.','season':1,'episode':8,'origin':'user'}
    assert result['history'][1]['origin']=='ai'   # existing generated rows remain intact too
    assert result['origin']=='user'
    assert 'Untimed' not in str(result)


def test_episode_recap_can_give_context_without_claiming_a_character_interaction(library):
    overview='Alex returns to the station while the shop remains closed.'
    library.store_episode_sources('fixture',[{**GUIDE[1],'overview':overview}])
    result=recall.for_character(library,library.get_character('maya'),1,3)
    assert result['previously']==[] and result['connections']==[]
    assert result['episode_context']['quote']==overview
    assert result['episode_context']['episode']==2
    assert result['status']=='available'
    assert result['episode_context']['source_sha256']==recall.digest(overview)


def test_episode_recap_still_rejects_current_episode_hidden_names_and_hindsight(library):
    library.store_episode_sources('fixture',[
        {**GUIDE[0],'overview':'Alex will later open the shop.'},
        {**GUIDE[1],'overview':'Alex meets Ben at the station.'},
        {**GUIDE[2],'overview':'The unseen current episode event.'},
    ])
    assert recall.for_character(library,library.get_character('maya'),1,3)['episode_context'] is None


def test_history_uses_narrative_context_instead_of_quoted_dialogue(library):
    library.add_character_arc('maya',1,2,current_arc='Maya searches the station after losing the bag.',
        last_seen_description="Told Alex, 'We need to be careful.'")
    library.add_character_arc('maya',1,3,current_arc='Maya returns home.')
    result=recall.saved_notes_for_character(library,library.get_character('maya'),1,4)
    assert result['history'][0]['text']=='Maya searches the station after losing the bag.'
    assert 'careful' not in str(result['history'])
    assert library.get_character_arc('maya',1,2)['last_seen_description']=="Told Alex, 'We need to be careful.'"


@pytest.mark.parametrize('text',["Told Alex, 'Be careful.'",'Said nothing.', 'Maya says, “Go home.”'])
def test_dialogue_fragments_are_not_recap_text(text):
    assert recall.is_dialogue_fragment(text)


@pytest.mark.parametrize('name',['Ben','Al','Bo'])
def test_hidden_short_name_drops_the_whole_passage(library,name):
    library.add_character('hidden-'+name,'fixture',name+' Grant',first_season=1,first_episode=5)
    library.store_episode_sources('fixture',[{**GUIDE[0],'overview':f'Maya meets {name} at the station.'}])
    result=recall.for_character(library,library.get_character('maya'),1,3)
    assert result['previously']==[] and result['connections']==[]


def test_ambiguous_names_do_not_assign_a_person(library):
    library.add_character('maya2','fixture','Maya Carter',first_season=1,first_episode=1)
    library.store_episode_sources('fixture',GUIDE)
    assert recall.for_character(library,library.get_character('maya'),1,3)['previously']==[]


def test_common_word_does_not_identify_a_character(library):
    library.add_character('will','fixture','Will North',first_season=1,first_episode=1)
    library.store_episode_sources('fixture',[{**GUIDE[0],'overview':'Maya will return to the station.'}])
    assert recall.for_character(library,library.get_character('will'),1,3)['previously']==[]


def test_hindsight_is_not_presented_as_episode_knowledge(library):
    library.store_episode_sources('fixture',[{**GUIDE[0],'overview':'Maya meets Alex, who is later revealed to be her enemy.'}])
    assert recall.for_character(library,library.get_character('maya'),1,3)['previously']==[]


def test_readonly_preview_does_not_create_database_or_migrate(tmp_path):
    import sqlite3
    path=tmp_path/'old.db'
    conn=sqlite3.connect(path);conn.execute('CREATE TABLE shows (show_id TEXT)');conn.commit();conn.close()
    db=CharacterDB(path,readonly=True)
    assert db.get_episode_sources('s')==[]
    assert db._conn.execute("SELECT name FROM sqlite_master WHERE name='characters'").fetchone() is None
    with pytest.raises(sqlite3.OperationalError):db._conn.execute('CREATE TABLE forbidden (x INT)')
    db.close()


def test_recall_api_obeys_saved_rewinds_and_cannot_opt_into_future(library,tmp_path):
    from fastapi import FastAPI
    import api_routes, config_store
    cfg=tmp_path/'config.json'
    config_store.update_config(cfg,{'positions':{'fixture':{'season':1,'episode':3}}})
    app=FastAPI()
    api_routes.install(app,api_routes.ApiDeps(config_path=cfg,env_path=tmp_path/'.env',get_db=lambda:library,
        keystore=SimpleNamespace(get_key=lambda *a:''),key_check=None,runner=None,tmdb_get=lambda *a:{},permissions=lambda:{}))
    library.store_episode_sources('fixture',GUIDE)
    client=TestClient(app,base_url='http://127.0.0.1:8000')
    assert client.get('/api/characters/maya/recall').json()['previously'][0]['episode']==2
    config_store.update_config(cfg,{'positions':{'fixture':{'season':1,'episode':2}}})
    assert client.get('/api/characters/maya/recall').json()['previously'][0]['episode']==1
    library.add_character('debut','fixture','New Person',first_season=1,first_episode=2)
    assert client.get('/api/characters/debut/recall?all=1').status_code==403
    assert client.get('/api/characters/ben/recall?all=1').status_code==403
    # The active position is authoritative when an older per-show record disagrees.
    config_store.update_config(cfg,{'show_id':'fixture','season':1,'episode':2,
        'positions':{'fixture':{'season':1,'episode':3}}})
    assert client.get('/api/characters/maya/recall').json()['previously'][0]['episode']==1


def test_human_review_export_keeps_unreviewed_items_pending(library):
    import importlib.util
    from pathlib import Path
    path=Path(__file__).parents[1]/'scripts/evaluate_reminders.py'
    spec=importlib.util.spec_from_file_location('recall_review',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    library.store_episode_sources('fixture',GUIDE)
    rows=module.export(library,'fixture',1,3)
    report=module.score(rows)
    assert report['reviewed']==0 and report['pending']==len(rows) and report['evidence_failures']==0
    rows[0]['labels']={f:True for f in module.FIELDS}
    assert module.score(rows)['human_checks']['spoiler_safe']=={'correct':1,'total':1}


@pytest.mark.parametrize('name',['Maya Reed Jr.','Maya Reed, Jr.','Maya Reed Jr'])
def test_longer_full_name_wins_over_shorter_name(library,name):
    library.add_character('junior','fixture','Maya Reed Jr.',first_season=1,first_episode=1)
    library.store_episode_sources('fixture',[{**GUIDE[0],'overview':name+' returns the bag.'}])
    assert recall.for_character(library,library.get_character('maya'),1,3)['previously']==[]


def test_refresh_preserves_user_notes_and_replaces_source_atomically(library):
    library.replace_user_arcs('maya',[{'season':1,'episode':1,'current_arc':'My own note'}],'My biography')
    library.store_episode_sources('fixture',GUIDE)
    before=library.get_user_arcs('maya')
    library.store_episode_sources('fixture',[{**GUIDE[0],'overview':'Maya leaves the station.'}])
    assert library.get_character('maya')['relationship_summary']=='My biography'
    assert library.get_user_arcs('maya')==before
    assert library.get_episode_sources('fixture')[0]['overview']=='Maya leaves the station.'


def test_bad_source_hash_or_missing_name_never_becomes_a_reminder(library):
    library.store_episode_sources('fixture',GUIDE)
    library._conn.execute("UPDATE episode_sources SET overview='The family returns home.' WHERE show_id='fixture'")
    library._conn.commit()
    assert recall.for_character(library,library.get_character('maya'),1,3)['previously']==[]


def test_identify_includes_grounded_recall_but_possible_matches_get_none(library,monkeypatch):
    import server
    library.store_episode_sources('fixture',GUIDE)
    library.save_story_role('maya',1,1,'Station doctor.')
    library.save_story_role('maya',1,3,'Unseen new role.')
    monkeypatch.setattr(server,'db',library,raising=False)
    class Recogniser:
        def detect_faces(self,image): return [(None,[0,0,8,8],SimpleNamespace(det_score=.99))]
        def get_embedding(self,*a): return np.ones(2)
    class Index:
        score=.9
        def search(self,*a,**kw): return [('maya',self.score)]
    index=Index()
    monkeypatch.setattr(server,'recogniser',Recogniser(),raising=False)
    monkeypatch.setitem(server.indexes,'fixture',index)
    _,raw=cv2.imencode('.jpg',np.zeros((8,8,3),dtype=np.uint8))
    request={'image':base64.b64encode(raw).decode(),'show_id':'fixture','season':1,'episode':3,'progress':.99}
    client=TestClient(server.app,base_url='http://127.0.0.1:8000')
    card=client.post('/identify',json=request).json()['characters'][0]
    assert card['recall']['previously'][0]['episode']==2   # even at 99%, the current summary stays hidden
    assert card['story_role']['text']=='Station doctor.'
    index.score=.45
    card=client.post('/identify',json=request).json()['characters'][0]
    assert card['possible'] and card.get('recall') is None
    assert card.get('saved_notes') is None
    assert card.get('story_role') is None
