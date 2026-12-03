"""Dated role text: isolated storage, rewinds, API/editor contract, and paid-call-free drafts."""
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

import api_routes
import config_store
from database import CharacterDB
import story_roles
from test_api import FakeKeys


@pytest.fixture
def env(tmp_path):
    db = CharacterDB(tmp_path/'fixture.db')
    db.add_show('fixture', 'Fictional fixture', tmdb_id=123)
    db.update_show_status('fixture', 'ready')
    db.add_character('maya', 'fixture', 'Maya Reed', first_season=1, first_episode=1,
                     role='main', relationship_summary='Untimed secret biography')
    db.add_character_arc('maya', 1, 1, current_arc='Original situation')
    db.add_character('ben', 'fixture', 'Ben Stone', first_season=1, first_episode=5)
    cfg = tmp_path/'config.json'
    config_store.update_config(cfg, {'show_id':'fixture', 'season':1, 'episode':3})
    keys = FakeKeys()
    app = FastAPI()
    api_routes.install(app, api_routes.ApiDeps(config_path=cfg, env_path=tmp_path/'.env', get_db=lambda:db,
        keystore=keys, key_check=None, runner=None, tmdb_get=lambda *a:{}, permissions=lambda:{}))
    yield SimpleNamespace(db=db, char=db.get_character('maya'), cfg=cfg, keys=keys,
                          client=TestClient(app, base_url='http://127.0.0.1:8000'))
    db.close()


PATH = '/api/characters/maya/story-role'


def test_dated_roles_follow_rewinds_and_season_boundaries(env):
    e=env
    e.db.save_story_role('maya',1,1,'Maya is the station doctor.')
    e.db.save_story_role('maya',2,1,'Maya runs the station.')
    assert story_roles.for_character(e.db,e.char,1,1) is None
    assert story_roles.for_character(e.db,e.char,1,2)['text']=='Maya is the station doctor.'
    assert story_roles.for_character(e.db,e.char,2,1)['episode']==1
    assert story_roles.for_character(e.db,e.char,2,1)['season']==1
    assert story_roles.for_character(e.db,e.char,2,2)['text']=='Maya runs the station.'


def test_no_global_bio_category_or_unreviewed_ai_fallback(env):
    assert story_roles.for_character(env.db,env.char,1,3) is None
    env.db.save_story_role('maya',1,1,'Invented AI fact.',source='ai')
    assert story_roles.for_character(env.db,env.char,1,3) is None


@pytest.mark.parametrize('text',['Works for Ben.','Will later run the station.','Two\nlines'])
def test_role_rejects_hidden_short_names_hindsight_and_multiline(env,text):
    env.db.save_story_role('maya',1,1,text)
    assert story_roles.for_character(env.db,env.char,1,3) is None
    assert env.client.put(PATH,json={'text':text,'season':1,'episode':1}).status_code==400


def test_clear_role_hides_without_resurfacing_older_version_and_ai_cannot_overwrite(env):
    e=env
    e.db.save_story_role('maya',1,1,'Station doctor.')
    e.db.save_story_role('maya',1,1,'AI overwrite',source='ai')
    assert e.db.get_story_role_before('maya',1,2)['text']=='Station doctor.'
    e.db.save_story_role('maya',1,2,'')
    assert story_roles.for_character(e.db,e.char,1,3) is None
    assert story_roles.for_character(e.db,e.char,1,2)['text']=='Station doctor.'


def test_editor_round_trip_preserves_bios_and_episode_notes(env):
    e=env
    before=(e.db.get_character('maya'),e.db.get_character_arc('maya',1,1))
    response=e.client.put(PATH,json={'text':'Station doctor and guide to the newcomers.','season':1,'episode':1})
    assert response.status_code==200
    assert e.client.get(PATH).json()['role']['text']=='Station doctor and guide to the newcomers.'
    assert (e.db.get_character('maya'),e.db.get_character_arc('maya',1,1))==before
    config_store.update_config(e.cfg,{'episode':1})
    assert e.client.get(PATH+'?all=1').status_code==403
    config_store.update_config(e.cfg,{'episode':2})
    assert e.client.get(PATH).json()['role']['episode']==1


@pytest.mark.parametrize('body,status',[
    ({'text':'Doctor','season':1,'episode':3},400),
    ({'text':'Doctor','season':2,'episode':1},400),
    ({'text':'Doctor','season':True,'episode':1},422),
    ({'text':'Doctor','season':1,'episode':'1'},422),
    ({'text':'x'*161,'season':1,'episode':1},422),
    ({'text':'Doctor','season':0,'episode':1},422),
])
def test_role_api_validates_dates_and_text(env,body,status):
    assert env.client.put(PATH,json=body).status_code==status
    assert env.db.get_story_role_before('maya',9,9) is None


def test_future_and_missing_character_endpoints_refuse_even_with_spoiler_optin(env):
    for path,status in [('/api/characters/ben/story-role',403),('/api/characters/missing/story-role',404)]:
        assert env.client.get(path+'?all=1').status_code==status
        assert env.client.post(path+'/draft').status_code==status
        assert env.client.put(path,json={'text':'Doctor','season':1,'episode':1}).status_code==status


def test_draft_uses_only_safe_earlier_summaries_and_never_saves(env,monkeypatch):
    e=env
    e.db.store_episode_sources('fixture',[
        {'season':1,'episode':1,'overview':'Maya is the station doctor. She welcomes newcomers.'},
        {'season':1,'episode':2,'overview':'Maya works for Ben Stone.'},
        {'season':1,'episode':3,'overview':'Unseen current episode secret.'},
    ])
    before=list(e.db._conn.iterdump())
    def select(client,prompt,**kwargs):
        assert 'station doctor' in prompt
        assert 'Ben Stone' not in prompt and 'Unseen' not in prompt and 'Untimed' not in prompt
        assert 'image_b64' not in kwargs
        if 'supported' in kwargs['schema']['properties']:
            return {'supported':True,'is_role':True,'reason':'The source states her job.',
                    'support_quotes':[{'source_id':'tmdb:1:1','quote':'Maya is the station doctor.'}]}
        return {'text':'Maya is the station doctor.','category':'occupation','evidence':[{'source_id':'tmdb:1:1'}]}
    monkeypatch.setattr(story_roles.llm,'ask_json',select)
    draft=story_roles.draft_from_summaries(e.db,e.char,1,3,object())
    assert draft['text']=='Maya is the station doctor.' and draft['episode']==2
    assert list(e.db._conn.iterdump())==before


def synthesised(env,monkeypatch,quote='Maya directs the station rescue team.',text='Leads the station rescue team.',check=None):
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':quote}])
    calls=[]
    def fake(client,prompt,**kwargs):
        calls.append((prompt,kwargs))
        assert 'Unseen' not in prompt and 'Untimed' not in prompt
        if 'supported' in kwargs['schema']['properties']:
            if 'is_role' in kwargs['schema']['properties']:
                assert quote.replace('Ben','[unseen character]') in prompt
            assert kwargs['model']=='claude-sonnet-5-5'
            return check or {'supported':True,'is_role':True,'reason':'The team leadership is explicit.',
                             'support_quotes':[{'source_id':'tmdb:1:1','quote':quote.split('. ')[0]+'.' if 'Ben' in quote else quote}]}
        return {'text':text,'category':'affiliation','evidence':[{'source_id':'tmdb:1:1'}]}
    monkeypatch.setattr(story_roles.llm,'ask_json',fake)
    return story_roles.draft_from_summaries(env.db,env.char,1,3,object()),calls


def test_paraphrased_role_uses_independent_check_and_preserves_evidence(env,monkeypatch):
    draft,calls=synthesised(env,monkeypatch)
    assert len(calls)==3 and draft['text']=='Leads the station rescue team.'
    assert story_roles.save_generated(env.db,env.char,draft,1,3)
    assert story_roles.for_character(env.db,env.char,1,2)['text']==draft['text']
    assert story_roles.for_character(env.db,env.char,1,1) is None
    env.db._conn.execute("UPDATE story_roles SET text='Invented occupation'");env.db._conn.commit()
    assert story_roles.for_character(env.db,env.char,1,3) is None


@pytest.mark.parametrize('check',[
    {'supported':False,'is_role':True,'reason':'A false claim is not an established job.'},
    {'supported':True,'is_role':False,'reason':'A plot event.'},
    {'supported':'true','is_role':True,'reason':'Invalid response.'},
])
def test_synthesis_fails_closed_when_checker_rejects_or_returns_invalid_verdict(env,monkeypatch,check):
    draft,calls=synthesised(env,monkeypatch,quote='Alex falsely claims that Maya is the station doctor.',
                            text='Station doctor.',check=check)
    assert len(calls)==2 and draft is None


def test_synthesised_role_withholds_changed_or_missing_source(env,monkeypatch):
    draft,_=synthesised(env,monkeypatch)
    assert story_roles.save_generated(env.db,env.char,draft,1,3)
    env.db._conn.execute("UPDATE episode_sources SET overview='Changed.'");env.db._conn.commit()
    assert story_roles.for_character(env.db,env.char,1,3) is None


def test_check_and_storage_bind_all_context_instead_of_an_incomplete_citation(env,monkeypatch):
    env.db.store_episode_sources('fixture',[
        {'season':1,'episode':1,'overview':'Maya is the station doctor.'},
        {'season':1,'episode':2,'overview':"Maya is Alex's sister."}])
    def fake(client,prompt,**kwargs):
        if 'supported' in kwargs['schema']['properties']:
            assert 'station doctor' in prompt and "Alex's sister" in prompt
            return {'supported':True,'is_role':True,'reason':'Both facts are in the full supplied context.',
                    'support_quotes':[{'source_id':'tmdb:1:1','quote':'Maya is the station doctor.'},
                                      {'source_id':'tmdb:1:2','quote':"Maya is Alex's sister."}]}
        return {'text':"Station doctor and Alex's sister.",'category':'relationship'}
    monkeypatch.setattr(story_roles.llm,'ask_json',fake)
    draft=story_roles.draft_from_summaries(env.db,env.char,1,3,object())
    assert len(draft['evidence_bundle']['sources'])==2
    assert story_roles.save_generated(env.db,env.char,draft,1,3)
    assert story_roles.for_character(env.db,env.char,1,2) is None
    assert story_roles.for_character(env.db,env.char,1,3)['text']==draft['text']
    env.db._conn.execute('DELETE FROM episode_sources WHERE episode=1');env.db._conn.commit()
    assert story_roles.for_character(env.db,env.char,1,3) is None


def test_rank_normalisation_never_exposes_an_unmet_given_name(env,monkeypatch):
    env.db.add_character('future-inspector','fixture','C.I. Chester Vale',first_season=1,first_episode=5)
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':'Maya works with Chester.'}])
    def model(client,prompt,**kwargs):
        assert 'Chester' not in prompt
        return {'text':'Works with Chester.','category':'affiliation'}
    monkeypatch.setattr(story_roles.llm,'ask_json',model)
    assert story_roles.draft_from_summaries(env.db,env.char,1,3,object()) is None


@pytest.mark.parametrize('prefix',['Dr. ','Prof. ','A. ','... '])
def test_quote_boundary_cannot_drop_a_false_claim_before_an_abbreviation(env,monkeypatch,prefix):
    raw='Alex falsely claims that '+prefix+'Maya runs the rescue team.'
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':raw}])
    def fake(client,prompt,**kwargs):
        if 'supported' in kwargs['schema']['properties']:
            return {'supported':True,'is_role':True,'reason':'Faulty checker.',
                    'support_quotes':[{'source_id':'tmdb:1:1','quote':'Maya runs the rescue team.'}]}
        return {'text':'Rescue team leader.','category':'affiliation'}
    monkeypatch.setattr(story_roles.llm,'ask_json',fake)
    assert story_roles.draft_from_summaries(env.db,env.char,1,3,object()) is None
    sources=[{'source_id':'tmdb:1:1','season':1,'episode':1,'quote':raw,'source_sha256':story_roles.recall.digest(raw)}]
    quotes=[{'source_id':'tmdb:1:1','quote':'Maya runs the rescue team.'}]
    text='Rescue team leader.'
    bundle={'schema_version':2,'check':'role-entailment-v2','verdict':'supported','category':'affiliation',
            'sources':sources,'support_quotes':quotes,'content_sha256':story_roles._bundle_digest(text,'affiliation',sources,quotes)}
    env.db.save_story_role('maya',1,1,text,source='ai',evidence=bundle)
    assert story_roles.for_character(env.db,env.char,1,3) is None


def test_unmet_names_are_redacted_without_deleting_qualifications(env):
    raw='Maya is the station doctor. Ben says this is a false claim.'
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':raw}])
    sources=story_roles._safe_sources(env.db,env.char,1,3)
    assert len(sources)==1 and 'Ben' not in sources[0]['overview']
    assert '[unseen character] says this is a false claim.' in sources[0]['overview']
    assert env.db.get_episode_sources('fixture')[0]['overview']==raw


def test_original_name_redaction_remains_stable_after_viewer_moves_forward(env,monkeypatch):
    quote='Maya is the station doctor. Ben waits outside.'
    draft,_=synthesised(env,monkeypatch,quote=quote,text='Station doctor.')
    assert draft and 'Ben' not in draft['evidence_bundle']['sources'][0]['quote']
    assert story_roles.save_generated(env.db,env.char,draft,1,3)
    assert story_roles.for_character(env.db,env.char,1,6)['text']=='Station doctor.'


def test_quote_whitespace_normalisation_keeps_words_and_qualifications():
    raw="Maya , the station doctor , waits on the road . Alex's wife calls her ."
    sources=[{'source_id':'c1','quote':raw}]
    result=story_roles._canonical_quotes([{'source_id':'c1','quote':'Maya, the station doctor, waits on the road.'}],sources)
    assert result==[{'source_id':'c1','quote':'Maya , the station doctor , waits on the road .'}]
    assert not story_roles._canonical_quotes([{'source_id':'c1','quote':'Maya is the station doctor.'}],sources)
    assert not story_roles._canonical_quotes([{'source_id':'c1','quote':"Alex's wife calls her."}],
        [{'source_id':'c1','quote':"Alex falsely claims that Dr. Alex's wife calls her."}])


@pytest.mark.parametrize('ids,accepted',[([1],True),([0],False),([999],False),([True],False)])
def test_numbered_evidence_selects_real_source_sentences_only(env,monkeypatch,ids,accepted):
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':'Maya is the station doctor.'}])
    def fake(client,prompt,**kwargs):
        props=kwargs['schema']['properties']
        if 'is_role' in props:
            return {'supported':True,'is_role':True,'reason':'Explicit job.','support_ids':ids}
        if 'supported' in props:return {'supported':True,'reason':'The quotation states her job.'}
        return {'text':'Station doctor.','category':'occupation'}
    monkeypatch.setattr(story_roles.llm,'ask_json',fake)
    draft=story_roles.draft_from_summaries(env.db,env.char,1,3,object())
    assert bool(draft)==accepted
    if accepted:
        assert draft['evidence_bundle']['support_quotes']==[{'source_id':'tmdb:1:1','quote':'Maya is the station doctor.'}]
        assert story_roles.save_generated(env.db,env.char,draft,1,3)


def test_identical_full_name_cast_variants_share_role_evidence_only(env):
    env.db.add_character('maya-young','fixture','Maya Reed',first_season=1,first_episode=1)
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':'Maya Reed is the station doctor.'}])
    cast=story_roles._role_cast(env.db,env.char)
    assert story_roles._role_mentions('Maya Reed is the station doctor.',cast)=={'maya','maya-young'}
    assert story_roles._safe_sources(env.db,env.char,1,3)
    assert env.db.get_character('maya-young')['character_id']=='maya-young'


def test_same_first_name_distinct_people_remain_ambiguous(env):
    env.db.add_character('maya-other','fixture','Maya Carter',first_season=1,first_episode=1)
    cast=story_roles._role_cast(env.db,env.char)
    assert story_roles._role_mentions('Maya is the station doctor.',cast)==set()
    assert story_roles._role_mentions('Maya Reed is the station doctor.',cast)=={'maya'}


def test_unmet_identically_named_variant_still_withholds_role_evidence(env):
    env.db.add_character('maya-future','fixture','Maya Reed',first_season=1,first_episode=5)
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':'Maya Reed is the station doctor.'}])
    assert story_roles._safe_sources(env.db,env.char,1,3)==[]


@pytest.mark.parametrize('selected,accepted',[(1,True),(0,False),(999,False),(True,False)])
def test_quote_first_proposal_must_use_a_real_source_sentence(env,monkeypatch,selected,accepted):
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':'Maya is the station doctor.'}])
    def fake(client,prompt,**kwargs):
        props=kwargs['schema']['properties']
        if 'is_role' in props:return {'supported':True,'is_role':True,'reason':'Explicit job.','support_ids':[1]}
        if 'supported' in props:return {'supported':True,'reason':'Correct job.'}
        return {'text':'Station doctor.','category':'occupation','support_id':selected}
    monkeypatch.setattr(story_roles.llm,'ask_json',fake)
    draft=story_roles.draft_from_summaries(env.db,env.char,1,3,object(),quote_first=True)
    assert bool(draft)==accepted


def test_quote_first_keeps_full_audited_source_and_an_earlier_rewind_cache(env,monkeypatch):
    env.db.store_episode_sources('fixture',[
        {'season':1,'episode':1,'overview':'Maya is the station doctor.'},
        {'season':1,'episode':2,'overview':'Maya waits outside the station.'}])
    def fake(client,prompt,**kwargs):
        props=kwargs['schema']['properties']
        if 'is_role' in props:return {'supported':True,'is_role':True,'reason':'Explicit job.','support_ids':[1]}
        if 'supported' in props:return {'supported':True,'reason':'Correct job.'}
        return {'text':'Station doctor.','category':'occupation','support_id':1}
    monkeypatch.setattr(story_roles.llm,'ask_json',fake)
    env.db.save_story_role('maya',1,2,'Earlier generated version.',source='ai')
    draft=story_roles.draft_from_summaries(env.db,env.char,1,3,object(),quote_first=True)
    assert draft['episode']==1 and len(draft['evidence_bundle']['sources'])==1
    assert story_roles.save_generated(env.db,env.char,draft,1,3)
    assert story_roles.for_character(env.db,env.char,1,2)['text']=='Station doctor.'
    assert story_roles.for_character(env.db,env.char,1,3)['text']=='Station doctor.'
    env.db._conn.execute('DELETE FROM episode_sources WHERE episode=2');env.db._conn.commit()
    assert story_roles.for_character(env.db,env.char,1,2)['text']=='Station doctor.'


def test_refresh_ai_never_overrides_user_roles_even_after_rewind(env,monkeypatch):
    import importlib.util
    from pathlib import Path
    spec=importlib.util.spec_from_file_location('role_batch_refresh',Path(__file__).parents[1]/'scripts/generate_roles.py')
    batch=importlib.util.module_from_spec(spec);spec.loader.exec_module(batch)
    env.db.save_story_role('maya',1,7,'My deliberately later note.')
    def forbidden(*a,**k):raise AssertionError('Do not spend credit regenerating a user role')
    monkeypatch.setattr(story_roles,'draft_from_summaries',forbidden)
    assert batch.generate(env.db,config_store.read_config(env.cfg),object(),refresh_ai=True)['kept_existing']==1


@pytest.mark.parametrize('draft',[
    {'text':'Maya is a secret agent.','season':1,'episode':1},
    {'text':'Maya is the station doctor.','season':1,'episode':3},
    {'text':'the station doctor','season':1,'episode':1},
    {'text':'','season':0,'episode':0},
])
def test_draft_abstains_on_invented_or_wrong_evidence(env,monkeypatch,draft):
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':'Maya is the station doctor.'}])
    monkeypatch.setattr(story_roles.llm,'ask_json',lambda *a,**k:draft)
    assert story_roles.draft_from_summaries(env.db,env.char,1,3,object()) is None


def test_draft_skips_damaged_source_without_paid_call(env,monkeypatch):
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':'Maya is the station doctor.'}])
    env.db._conn.execute("UPDATE episode_sources SET source_sha256='bad'");env.db._conn.commit()
    def forbidden(*a,**k): raise AssertionError('No paid call without usable sources')
    monkeypatch.setattr(story_roles.llm,'ask_json',forbidden)
    assert story_roles.draft_from_summaries(env.db,env.char,1,3,object()) is None
    assert env.client.post(PATH+'/draft').status_code==400


def test_draft_api_rechecks_position_after_request_and_honours_disabled_keys(env,monkeypatch):
    env.keys.store['ANTHROPIC_API_KEY']='fixture-not-real'
    def rewind(*a,**k):
        config_store.update_config(env.cfg,{'episode':2})
        return {'text':'Secret','season':1,'episode':2}
    monkeypatch.setattr(story_roles,'draft_from_summaries',rewind)
    assert env.client.post(PATH+'/draft').status_code==409
    config_store.update_config(env.cfg,{'disabled_keys':['ANTHROPIC_API_KEY']})
    assert env.client.post(PATH+'/draft').status_code==400


def test_draft_api_returns_reviewable_text_without_saving(env,monkeypatch):
    env.keys.store['ANTHROPIC_API_KEY']='fixture-not-real'
    public={'text':'Maya is a doctor.','season':1,'episode':1,'quote':'Maya is a doctor.'}
    draft={**public,'evidence_bundle':{'redacted_names':['Ben Stone','Al Young']}}
    monkeypatch.setattr(story_roles,'draft_from_summaries',lambda *a,**k:draft)
    before=list(env.db._conn.iterdump())
    result=env.client.post(PATH+'/draft')
    assert result.status_code==200 and result.json()=={'draft':public,'saved':False}
    assert 'Ben Stone' not in result.text and 'Al Young' not in result.text
    assert list(env.db._conn.iterdump())==before


def test_new_table_migration_preserves_existing_notes(env):
    before=(env.db.get_character('maya'),env.db.get_character_arc('maya',1,1))
    path=env.db._path
    env.db._conn.execute('DROP TABLE story_roles');env.db._conn.commit()
    second=CharacterDB(path)
    assert (second.get_character('maya'),second.get_character_arc('maya',1,1))==before
    assert second.get_story_role_before('maya',1,3) is None
    second.close()


def test_generated_role_revalidates_evidence_and_rewinds(env):
    e=env
    quote='Maya is the station doctor. She welcomes newcomers.'
    e.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':quote}])
    draft={'text':'Maya is the station doctor.','season':1,'episode':1,'quote':quote}
    before=(e.db.get_character('maya'),e.db.get_character_arc('maya',1,1))
    assert story_roles.save_generated(e.db,e.char,draft,1,3)
    assert story_roles.for_character(e.db,e.char,1,2)['origin']=='ai'
    assert story_roles.for_character(e.db,e.char,1,1) is None
    assert (e.db.get_character('maya'),e.db.get_character_arc('maya',1,1))==before
    e.db._conn.execute("UPDATE episode_sources SET overview='A changed source.'");e.db._conn.commit()
    assert story_roles.for_character(e.db,e.char,1,3) is None


def test_generated_role_never_overwrites_a_user_version_or_creates_orphans(env):
    e=env
    quote='Maya is the station doctor.'
    e.db.store_episode_sources('fixture',[{'season':1,'episode':2,'overview':quote}])
    e.db.save_story_role('maya',1,1,'My own role.')
    assert not story_roles.save_generated(e.db,e.char,{'text':quote,'quote':quote,'season':1,'episode':2},1,3)
    assert story_roles.for_character(e.db,e.char,1,3)['text']=='My own role.'
    e.db.save_story_role('nonexistent',1,1,'An orphan')
    assert e.db.get_story_role_before('nonexistent',1,3) is None


@pytest.mark.parametrize('quote,selection',[
    ('Alex falsely claims that Maya is the station doctor.','Maya is the station doctor.'),
    ('Maya is the station doctor, according to an unconfirmed allegation.','Maya is the station doctor'),
    ('Maya is not the station doctor.','the station doctor.'),
])
def test_generated_roles_cannot_strip_qualifications(env,monkeypatch,quote,selection):
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':quote}])
    draft={'text':selection,'quote':quote,'season':1,'episode':1}
    monkeypatch.setattr(story_roles.llm,'ask_json',lambda *a,**k:draft)
    assert story_roles.draft_from_summaries(env.db,env.char,1,3,object()) is None
    assert not story_roles.save_generated(env.db,env.char,draft,1,3)


@pytest.mark.parametrize('change',[
    {'text':'Maya is a secret agent.'}, {'season':1,'episode':3},
    {'quote':'Invented source.'}, {'episode':True},
])
def test_generated_role_rejects_fabrication_and_current_or_invalid_dates(env,change):
    quote='Maya is the station doctor.'
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':quote}])
    draft={'text':quote,'quote':quote,'season':1,'episode':1,**change}
    assert not story_roles.save_generated(env.db,env.char,draft,1,3)


def test_batch_uses_saved_position_and_preserves_roles_and_notes(env,monkeypatch):
    import importlib.util
    from pathlib import Path
    spec=importlib.util.spec_from_file_location('generate_roles',Path(__file__).parents[1]/'scripts/generate_roles.py')
    batch=importlib.util.module_from_spec(spec);spec.loader.exec_module(batch)
    quote='Maya is the station doctor.'
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':quote}])
    calls=[]
    def draft(db,char,season,episode,client):
        calls.append((char['character_id'],season,episode))
        return {'text':quote,'quote':quote,'season':1,'episode':1}
    monkeypatch.setattr(story_roles,'draft_from_summaries',draft)
    cfg=config_store.read_config(env.cfg)
    result=batch.generate(env.db,cfg,object())
    assert calls==[('maya',1,3)] and result['saved']==1
    assert batch.generate(env.db,cfg,object())['kept_existing']==1
    assert len(calls)==1


@pytest.mark.parametrize('text,expected',[
    ('Maya is the station doctor.',True),
    ("Alex's wife, Maya Reed, returns home.",True),
    ('Station doctor Maya returns home.',True),
    ('Maya searches for the doctor.',False),
    ('Maya is looking for a doctor.',False),
    ('Maya is with the doctor.',False),
    ('Maya steps up and embraces her new role.',False),
    ('Maya urges Alex to talk to his father.',False),
    ("Maya's new boyfriend wants to go home.",False),
])
def test_role_selection_requires_an_explicit_role_for_this_character(env,text,expected):
    cast=tuple((c['character_id'],c['character_name']) for c in env.db.get_show_characters('fixture'))
    assert story_roles._expresses_role(text,env.char,cast)==expected
