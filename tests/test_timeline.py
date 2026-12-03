"""Real cursor/episode boundaries, without real frames, keys or private library data."""
import math

import pytest
from pydantic import ValidationError

import timeline
import recall
from database import CharacterDB


@pytest.fixture
def db(tmp_path):
    timeline.clear_visual()
    db = CharacterDB(tmp_path/'timeline.db')
    db.add_show('show', 'A show')
    db.update_show_status('show', 'ready')
    db.add_character('mara', 'show', 'Mara Ellis', first_season=1, first_episode=1)
    db.add_character('ben', 'show', 'Dr. Ben Stone', first_season=3, first_episode=1)
    db.add_character_arc('mara', 1, 1, current_arc='Mara works at the station.')
    yield db
    timeline.clear_visual()
    db.close()


def playback(seconds=60, **over):
    return {'watch_id':'55', 'duration':1000.0, 'seconds':float(seconds), **over}


def marker(db, **over):
    body = {'season':1, 'episode':2, 'watch_id':'55', 'duration':1000.0,
            'reveal_at':60.0, 'text':'Mara is searching the station.',
            'character_ids':['mara'], 'verified':True, **over}
    return timeline.save(db, 'show', timeline.EventBody(**body))


@pytest.mark.parametrize('seconds,count', [(0,0),(59.99,0),(60,1),(70,1)])
def test_reveal_is_fact_specific_and_rewind_is_stateless(db, seconds, count):
    marker(db)
    assert len(timeline.context(db,'show',1,2,playback(seconds))['events']) == count
    assert timeline.context(db,'show',1,2,playback(10))['events'] == []


@pytest.mark.parametrize('p', [None, {}, playback(watch_id='56'), playback(duration=9998),
    playback(seconds=math.nan), playback(duration=math.inf), playback(seconds=True),
    playback(seconds=-1), playback(seconds=1001), playback(watch_id='not-a-video')])
def test_missing_or_mismatched_clock_never_unlocks_this_episode(db, p):
    marker(db)
    assert timeline.context(db,'show',1,2,p)['events'] == []


def test_previous_episode_visible_future_episode_withheld(db):
    marker(db, episode=1)
    marker(db, episode=3)
    events=timeline.context(db,'show',1,2)['events']
    assert len(events)==1 and events[0]['episode']==1


def test_introduction_marker_is_scoped_and_does_not_change_original_data(db):
    marker(db, character_ids=['ben'], introduces=True, text='Ben arrives at the station.')
    assert 'ben' not in timeline.context(db,'show',1,2,playback(59))['met']
    ctx=timeline.context(db,'show',1,2,playback(60))
    assert 'ben' in ctx['met'] and 'ben' not in ctx['previously_met']
    assert db.get_character('ben')['first_season']==3
    assert 'ben' not in timeline.context(db,'show',1,2,playback(20))['met']


@pytest.mark.parametrize('name,reference', [('Dr. Ben Stone','Ben'),('C.I. Chester Campbell','Chester'),('Ned (voice)','Ned')])
def test_unmet_credited_name_variants_redacted(db,name,reference):
    with db._conn:
        db._conn.execute('UPDATE characters SET character_name=? WHERE character_id=?',(name,'ben'))
    marker(db,text=f'Mara is working with {reference}.')
    assert timeline.context(db,'show',1,2,playback())['events']==[]


@pytest.mark.parametrize('over', [{'verified':False},{'reveal_at':1001.0},
    {'text':' '},{'character_ids':['not-this-show']},{'introduces':True,'character_ids':[]}])
def test_marker_requires_real_verified_valid_fact(db,over):
    with pytest.raises((ValueError,ValidationError)):
        marker(db,**over)


def test_all_ready_shows_use_same_schema_including_later_additions(db):
    marker(db)
    db.add_show('new-show','New show')
    db.add_character('new-person','new-show','New Person',first_season=1,first_episode=1)
    b=timeline.EventBody(season=1,episode=2,watch_id='66',duration=900.0,reveal_at=10.0,
        text='New Person checks the gate.',character_ids=['new-person'],verified=True)
    timeline.save(db,'new-show',b)
    assert not timeline.context(db,'show',1,2,playback(watch_id='66'))['events']
    assert len(timeline.context(db,'new-show',1,2,playback(15,watch_id='66',duration=900.0))['events'])==1


def test_empty_generated_row_does_not_shadow_useful_earlier_notes(db):
    db.add_character_arc('mara',1,2,current_arc='')
    result=recall.saved_notes_for_character(db,db.get_character('mara'),1,3)
    assert result['current_arc']=='Mara works at the station.' and result['episode']==1


def test_user_blank_stops_older_ai_fallback(db):
    db.add_character_arc('mara',1,2,current_arc='')
    with db._conn:
        db._conn.execute("UPDATE character_arcs SET source='user' WHERE character_id='mara' AND episode=2")
    assert recall.saved_notes_for_character(db,db.get_character('mara'),1,3) is None


def test_visual_observation_waits_for_capture_end_and_never_unlocks_legacy(db):
    char=db.get_character('mara')
    p=playback(20,observed_at=21.0,context_epoch='a')
    timeline.remember_visual(char,1,1,p)
    assert 'mara' not in timeline.context(db,'show',1,1,p)['met']
    ctx=timeline.context(db,'show',1,1,playback(21,context_epoch='a'))
    assert 'mara' in ctx['met'] and 'mara' not in ctx['previously_met']
    assert 'mara' not in timeline.context(db,'show',1,1,playback(30,context_epoch='other'))['met']
    assert 'mara' not in timeline.context(db,'show',1,1,playback(30,watch_id='99',context_epoch='a'))['met']
    assert not ctx['events']  # A recognition observation is never relabelled as a verified fact.
    timeline.clear_visual()
    assert 'mara' not in timeline.context(db,'show',1,1,playback(30,context_epoch='a'))['met']


def test_visual_observation_cannot_correct_unknown_or_future_introduction(db):
    timeline.remember_visual(db.get_character('ben'),1,2,playback(20,observed_at=21.0))
    assert 'ben' not in timeline.context(db,'show',1,2,playback(30))['met']


def test_confirmation_of_newly_marked_intro_never_unlocks_legacy_text(db, monkeypatch):
    import server
    monkeypatch.setattr(server,'db',db,raising=False)
    db.add_character_arc('ben',1,1,current_arc='SECRET LEGACY STORY',status='dead')
    marker(db,character_ids=['ben'],introduces=True,text='Ben arrives at the station.')
    result=server.confirm_match(server.ConfirmMatchRequest(show_id='show',character_id='ben',season=1,
        episode=2,confidence=.46,playback=timeline.Playback(**playback())))
    assert result['identity_confirmed'] and result['timeline']['events']
    assert all(result.get(k) is None for k in ('saved_notes','recall','story_role','current_arc',
        'status','first_seen_season','relationship_summary'))


def test_show_delete_cleans_timeline_and_subtitle_tables_atomically(db):
    import subtitle_context as subs
    marker(db)
    subs.observe(db,'show',1,2,playback(subtitle='Mara checks the gate.'))
    cue=db._conn.execute('SELECT cue_id FROM subtitle_cues').fetchone()[0]
    subs.save_generated(db,'show',1,2,playback(),[{'character_id':'mara','text':'Mara checks the gate.','evidence':[cue]}])
    with pytest.raises(RuntimeError):
        with db.deleting_show('show'):
            raise RuntimeError('config failed')
    assert all(db._conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0] for table in
        ('timeline_events','subtitle_cues','subtitle_notes'))
    with db.deleting_show('show'):
        pass
    assert all(db._conn.execute(f'SELECT count(*) FROM {table}').fetchone()[0]==0 for table in
        ('timeline_events','subtitle_cues','subtitle_notes'))
