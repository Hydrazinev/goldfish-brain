"""Episode import is local fake HTML: never fetch biographies or live data during tests."""
from types import SimpleNamespace

import pytest
import role_sources
import story_roles
from test_story_roles import env


def table(season,rows,header='No. in season'):
    return f'<h3>Season {season} (2020)</h3><table class="wikiepisodetable"><tr><th>No. overall</th><th>{header}</th><th>Title</th></tr>{rows}</table>'


def episode(overall,number,text,attrs=''):
    return f'<tr class="vevent"><th>{overall}</th><td {attrs}>{number}</td><td>Title</td></tr><tr class="expand-child"><td class="description">{text}</td></tr>'


def test_imports_only_explicit_completed_episode_rows_and_strips_citations():
    html=('<p>Unbounded future biography.</p>'+table(1,episode(1,1,'Maya leads the rescue team.<sup>citation</sup>')+
          episode(2,2,'Current episode secret.'))+table(2,episode(3,1,'Future season secret.')))
    rows=role_sources.parse_episode_rows(html,'Fixture episodes',123,'fixture',(1,2))
    assert len(rows)==1 and rows[0]['overview']=='Maya leads the rescue team.'
    assert rows[0]['source_url'].endswith('#ep1') and rows[0]['revision']==123
    assert rows[0]['season']==1 and rows[0]['episode']==1


@pytest.mark.parametrize('html',[
    table(1,episode(1,'1–2','Combined episode leak.')),
    table(1,episode(1,1,'Combined episode leak.',attrs='rowspan="2"')),
    table(1,episode(1,1,'Wrong headers.'),header='Air date'),
    '<h2>Plot</h2><p>All-season plot, including future events.</p>',
    table(1,episode(1,1,'Spanning future recap.').replace('class="description"','class="description" rowspan="2"')),
    table(1,episode(1,1,'Nested <table><tr><td class="description">Future text</td></tr></table>')),
    '<table class="wikiepisodetable"><tr><th>Season</th><th>No. in season</th><th>Title</th></tr>'+episode(1,1,'Unbound season.')+'</table>',
])
def test_ambiguous_layouts_combined_episodes_and_season_plots_abstain(html):
    assert role_sources.parse_episode_rows(html,'Fixture',123,'fixture',(1,9))==[]


def test_dedicated_season_title_is_a_valid_boundary():
    html=table(1,episode(1,1,'Maya is a doctor.')).replace('<h3>Season 1 (2020)</h3>','<h2>Episodes</h2>')
    assert role_sources.parse_episode_rows(html,'Fixture season 1',123,'fixture',(1,2))[0]['season']==1
    assert role_sources.parse_episode_rows(html,'Fixture',123,'fixture',(1,2))==[]


def test_duplicate_numbering_abstains_instead_of_overwriting():
    with pytest.raises(ValueError):
        role_sources.parse_episode_rows(table(1,episode(1,1,'One.')+episode(2,1,'Wrong duplicate.')),
                                         'Fixture',123,'fixture',(1,2))


@pytest.mark.parametrize('url',['https://evil.example/wiki/Fixture#ep1','https://en.wikipedia.org.evil.test/wiki/F#ep1',
                                'https://user@en.wikipedia.org/wiki/F#ep1','http://en.wikipedia.org/wiki/F#ep1',
                                'https://en.wikipedia.org/wiki/F?redirect=evil#ep1'])
def test_source_url_rejects_untrusted_locations(url):
    assert not role_sources.valid_url(url)


def test_imported_recap_is_separate_and_source_changes_invalidate_role(env,monkeypatch):
    rows=role_sources.parse_episode_rows(table(1,episode(1,1,'Maya directs the station rescue team.')),
                                         'Fixture episodes',123,'fixture',(1,3))
    env.db.store_role_sources('fixture',rows)
    assert env.db.get_episode_sources('fixture')==[]
    def fake(client,prompt,**kwargs):
        if 'supported' in kwargs['schema']['properties']:
            return {'supported':True,'is_role':True,'reason':'Explicit leadership.',
                    'support_quotes':[{'source_id':rows[0]['source_id'],'quote':rows[0]['overview']}]}
        return {'text':'Leads the station rescue team.','category':'affiliation',
                'evidence':[{'source_id':rows[0]['source_id']}]}
    monkeypatch.setattr(story_roles.llm,'ask_json',fake)
    draft=story_roles.draft_from_summaries(env.db,env.char,1,3,object())
    assert story_roles.save_generated(env.db,env.char,draft,1,3)
    assert story_roles.for_character(env.db,env.char,1,2)['origin']=='ai'
    assert env.db.get_role_sources('fixture',(1,1))==[]
    env.db._conn.execute("UPDATE role_sources SET overview='Changed.'");env.db._conn.commit()
    assert story_roles.for_character(env.db,env.char,1,3) is None


def test_page_refresh_removes_unverifiable_old_rows_without_touching_other_sources(env):
    rows=role_sources.parse_episode_rows(table(1,episode(1,1,'Maya is the doctor.')),
                                         'Fixture episodes',123,'fixture',(1,3))
    env.db.store_role_sources('fixture',rows)
    env.db.store_episode_sources('fixture',[{'season':1,'episode':1,'overview':'Original summary.'}])
    env.db.store_role_sources('fixture',[],page_url=role_sources.page_url('Fixture episodes'))
    assert env.db.get_role_sources('fixture',(1,3))==[]
    assert env.db.get_episode_sources('fixture')[0]['overview']=='Original summary.'


@pytest.mark.parametrize('reference',['In the next episode','In episode 3','In season two','In S1E3','Later in the series'])
def test_numbered_source_cannot_smuggle_later_episode_events(env,monkeypatch,reference):
    raw=f'Maya is a nurse. {reference}, Maya becomes the gang leader.'
    rows=role_sources.parse_episode_rows(table(1,episode(1,1,raw)),'Fixture episodes',123,'fixture',(1,2))
    env.db.store_role_sources('fixture',rows)
    def forbidden(*a,**k):raise AssertionError('A later-episode reference must not reach a model')
    monkeypatch.setattr(story_roles.llm,'ask_json',forbidden)
    assert story_roles.draft_from_summaries(env.db,env.char,1,2,object()) is None
