"""Read-only intake of opt-in evaluation frames. Never creates labels or screenshots."""
from __future__ import annotations

from datetime import datetime,timezone
import json
from pathlib import Path
import sqlite3
import unicodedata
from uuid import UUID

from dataset import digest,file_hash,write_json

KINDS={'extra','not_in_gallery','cant_determine','false_detection'}


def now():return datetime.now(timezone.utc).isoformat()


def read_label(data_dir,fid):
    UUID(fid)
    path=Path(data_dir)/'eval/labels'/(fid+'.jsonl')
    if path.is_symlink():raise ValueError('Label journal must not be a symlink.')
    if not path.exists():return None,None
    events=[json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    labels=[e for e in events if e.get('event')=='label']
    if not labels:return None,None
    label=labels[-1]
    # A later reveal also excludes the frame from new automation.
    if any(e.get('event')=='reveal' for e in events):label=dict(label,prediction_revealed=True)
    return label,digest(json.dumps(label,sort_keys=True,separators=(',',':')).encode())


def cast_actors(data_dir):
    path=Path(data_dir)/'goldfish-brain.db'
    con=sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True);con.row_factory=sqlite3.Row
    rows=[dict(r) for r in con.execute("SELECT characters.* FROM characters JOIN shows USING(show_id) WHERE shows.status='ready'")]
    con.close();by_name={}
    for c in rows:
        if c.get('actor_tmdb_id'):by_name.setdefault((c.get('actor_name') or '').casefold(),set()).add(c['actor_tmdb_id'])
    result={};shows={}
    for c in rows:
        choices=by_name.get((c.get('actor_name') or '').casefold(),set())
        aid=c.get('actor_tmdb_id') or (next(iter(choices)) if len(choices)==1 else None)
        name=' '.join(unicodedata.normalize('NFKC',c.get('actor_name') or '').casefold().split())
        actor='tmdb:'+str(aid) if aid else 'name:'+name if name else None
        if actor:result[c['character_id']]=actor;shows.setdefault(c['show_id'],set()).add(actor)
    return result,shows


def episode_role(group,show,actors,plan):
    if group in plan['historical_groups']:return 'historical_development'
    if show in plan['training_shows'] or set(actors)&set(plan['training_actors']):
        return 'validation' if int(digest((str(plan['seed'])+group).encode())[:8],16)%3==0 else 'train'
    return 'reserved_final'


def refresh_queue(data_dir,base_manifest,path):
    """Freeze roles before labels, by episode, preserving previous assignments forever."""
    data_dir=Path(data_dir);path=Path(path);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
    frames=data_dir/'eval/frames'
    if frames.is_symlink():raise ValueError('Evaluation frame folder must not be a symlink.')
    actor_for,shows=cast_actors(data_dir)
    if path.exists():
        state=json.loads(path.read_text())
        if state['base_dataset_sha256']!=base_manifest['_sha256']:raise ValueError('Queue belongs to another frozen dataset.')
    else:
        state={'schema_version':1,'created_at':now(),'base_dataset_sha256':base_manifest['_sha256'],
            'seed':base_manifest['seed'],'training_actors':sorted({r['actor_id'] for r in base_manifest['references'] if r['split']=='train'}),
            'training_shows':sorted({r['show_id'] for r in base_manifest['references'] if r['split']=='train'}),
            'historical_groups':sorted({r['group'] for r in base_manifest['development_faces']}),
            'historical_hashes':sorted({r['frame_sha256'] for r in base_manifest['development_faces']}),'frames':{}}
    seen=set();before=datetime.fromisoformat(state['created_at'])
    for file in sorted(frames.glob('*.json')):
        if file.is_symlink():continue
        fid=file.stem;UUID(fid);frame=json.loads(file.read_text())
        if frame.get('id')!=fid:raise ValueError('Frame ID mismatch.')
        image=frames/(fid+'.jpg')
        if image.is_symlink() or file_hash(image)!=frame['image_sha256']:raise ValueError('Captured image changed; automation stopped.')
        seen.add(fid);group=f"{frame['show_id']}:S{frame['season']}E{frame['episode']}"
        entry=state['frames'].get(fid)
        if entry and (entry['image_sha256']!=frame['image_sha256'] or entry['group']!=group):raise ValueError('Frozen queue entry changed.')
        if not entry:
            historical=(datetime.fromisoformat(frame['captured_at'])<=before or frame['image_sha256'] in state['historical_hashes'])
            role='historical_development' if historical else episode_role(group,frame['show_id'],shows.get(frame['show_id'],()),state)
            entry={'id':fid,'show_id':frame['show_id'],'group':group,'image_sha256':frame['image_sha256'],
                   'captured_at':frame['captured_at'],'role':role};state['frames'][fid]=entry
            if historical and frame['image_sha256'] not in state['historical_hashes']:
                state['historical_hashes'].append(frame['image_sha256'])
        label,label_hash=read_label(data_dir,fid)
        entry.update(label_sha256=label_hash,revision=label.get('revision') if label else None,
            eligible_faces=0,unknown_faces=0,status='needs_human_labels')
        if label:
            if label.get('prediction_revealed'):entry['status']='excluded_prediction_revealed'
            else:
                known=sum(face.get('identity') not in KINDS and actor_for.get(face.get('identity')) in state['training_actors']
                          for face in label.get('faces',[]))
                unknown=sum(face.get('identity') in ('extra','not_in_gallery') for face in label.get('faces',[]))
                entry.update(eligible_faces=known,unknown_faces=unknown)
                entry['status']='labelled'
                if entry['role']=='reserved_final':
                    entry['status']='final_ready' if label.get('complete') else 'final_needs_complete_labels'
        if entry['role']=='reserved_final' and set(shows.get(frame['show_id'],()))&set(state['training_actors']):
            entry['status']='blocked_actor_overlap'
        if not shows.get(frame['show_id']):entry.update(status='blocked_show_unavailable',eligible_faces=0,unknown_faces=0)
    for fid,entry in state['frames'].items():
        if fid not in seen:entry.update(status='deleted',eligible_faces=0,unknown_faces=0)
    groups_by_hash={}
    for entry in state['frames'].values():
        if entry['status']!='deleted':groups_by_hash.setdefault(entry['image_sha256'],set()).add(entry['group'])
    for entry in state['frames'].values():
        if entry['status']!='deleted' and len(groups_by_hash[entry['image_sha256']])>1:
            entry.update(status='blocked_duplicate_episode',eligible_faces=0,unknown_faces=0)
    state['updated_at']=now()
    state['summary']={role:{
        'frames':sum(e['role']==role and e['status']!='deleted' for e in state['frames'].values()),
        'needs_labels':sum(e['role']==role and e['status'] in ('needs_human_labels','final_needs_complete_labels') for e in state['frames'].values()),
        'eligible_faces':sum(e['eligible_faces'] for e in state['frames'].values() if e['role']==role and e['status']=='labelled')}
        for role in ('train','validation','reserved_final','historical_development')}
    state['labelling_url']='http://127.0.0.1:8000/ui/#/eval'
    write_json(path,state);return state
