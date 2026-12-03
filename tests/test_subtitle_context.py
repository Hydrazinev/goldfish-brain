"""Caption-to-card integration, consent and rewind checks. All data and Claude calls are fakes."""
import json
import threading
import time

import pytest

import ask
import config_store
import subtitle_context as subs
import timeline
from test_ask import Env, FakeClaude
from test_timeline import db, marker, playback


def cue(db, seconds=40, text='Mara is checking the gate.', **over):
    subs.observe(db,'show',1,2,playback(seconds,subtitle=text,**over))
    return db._conn.execute('SELECT cue_id FROM subtitle_cues ORDER BY rowid DESC LIMIT 1').fetchone()[0]


def test_observe_deduplicates_same_caption_and_ignores_empty(db):
    cue(db)
    cue(db,41)
    assert not subs.observe(db,'show',1,2,playback(42,subtitle=' '))
    assert db._conn.execute('SELECT count(*) FROM subtitle_cues').fetchone()[0]==1


def test_cues_are_prefix_only_for_exact_episode_video_and_cut(db):
    cue(db,30,text='Earlier dialogue.')
    cue(db,90,text='Later dialogue.')
    assert [r['text'] for r in subs.cues_before(db,'show',1,2,playback(40))]==['Earlier dialogue.']
    assert not subs.cues_before(db,'show',1,2,playback(20))
    assert not subs.cues_before(db,'show',1,3,playback(100))
    assert not subs.cues_before(db,'show',1,2,playback(100,watch_id='56'))
    assert not subs.cues_before(db,'show',1,2,playback(100,duration=1500))


def test_titled_hidden_names_never_reach_caption_prompt(db):
    cue(db,text='Ben is in the building.')
    assert not subs.prompt_context(db,'show',1,2,playback())


def test_generate_cites_only_observed_prefix_and_already_met_character(db,monkeypatch):
    good=cue(db,40)
    future=cue(db,100,text='Future scene.')
    calls=[]
    def fake(client,prompt,**kw):
        calls.append(prompt)
        return {'notes':[
            {'character_id':'mara','text':'Mara checks the gate.','cue_ids':[good]},
            {'character_id':'ben','text':'Ben is checking the gate.','cue_ids':[good]}]}
    monkeypatch.setattr(subs.llm,'ask_json',fake)
    result=subs.generate(object(),db,'show',1,2,playback(60))
    assert result==[{'character_id':'mara','text':'Mara checks the gate.','evidence':[good]}]
    assert good in calls[0] and future not in calls[0] and 'Dr. Ben' not in calls[0]


@pytest.mark.parametrize('bad',[
    {'character_id':'mara','text':'Mara works with Ben.','cue_ids':[]},
    {'character_id':'mara','text':'Mara works with Ben.','cue_ids':['real']},
    {'character_id':'mara','text':'Mara eventually takes over.','cue_ids':['real']},
    {'character_id':'mara','text':'Mara checks the gate.','cue_ids':['missing']},
])
def test_invalid_or_leaking_generation_abstains(db,monkeypatch,bad):
    cid=cue(db)
    bad={**bad,'cue_ids':[cid if x=='real' else x for x in bad['cue_ids']]}
    monkeypatch.setattr(subs.llm,'ask_json',lambda *a,**kw:{'notes':[bad]})
    assert subs.generate(object(),db,'show',1,2,playback())==[]


def test_final_pre_send_guard_prevents_upload(db,monkeypatch):
    cue(db)
    def forbidden(*a,**kw):
        pytest.fail('Revoked subtitles must not be sent.')
    monkeypatch.setattr(subs.llm,'ask_json',forbidden)
    assert subs.generate(object(),db,'show',1,2,playback(),can_send=lambda:False)==[]


def test_generated_cards_obey_capture_cursor_rewind_and_evidence_deletion(db):
    cid=cue(db,40)
    char=db.get_character('mara')
    subs.save_generated(db,'show',1,2,playback(60),
        [{'character_id':'mara','text':'Mara checks the gate.','evidence':[cid]}])
    assert subs.card_notes(db,char,1,2,playback(60))['policy']=='observed_subtitles'
    assert subs.card_notes(db,char,1,2,playback(59)) is None
    assert subs.card_notes(db,char,1,2,playback(65,watch_id='56')) is None
    assert subs.card_notes(db,char,1,2,None) is None
    with db._conn:
        db._conn.execute('DELETE FROM subtitle_cues')
    assert subs.card_notes(db,char,1,2,playback(65)) is None


def test_edited_cue_invalidates_stored_evidence(db):
    cid=cue(db)
    subs.save_generated(db,'show',1,2,playback(),
        [{'character_id':'mara','text':'Mara checks the gate.','evidence':[cid]}])
    with db._conn:
        db._conn.execute('UPDATE subtitle_cues SET text=? WHERE cue_id=?',('Changed evidence.',cid))
    assert not subs.cues_before(db,'show',1,2,playback())
    assert subs.card_notes(db,db.get_character('mara'),1,2,playback()) is None


def test_timed_intro_never_passes_legacy_notes_to_generation(db,monkeypatch):
    marker(db,character_ids=['ben'],introduces=True,text='Ben arrives.')
    db.add_character_arc('ben',1,1,current_arc='FORBIDDEN LEGACY BACKGROUND')
    cue(db,61,text='Ben is at the gate.')
    calls=[]
    monkeypatch.setattr(subs.llm,'ask_json',lambda c,p,**kw:(calls.append(p) or {'notes':[]}))
    subs.generate(object(),db,'show',1,2,playback(62))
    assert calls and 'FORBIDDEN' not in calls[0] and 'Ben' in calls[0]


def configured():
    return Env(config={'show_id':'bb','season':1,'episode':2,'subtitle_context':True,'subtitle_ai':False,
                       'buddy':{'disclosure_ack':True}})


def test_observation_api_is_opt_in_and_automatic_for_active_show():
    e=configured()
    body={'show_id':'bb','season':1,'episode':2,'playback':playback(subtitle='Walter checks the gate.')}
    r=e.client.post('/api/subtitles/observe',json=body)
    assert r.status_code==200 and r.json()['added']
    assert e.claude.calls==[]  # AI notes separately opted out
    assert e.client.post('/api/subtitles/observe',json={**body,'episode':3}).status_code==409
    assert e.client.post('/api/subtitles/settings',json={'enabled':False,'generate_notes':False}).status_code==200
    assert e.client.post('/api/subtitles/observe',json=body).status_code==409
    assert e.client.get('/api/subtitles/settings').json()['stored_lines']==1


def test_delete_requires_confirmation_clears_subtitles_and_memory_keeps_old_notes():
    e=configured()
    subs.observe(e.db,'bb',1,2,playback(subtitle='Walter checks the gate.'))
    ask._remember_reaction('bb',1,2,'Caption-derived reaction.',.5,playback())
    assert e.client.post('/api/subtitles/delete',json={'confirmation':'no'}).status_code==400
    assert e.client.get('/api/subtitles/settings').json()['stored_lines']==1
    assert e.client.post('/api/subtitles/delete',json={'confirmation':'DELETE'}).status_code==200
    assert e.client.get('/api/subtitles/settings').json()['stored_lines']==0
    assert not ask._recent_reactions
    assert e.db.get_character_arc('walt',1,1)['current_arc']=='Diagnosed with cancer'


def test_settings_epoch_rejects_old_native_binding():
    e=configured()
    e.client.post('/api/subtitles/settings',json={'enabled':True,'generate_notes':False})
    r=e.client.post('/api/subtitles/observe',json={'show_id':'bb','season':1,'episode':2,
                                                'playback':playback(subtitle='Old bound caption.')})
    assert r.status_code==409


def test_ask_and_react_share_safe_caption_prefix():
    e=configured()
    subs.observe(e.db,'bb',1,2,playback(40,subtitle='Walter needs to find the spare key.'))
    subs.observe(e.db,'bb',1,2,playback(100,subtitle='FUTURE-DIALOGUE.'))
    assert e.ask(playback=playback()).status_code==200
    prompt=e.claude.calls[-1]['messages'][0]['content'][-1]['text']
    assert 'spare key' in prompt and 'FUTURE-DIALOGUE' not in prompt
    assert e.ask(mode='react',question='',playback=playback()).status_code==200
    prompt=e.claude.calls[-1]['messages'][0]['content'][-1]['text']
    assert 'spare key' in prompt and 'FUTURE-DIALOGUE' not in prompt
    assert 'Do not describe clothes' in prompt


def test_react_remember_is_cancelled_when_consent_changes_during_call(monkeypatch):
    e=configured()
    def fake(*args,**kw):
        e.client.post('/api/subtitles/delete',json={'confirmation':'DELETE'})
        return {'answer':'A reaction based on deleted dialogue.','refused':False}
    monkeypatch.setattr(ask.llm,'ask_json',fake)
    assert e.ask(mode='react',question='',playback=playback()).status_code==200
    assert not ask._recent_reactions.get('bb')


def test_react_memory_uses_clock_and_never_keeps_raw_caption():
    ask._recent_reactions.clear()
    ask._remember_reaction('show',1,2,'A reaction.',.5,playback(70,subtitle='PRIVATE RAW TEXT'))
    assert 'PRIVATE' not in repr(ask._recent_reactions)
    assert not ask.recent_for('show',1,2,.8,playback(65))
    ask._remember_reaction('show',1,2,'A reaction.',.5,playback(70))
    assert not ask.recent_for('show',1,2,.8,playback(80,watch_id='56'))


def test_pending_worker_cannot_restore_data_after_delete_and_reenable(db,tmp_path,monkeypatch):
    path=tmp_path/'config.json'
    config_store.update_config(path,{'show_id':'show','season':1,'episode':2,
        'subtitle_context':True,'subtitle_ai':True,'subtitle_epoch':'first'})
    cue_id=cue(db)
    began,release=threading.Event(),threading.Event()
    def fake(*args,**kwargs):
        began.set()
        assert release.wait(5)
        return [{'character_id':'mara','text':'Old deleted note.','evidence':[cue_id]}]
    monkeypatch.setattr(subs,'MIN_NEW_CUES',1)
    monkeypatch.setattr(subs,'generate',fake)
    worker=subs.Worker()
    assert worker.schedule(db,path,'show',1,2,playback(),lambda:object())
    assert began.wait(3)
    with config_store.locked_config():
        config_store.update_config(path,{'subtitle_epoch':'new-consent'})
        with db._conn:
            db._conn.execute('DELETE FROM subtitle_cues')
    release.set()
    end=time.monotonic()+5
    while worker.busy and time.monotonic()<end:
        time.sleep(.01)
    assert not worker.busy and db._conn.execute('SELECT count(*) FROM subtitle_notes').fetchone()[0]==0


def test_settings_defaults_are_off_and_validate_boolean_types():
    e=Env(config={})
    assert e.client.get('/api/subtitles/settings').json()=={'enabled':False,'generate_notes':False,'stored_lines':0}
    assert e.client.post('/api/subtitles/settings',json={'enabled':'yes','generate_notes':True}).status_code==422
