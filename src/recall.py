"""Extractive, source-backed reminders. No language model, inferred relationships or network calls."""
from collections import defaultdict
from functools import lru_cache
import hashlib
import re

import spoiler

MAX_OVERVIEW = 650
_GENERIC = {'the','a','an','young','old','man','woman','boy','girl','doctor','dr','mr','mrs','ms',
            'mother','father','unknown','uncredited','officer','agent','captain','detective'}
_COMMON_NAMES = {'will','may','hope','rose','mark','bill','faith','grace','summer','dawn','joy',
                 'rich','art','chase','hunter','pat','rob','nick','dean'}
_HINDSIGHT = re.compile(r'\b(?:eventually|ultimately|unbeknownst|in later episodes|will later|later revealed)\b',re.I)


def digest(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def source_url(tmdb_id, season, episode):
    if type(tmdb_id) is not int or tmdb_id <= 0: return None
    return f'https://www.themoviedb.org/tv/{tmdb_id}/season/{season}/episode/{episode}'


@lru_cache(maxsize=64)
def _patterns(cast):
    aliases=defaultdict(set)
    for cid,name in cast:
        name=' '.join(name.split())
        if not name: continue
        if len(name.split())>1 or name.casefold() not in (_GENERIC|_COMMON_NAMES):
            aliases[name.casefold()].add(cid)
        parts=name.split()
        if len(parts)>1 and parts[-1].rstrip('.').casefold() in {'jr','sr','ii','iii','iv'}:
            base=' '.join(parts[:-1]).rstrip(',')
            suffix=parts[-1].rstrip('.')
            for separator in (' ', ', '):
                for dot in ('', '.'):
                    aliases[(base+separator+suffix+dot).casefold()].add(cid)
        first=name.split()[0].strip('.,')
        if len(first)>=3 and first.casefold() not in (_GENERIC|_COMMON_NAMES):
            aliases[first.casefold()].add(cid)
    return [(re.compile(r'(?<!\w)'+re.escape(alias)+r'(?!\w)',re.I),ids)
            for alias,ids in aliases.items()]


def mentions(text, cast):
    matches=[]
    for pattern,ids in _patterns(tuple(cast)):
        for match in pattern.finditer(text):
            matches.append((match.start(),match.end(),ids))
    result=set()
    for start,end,ids in matches:
        if len(ids)!=1: continue
        if any(a<=start and b>=end and (a<start or b>end) for a,b,_ in matches): continue
        result.update(ids)
    return result


def _hidden_mention(text, hidden):
    # Suppress the whole quote, rather than alter its meaning by editing pieces out.
    for pattern,ids in _patterns(tuple(hidden)):
        if pattern.search(text): return True
    for _,name in hidden:
        first=name.split()[0].strip('.,') if name.split() else ''
        if len(first)>=2 and first.casefold() not in _GENERIC:
            flags=0 if first.casefold() in _COMMON_NAMES else re.I
            if re.search(r'(?<!\w)'+re.escape(first)+r'(?!\w)',text,flags): return True
    return False


def for_character(db, char, season, episode):
    result={'previously':[], 'connections':[], 'policy':'completed_episodes_only', 'status':'no_sources'}
    show=db.get_show(char['show_id']) or {}
    rows=db.get_episode_sources(char['show_id'],before=(season,episode),limit=80)
    if not rows: return result
    result['status']='no_supported_context'
    chars=db.get_show_characters(char['show_id'])
    cast=tuple((c['character_id'],c['character_name']) for c in chars)
    visible={}
    hidden=[]
    for c in chars:
        arc,_=spoiler.pick_arc(db,c['character_id'],season,episode,None)
        if spoiler.is_met(c,season,episode,arc,None): visible[c['character_id']]=c
        elif c['character_id']!=char['character_id']: hidden.append((c['character_id'],c['character_name']))
    connected=set()
    for row in rows:
        raw=row['overview']
        quote=raw.strip()
        if (not quote or len(quote)>MAX_OVERVIEW or digest(raw)!=row['source_sha256']
                or (row['season'],row['episode']) >= (season,episode)
                or _HINDSIGHT.search(quote) or _hidden_mention(quote,hidden)):
            continue
        ids=mentions(quote,cast)
        if char['character_id'] not in ids: continue
        url=source_url(show.get('tmdb_id'),row['season'],row['episode'])
        if url is None: continue
        evidence={'quote':quote,'season':row['season'],'episode':row['episode'],
                  'source_url':url,'source_label':'TMDB episode summary',
                  'source_sha256':row['source_sha256'],
                  'quote_start':raw.index(quote),'quote_end':raw.index(quote)+len(quote)}
        if not result['previously']: result['previously'].append(evidence)
        for cid in sorted(ids-{char['character_id']}):
            if cid in visible and cid not in connected and len(result['connections'])<3:
                result['connections'].append({'character_id':cid,'name':visible[cid]['character_name'],
                    'label':'Shared episode context','context':evidence})
                connected.add(cid)
        if len(connected)>=3: break
    if result['previously']: result['status']='available'
    return result
