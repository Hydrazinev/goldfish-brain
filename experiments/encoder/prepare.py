#!/usr/bin/env python3
"""Prepare local aligned faces with the app's existing detector. Run with venv/bin/python.

Reference folder labels are weak actor labels, not newly human-verified training annotations.
All existing evaluation frames are development-only; reserve future episode groups before fitting.
"""
from __future__ import annotations

import argparse
from collections import Counter,defaultdict
from datetime import datetime,timezone
import json
from pathlib import Path
import sqlite3
import sys
import unicodedata

import cv2
import numpy as np
import onnxruntime as ort
from insightface.model_zoo.scrfd import SCRFD
from insightface.utils.face_align import norm_crop

from dataset import digest,file_hash,image_group,partition,write_json

ROOT=Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'src'))
import eval_metrics
import eval_store


def actor_key(char):
    if char.get('actor_tmdb_id'):return 'tmdb:'+str(char['actor_tmdb_id'])
    name=' '.join(unicodedata.normalize('NFKC',char.get('actor_name') or '').casefold().split())
    return 'name:'+name if name else None


def prepare(data_dir,out_dir,model_dir,seed=41):
    data_dir=Path(data_dir).resolve();out_dir=Path(out_dir).resolve();model_dir=Path(model_dir).resolve()
    if out_dir.exists():raise ValueError('Use a new output directory; existing datasets are never overwritten.')
    encoder=model_dir/'w600k_r50.onnx';detector=model_dir/'det_10g.onnx'
    if not encoder.is_file() or not detector.is_file():raise ValueError('Existing buffalo_l models are required; no model is downloaded.')
    con=sqlite3.connect((data_dir/'goldfish-brain.db').as_uri()+'?mode=ro',uri=True)
    con.row_factory=sqlite3.Row
    cast=[dict(r) for r in con.execute("SELECT characters.* FROM characters JOIN shows USING(show_id) WHERE shows.status='ready'")]
    con.close()
    by_id={c['character_id']:c for c in cast}
    # Use a shared known TMDB identity for an actor's rows lacking that field.
    named=defaultdict(set)
    for c in cast:
        if c.get('actor_tmdb_id') and c.get('actor_name'):named[c['actor_name'].casefold()].add(c['actor_tmdb_id'])
    for c in cast:
        choices=named.get((c.get('actor_name') or '').casefold(),set())
        if not c.get('actor_tmdb_id') and len(choices)==1:c['actor_tmdb_id']=next(iter(choices))
    actor_for={cid:actor_key(c) for cid,c in by_id.items()}
    frames=eval_store.list_frames(data_dir)
    held_shows=sorted({f['show_id'] for f in frames})
    held_actors={actor_for[c['character_id']] for c in cast if c['show_id'] in held_shows}
    held_actors.discard(None)
    out_dir.mkdir(parents=True,mode=0o700);(out_dir/'crops').mkdir(mode=0o700)
    created=datetime.now(timezone.utc).isoformat()
    # Reserve a genuinely new final corpus before any training. Existing episodes cannot be reused.
    write_json(out_dir/'holdout_reservation.json',{'schema_version':1,'reserved_at':created,
        'excluded_episode_groups':sorted({f"{f['show_id']}:S{f['season']}E{f['episode']}" for f in frames}),
        'existing_frame_ids':[f['id'] for f in frames],
        'purpose':'Future complete, independently labelled frames only; this reservation is not a benchmark.'})
    opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
    session=ort.InferenceSession(str(detector),sess_options=opts,providers=['CPUExecutionProvider'])
    detection=SCRFD(model_file=str(detector),session=session)
    detection.prepare(ctx_id=-1,input_size=(640,640),det_thresh=.5)
    counts=Counter();references=[];seen=defaultdict(list)

    def save_crop(crop,identifier):
        relative='crops/'+digest(identifier.encode())+'.png';path=out_dir/relative
        if not cv2.imwrite(str(path),crop):raise OSError('Could not save aligned crop.')
        path.chmod(0o600)
        return {'crop':relative,'crop_sha256':file_hash(path)}

    for c in cast:
        actor=actor_for[c['character_id']]
        if not actor:counts['missing_actor_identity']+=1;continue
        folder=data_dir/'shows'/c['show_id']/'raw'/c['character_id']
        if not folder.is_dir() or folder.is_symlink():continue
        for source in sorted(folder.iterdir()):
            if source.suffix.lower() not in ('.jpg','.jpeg','.png') or source.is_symlink():continue
            if not source.resolve().is_relative_to(data_dir):raise ValueError('Photo escaped the local data folder.')
            raw_hash=file_hash(source);image=cv2.imread(str(source))
            if image is None:counts['unreadable_reference']+=1;continue
            boxes,kps=detection.detect(image)
            good=[i for i,b in enumerate(boxes) if b[4]>=.7]
            if len(good)!=1 or kps is None:counts['reference_not_one_clean_face']+=1;continue
            crop=norm_crop(image,kps[good[0]],image_size=112)
            row={'actor_id':actor,'show_id':c['show_id'],'character_id':c['character_id'],
                'source_sha256':raw_hash,'dhash':image_group(image),
                'label_source':'actor_reference_folder_weak_label',**save_crop(crop,raw_hash+actor)}
            seen[raw_hash].append(row)
        print(json.dumps({'stage':'references','characters_done':len({r['character_id'] for rr in seen.values() for r in rr})}),flush=True)
    # Reject conflicting identity labels; collapse byte-identical photos within one identity.
    for entries in seen.values():
        if len({r['actor_id'] for r in entries})>1:counts['conflicting_reference_labels']+=len(entries);continue
        # Repeated photo records across shows are retained only once, while enrollment map remains actor based.
        references.append(sorted(entries,key=lambda r:(r['show_id'],r['character_id']))[0])
    references=partition(references,held_shows,held_actors,seed)
    train_actors={r['actor_id'] for r in references if r['split']=='train'}
    all_actor_shows=defaultdict(set)
    for c in cast:
        if actor_for[c['character_id']]:all_actor_shows[actor_for[c['character_id']]].add(c['show_id'])
    if any(all_actor_shows[a]&set(held_shows) for a in train_actors):raise ValueError('Actor crossed held-out shows.')

    development=[];used=set();frame_hash_groups={}
    for item in frames:
        f=eval_store.load_frame(data_dir,item['id']);label=eval_store.latest_label(data_dir,item['id'])
        if not label:counts['unlabelled_development_frame']+=1;continue
        if label.get('prediction_revealed'):counts['revealed_development_frame']+=1;continue
        source=eval_store.frame_path(data_dir,f['id'],'.jpg')
        source_hash=file_hash(source)
        if source_hash!=f['image_sha256']:raise ValueError('Evaluation image hash changed.')
        group=f"{f['show_id']}:S{f['season']}E{f['episode']}"
        if source_hash in frame_hash_groups and frame_hash_groups[source_hash]!=group:
            raise ValueError('Identical frame occurs under different episodes.')
        frame_hash_groups[source_hash]=group
        gallery_ids=f.get('gallery',{}).get('character_ids',[])
        if not gallery_ids or any(cid not in actor_for or actor_for[cid] is None for cid in gallery_ids):
            counts['development_missing_snapshot_gallery']+=1;continue
        gallery_actors=sorted({actor_for[cid] for cid in gallery_ids})
        available={r['actor_id'] for r in references}
        if set(gallery_actors)-available:counts['development_missing_reference_actor']+=1;continue
        truth=[t for t in label['faces'] if t['identity'] not in ('cant_determine','false_detection')]
        image=cv2.imread(str(source))
        if image is None or image.shape[:2]!=(f['height'],f['width']):raise ValueError('Evaluation image dimensions changed.')
        boxes,kps=detection.detect(image)
        predicted=[{'bbox':b[:4].tolist()} for b in boxes]
        matched=eval_metrics.match_boxes(predicted,truth)
        counts['labelled_faces_without_detected_landmarks']+=len(truth)-len(matched)
        for target_i,det_i in matched.items():
            target=truth[target_i];identity=target['identity']
            unknown=identity in ('extra','not_in_gallery')
            actor=None if unknown else actor_for.get(identity)
            if not unknown and (actor is None or actor not in gallery_actors):counts['missing_truth_identity']+=1;continue
            key=(source_hash,tuple(target['bbox']),identity)
            if key in used:counts['duplicate_development_faces']+=1;continue
            used.add(key)
            if actor in train_actors:raise ValueError('Real development identity was used in fine-tuning.')
            crop=norm_crop(image,kps[det_i],image_size=112)
            development.append({'actor_id':actor,'unknown_kind':identity if unknown else None,
                'show_id':f['show_id'],'frame_id':f['id'],'group':group,'frame_sha256':source_hash,
                'label_revision':label['revision'],'label_sha256':digest(eval_store.json_bytes(label)),
                'complete_frame':bool(label.get('complete')),'bbox':target['bbox'],
                'gallery_actors':gallery_actors,**save_crop(crop,source_hash+repr(target['bbox'])+identity)})
    manifest={'schema_version':1,'created_at':created,'seed':seed,'base_model_path':str(encoder),
        'base_model_sha256':file_hash(encoder),'detector_sha256':file_hash(detector),
        'held_out_shows':held_shows,'held_out_actors':sorted(held_actors),
        'references':references,'development_faces':development,
        'scope':'pilot_development_only','final_test_eligible':False,'excluded':dict(counts),
        'gallery_policy':'same aligned source-photo means for baseline and candidate, by actor; not the production augmented index',
        'limits':['Reference folder actor labels are weak labels, not newly human-audited identities.',
            'Current real frames were previously examined in earlier experiments and are not an untouched final test.',
            'No complete labelled frames: only explicitly labelled detected face crops are evaluated.',
            'Held-out means excluded from this fine-tuning; pretrained celebrity data may overlap actors.',
            'Exact and dHash-near-duplicate sources are grouped before augmentation; scene/photo correlations can remain.']}
    write_json(out_dir/'manifest.json',manifest)
    summary={'reference_photos':len(references),'train_photos':sum(r['split']=='train' for r in references),
        'validation_photos':sum(r['split']=='validation' for r in references),'training_actors':len(train_actors),
        'development_faces':len(development),'development_unknowns':sum(r['actor_id'] is None for r in development),
        'held_out_shows':len(held_shows),'excluded':dict(counts)}
    write_json(out_dir/'summary.json',summary)
    print(json.dumps(summary,indent=2));return manifest


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir',type=Path,default=ROOT/'data')
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--model-dir',type=Path,default=Path.home()/'.insightface/models/buffalo_l')
    p.add_argument('--seed',type=int,default=41)
    a=p.parse_args();prepare(a.data_dir,a.out_dir,a.model_dir,a.seed)
