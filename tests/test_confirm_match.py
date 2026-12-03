"""Manual identity confirmation reveals only a spoiler-bounded card; no new capture or training."""
import pytest
from fastapi.testclient import TestClient
from database import CharacterDB


@pytest.fixture
def served(tmp_path,monkeypatch):
    import server
    db=CharacterDB(tmp_path/'fixture.db')
    db.add_show('fixture','Fictional show',tmdb_id=123)
    db.add_character('maya','fixture','Maya Reed',first_season=1,first_episode=1,
                     relationship_summary='Untimed secret biography')
    db.add_character_arc('maya',1,1,current_arc='Maya is searching the station.')
    db.add_character_arc('maya',1,2,current_arc='Unseen current episode secret')
    monkeypatch.setattr(server,'db',db,raising=False)
    def no_capture(*args,**kwargs):raise AssertionError('Confirmation must not capture or run recognition')
    monkeypatch.setattr(server,'_decode_image',no_capture)
    yield db,TestClient(server.app,base_url='http://127.0.0.1:8000')
    db.close()


def post(client,**over):
    body={'show_id':'fixture','character_id':'maya','season':1,'episode':2,'confidence':0.45}
    body.update(over)
    return client.post('/api/confirm-match',json=body)


def test_confirmed_possible_match_loads_prior_notes_without_boosting_score_or_writes(served):
    db,client=served
    db.save_story_role('maya',1,1,'Station doctor.')
    before=list(db._conn.iterdump())
    r=post(client)
    assert r.status_code==200
    card=r.json()
    assert card['identity_confirmed'] is True and card['possible'] is False
    assert card['confidence']==0.45
    assert card['saved_notes']['current_arc']=='Maya is searching the station.'
    assert card['story_role']['text']=='Station doctor.'
    assert 'secret' not in str(card['saved_notes'])
    assert card['relationship_summary'] is None
    assert list(db._conn.iterdump())==before


def test_confirm_identity_never_bypasses_future_character_shield(served):
    db,client=served
    db.add_character('future','fixture','Future Person',first_season=1,first_episode=3)
    assert post(client,character_id='future').status_code==403


def test_confirm_missing_notes_stays_limited_and_explains_identity_is_confirmed(served):
    db,client=served
    db.add_character('unknown','fixture','Unknown Person')
    r=post(client,character_id='unknown')
    assert r.status_code==200
    assert r.json()['identity_confirmed'] is True
    assert r.json()['limited'] is True and r.json()['possible'] is False
    assert not r.json().get('saved_notes') and not r.json().get('recall')


@pytest.mark.parametrize('over',[{'show_id':'other'},{'character_id':'missing'}])
def test_confirm_rejects_wrong_show_or_missing_character(served,over):
    _,client=served
    assert post(client,**over).status_code==404


@pytest.mark.parametrize('over',[{'season':0},{'episode':-1},{'season':True},{'confidence':1.1}])
def test_confirm_rejects_invalid_position_or_score(served,over):
    _,client=served
    assert post(client,**over).status_code==422
