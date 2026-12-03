"""Private, immutable experiment manifests. No app writes, networking or model imports."""
from __future__ import annotations

import hashlib
import json
import random
from collections import defaultdict
from pathlib import Path


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def file_hash(path):
    h=hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()


def write_json(path,value):
    path=Path(path)
    raw=json.dumps(value,sort_keys=True,indent=2,allow_nan=False).encode()
    temp=path.with_suffix(path.suffix+'.tmp')
    temp.write_bytes(raw);temp.chmod(0o600);temp.replace(path)


def image_group(image):
    """A simple dHash for grouping near-identical source photos before augmentation."""
    import cv2
    grey=cv2.cvtColor(image,cv2.COLOR_BGR2GRAY)
    small=cv2.resize(grey,(9,8),interpolation=cv2.INTER_AREA)
    bits=(small[:,1:]>small[:,:-1]).reshape(-1)
    return sum(int(v)<<i for i,v in enumerate(bits))


def source_groups(rows):
    parent=list(range(len(rows)))
    def root(i):
        while parent[i]!=i:parent[i]=parent[parent[i]];i=parent[i]
        return i
    for i,a in enumerate(rows):
        for j in range(i):
            b=rows[j]
            if a['source_sha256']==b['source_sha256'] or bin(a['dhash']^b['dhash']).count('1')<=4:
                parent[root(i)]=root(j)
    groups=defaultdict(list)
    for i,row in enumerate(rows):groups[root(i)].append(row)
    return list(groups.values())


def partition(rows,held_shows,held_actors,seed=41):
    """Split whole source-photo clusters. All held-show actors stay out across every show."""
    grouped=defaultdict(list)
    excluded=set(held_actors)
    excluded.update(r['actor_id'] for r in rows if r['show_id'] in held_shows)
    for r in rows:
        r=dict(r,split='enrollment_only')
        grouped[r['actor_id']].append(r)
    result=[]
    for actor,items in sorted(grouped.items()):
        groups=source_groups(items)
        if actor not in excluded and len(groups)>=3:
            groups.sort(key=lambda g:min(r['source_sha256'] for r in g))
            random.Random(f'{seed}:{actor}').shuffle(groups)
            for i,group in enumerate(groups):
                for row in group:row['split']='validation' if i==0 else 'train'
        result.extend(items)
    train_ids={r['actor_id'] for r in result if r['split']=='train'}
    val_ids={r['actor_id'] for r in result if r['split']=='validation'}
    if len(train_ids)<2 or train_ids!=val_ids:
        raise ValueError('Need at least two non-held-out actors with three independent reference-photo groups each.')
    if train_ids & excluded:raise ValueError('Held-out actor leaked into training.')
    hashes={s:{r['source_sha256'] for r in result if r['split']==s} for s in ('train','validation')}
    if hashes['train'] & hashes['validation']:raise ValueError('A source photo crosses training/validation.')
    return result


def crop_path(root,row):
    root=Path(root).resolve();relative=Path(row['crop'])
    if relative.is_absolute():raise ValueError('Crop path must be relative to the dataset.')
    path=root/relative
    if path.is_symlink() or not path.resolve().is_relative_to(root):raise ValueError('Invalid crop path.')
    if file_hash(path)!=row['crop_sha256']:raise ValueError('A frozen crop changed; prepare a new dataset.')
    return path


def load_manifest(root):
    root=Path(root);raw=(root/'manifest.json').read_bytes();m=json.loads(raw)
    if m.get('schema_version')!=1:raise ValueError('Unsupported dataset schema.')
    m['_sha256']=digest(raw)
    train={r['actor_id'] for r in m['references'] if r['split']=='train'}
    held=set(m['held_out_actors'])
    if train & held:raise ValueError('Held-out actors overlap training.')
    train_hashes={r['source_sha256'] for r in m['references'] if r['split']=='train'}
    val_hashes={r['source_sha256'] for r in m['references'] if r['split']=='validation'}
    if train_hashes & val_hashes:raise ValueError('Source photos overlap training and validation.')
    if any(r['show_id'] in m['held_out_shows'] for r in m['references'] if r['split']=='train'):
        raise ValueError('Held-out show overlaps training.')
    for row in m['references']+m['development_faces']:crop_path(root,row)
    return m
