"""A shared, local timeline. Real verified markers only; never estimate reveal times."""
import json
import math
import re
import threading
from datetime import datetime, timezone
from uuid import uuid4
from typing import Optional

from pydantic import BaseModel, Field, StrictBool, StrictInt, StrictStr, model_validator

import recall
import spoiler
import story_roles

_visual_lock = threading.Lock()
_visual_observations = {}  # bounded session evidence, never persisted recognition trust


class Playback(BaseModel):
    watch_id: StrictStr = Field(pattern=r'^\d{1,20}$')
    seconds: float = Field(ge=0, allow_inf_nan=False, strict=True)
    duration: float = Field(gt=0, le=86400, allow_inf_nan=False, strict=True)
    subtitle: Optional[StrictStr] = Field(default=None, max_length=1000)
    observed_at: Optional[float] = Field(default=None, ge=0, allow_inf_nan=False, strict=True)
    context_epoch: Optional[StrictStr] = Field(default=None, max_length=80)

    @model_validator(mode='after')
    def within_video(self):
        if self.seconds > self.duration:
            raise ValueError('Playback must be within this video.')
        if self.observed_at is not None and not self.seconds <= self.observed_at <= self.duration:
            raise ValueError('Capture interval must be within this video.')
        return self


class EventBody(BaseModel):
    season: StrictInt = Field(ge=1,le=50)
    episode: StrictInt = Field(ge=1,le=500)
    watch_id: StrictStr = Field(pattern=r'^\d{1,20}$')
    duration: float = Field(gt=0,le=86400,allow_inf_nan=False,strict=True)
    reveal_at: float = Field(ge=0,allow_inf_nan=False,strict=True)
    text: StrictStr = Field(min_length=1,max_length=300)
    character_ids: list[StrictStr] = Field(default_factory=list,max_length=20)
    introduces: StrictBool = False
    verified: StrictBool


def save(db,show_id,body):
    if (not body.verified or not body.text.strip() or body.reveal_at>body.duration
            or (body.introduces and not body.character_ids)):
        raise ValueError('Confirm the fact and its real reveal time; time must be within the video.')
    cast={c['character_id'] for c in db.get_show_characters(show_id)}
    if not db.get_show(show_id) or not set(body.character_ids)<=cast:
        raise ValueError('Choose characters from this show.')
    eid=str(uuid4())
    with db._conn:
        db._conn.execute('''INSERT INTO timeline_events
            SELECT ?,?,?,?,?,?,?,?,?,?,? WHERE EXISTS (SELECT 1 FROM shows WHERE show_id=?)''',
            (eid,show_id,body.season,body.episode,body.watch_id,body.duration,body.reveal_at,
             body.text.strip(),json.dumps(list(dict.fromkeys(body.character_ids))),int(body.introduces),
             datetime.now(timezone.utc).isoformat(),show_id))
    return eid


def rows(db,show_id):
    if not db._conn.execute("SELECT 1 FROM sqlite_master WHERE name='timeline_events' AND type='table'").fetchone():return []
    result=[]
    for row in db._conn.execute('SELECT * FROM timeline_events WHERE show_id=? ORDER BY season,episode,reveal_at,event_id',(show_id,)):
        item=dict(row)
        try:item['character_ids']=json.loads(item['character_ids'])
        except (ValueError,TypeError):continue
        if (not isinstance(item['character_ids'],list) or any(not isinstance(c,str) for c in item['character_ids'])
                or not isinstance(item['text'],str) or not item['text'].strip() or len(item['text'])>300
                or not isinstance(item['watch_id'], str) or not re.fullmatch(r'\d{1,20}',item['watch_id'])
                or type(item['season']) is not int or not 1 <= item['season'] <= 50
                or type(item['episode']) is not int or not 1 <= item['episode'] <= 500
                or item['introduces'] not in (0, 1)
                or not all(type(item[k]) in (int,float) and math.isfinite(item[k]) for k in ('duration','reveal_at'))
                or not 0<=item['reveal_at']<=item['duration']<=86400 or item['duration']<=0):continue
        result.append(item)
    return result


def clean_playback(playback):
    if isinstance(playback,Playback):playback=playback.model_dump()
    if not isinstance(playback,dict):return None
    try:
        if any(type(playback[k]) not in (int,float) for k in ('seconds','duration')):return None
        p=Playback(**playback)
        return p if p.seconds<=p.duration else None
    except (ValueError,TypeError,KeyError):return None


def context(db,show_id,season,episode,playback=None):
    p=clean_playback(playback);eligible=[]
    for event in rows(db,show_id):
        at=(event['season'],event['episode'])
        if at>(season,episode):continue
        if at==(season,episode) and (p is None or p.watch_id!=event['watch_id']
                or abs(p.duration-event['duration'])>1 or p.seconds<event['reveal_at']):continue
        eligible.append(event)
    cast=db.get_show_characters(show_id)
    cast_ids = {c['character_id'] for c in cast}
    eligible = [e for e in eligible if set(e['character_ids']) <= cast_ids]
    introduced={cid for e in eligible if e['introduces'] for cid in e['character_ids']}
    met=set(introduced)
    if p is not None:
        with _visual_lock:
            for (sid,s,e,watch,duration,cid,epoch),at in _visual_observations.items():
                if (sid == show_id and (s,e) == (season,episode) and watch == p.watch_id
                        and epoch == p.context_epoch and abs(duration-p.duration) <= 1 and at <= p.seconds
                        and cid in cast_ids):
                    met.add(cid)
    previously_met=set()
    for c in cast:
        arc,_=spoiler.pick_arc(db,c['character_id'],season,episode,None)
        if spoiler.is_met(c,season,episode,arc,None):
            met.add(c['character_id'])
            previously_met.add(c['character_id'])
    hidden=hidden_cast(db,show_id,met)
    visible=[e for e in eligible if set(e['character_ids'])<=met
             and not recall._hidden_mention(e['text'],hidden) and not recall._HINDSIGHT.search(e['text'])]
    return {'events':visible,'introduced':introduced,'met':met,'previously_met':previously_met,'playback':p}


def hidden_cast(db, show_id, met):
    return [(c['character_id'], name) for c in db.get_show_characters(show_id)
            if c['character_id'] not in met
            for name in {c['character_name'], story_roles._plain_name(c['character_name'])}]


def remember_visual(char, season, episode, playback):
    """A confidently identified face is visual evidence after the capture END, not human verification.

    The caller admits only the confident tier under the consent/config lock. Unknown or future
    first-appearance metadata cannot be corrected this way. No untimed story is unlocked.
    """
    p = clean_playback(playback)
    first = (char.get('first_season'), char.get('first_episode'))
    if (p is None or p.observed_at is None or any(type(x) is not int or x < 1 for x in first)
            or first > (season,episode)):
        return
    key=(char['show_id'],season,episode,p.watch_id,p.duration,char['character_id'],p.context_epoch)
    with _visual_lock:
        _visual_observations[key] = min(_visual_observations.get(key,p.observed_at),p.observed_at)
        while len(_visual_observations) > 200:
            del _visual_observations[next(iter(_visual_observations))]


def clear_visual():
    with _visual_lock:
        _visual_observations.clear()


def for_card(ctx,character_id,season,episode):
    facts=[e for e in ctx['events'] if character_id in e['character_ids']]
    return {'policy':'verified_timeline','events':[
        {k:e[k] for k in ('event_id','text','season','episode','reveal_at')}
        | {'current_episode':(e['season'],e['episode'])==(season,episode)} for e in facts[-4:]]}


def prompt_context(ctx):
    return '\n'.join(f"S{e['season']}E{e['episode']} at {int(e['reveal_at'])//60}:{int(e['reveal_at'])%60:02d}: {e['text']}"
                     for e in ctx['events'][-12:])
