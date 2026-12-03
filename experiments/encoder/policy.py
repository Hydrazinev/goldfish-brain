"""Fit score/margin rejection rules on validation only, never on development/test labels."""
from __future__ import annotations

import numpy as np
import torch


def normalize(x):
    n=np.linalg.norm(x,axis=-1,keepdims=True)
    if not np.isfinite(x).all() or np.any(n<1e-10):raise ValueError('Invalid validation embeddings.')
    return x/n


def validation_rows(arrays,vectors):
    vectors=normalize(vectors)
    source=(arrays['split']=='train')&arrays['original']&arrays.get('enrollment',np.ones(len(vectors),dtype=bool))
    labels=arrays['labels'];classes=sorted(set(labels[source]))
    if len(classes)<2 or classes!=list(range(len(classes))):raise ValueError('Incomplete validation enrollment gallery.')
    centres=normalize(np.stack([vectors[source&(labels==c)].mean(0) for c in classes]))
    indices=np.flatnonzero(np.isin(arrays['split'],['validation','calibration_unknown']))
    rows=[]
    for i in indices:
        scores=centres@vectors[i];rank=np.argsort(scores)[::-1]
        unknown=labels[i]<0
        rows.append({'score':float(scores[rank[0]]),'margin':float(scores[rank[0]]-scores[rank[1]]),
            'correct_top1':bool(not unknown and rank[0]==labels[i]),'unknown':bool(unknown),
            'source':str(arrays['source'][i]),'actor_id':str(arrays['actor_id'][i]),
            'condition':str(arrays['condition'][i])})
    return rows


def apply_policy(rows,policy):
    return [dict(r,accepted=bool(r['score']>=policy['score_threshold'] and r['margin']>=policy['min_margin'])) for r in rows]


def counts(rows):
    correct=sum(r['accepted'] and r['correct_top1'] for r in rows)
    wrong=sum(r['accepted'] and not r['correct_top1'] for r in rows)
    return {'correct_accepted':correct,'wrong_accepted':wrong,'rejected':len(rows)-correct-wrong,
        'known_views':sum(not r['unknown'] for r in rows),'unknown_views':sum(r['unknown'] for r in rows),
        'source_photos':len({r['source'] for r in rows}),
        'unknown_source_photos':len({r['source'] for r in rows if r['unknown']})}


def fit_policy(rows):
    unknowns={r['actor_id'] for r in rows if r['unknown'] and not r['actor_id'].startswith('unknown-face:')}
    if len(unknowns)<5 or not any(not r['unknown'] for r in rows):
        raise ValueError('Calibration needs known validation photos and at least five independent held-out distractor identities.')
    scores=np.array([r['score'] for r in rows]);margins=np.array([r['margin'] for r in rows])
    correct=np.array([r['correct_top1'] for r in rows],dtype=bool)
    thresholds=sorted({0.,.5,float(np.nextafter(scores.max(),np.inf)),*map(float,scores)})
    minimums=sorted({0.,*map(float,margins)})
    best=None
    for threshold in thresholds:
        accepted=(scores[:,None]>=threshold)&(margins[:,None]>=np.array(minimums)[None,:])
        valid=np.flatnonzero((accepted&~correct[:,None]).sum(0)==0)
        for j in valid:
            good=int((accepted[:,j]&correct).sum())
            key=(good,threshold,minimums[j])  # conservative ties; no threshold chosen on real outcomes
            if best is None or key>best[0]:best=(key,threshold,minimums[j])
    policy={'schema_version':1,'score_threshold':best[1],'min_margin':best[2],
        'scope':'synthetic_reference_validation_only','objective':'max correct accepted with zero observed validation wrong accepts',
        'limits':'Correlated augmented views; zero observed validation errors does not guarantee zero real errors.'}
    policy['validation']=counts(apply_policy(rows,policy))
    policy['unknown_identities']=len(unknowns)
    return policy


def calibrate_run(run_dir,base_hash,dataset_hash):
    import json
    from pathlib import Path
    from model import EmbeddingTail
    from dataset import file_hash,write_json
    torch.set_num_threads(2)
    run=Path(run_dir);arrays=dict(np.load(run/'frozen_features.npz',allow_pickle=False))
    config=json.loads((run/'config.json').read_text())
    state=torch.load(run/'best.pt',map_location='cpu',weights_only=True)
    tail=EmbeddingTail.from_onnx(config['base_model']);tail.load_state_dict(state['tail']);tail.eval()
    with torch.no_grad():candidate=tail(torch.from_numpy(arrays['features'])).numpy()
    rows={'baseline':validation_rows(arrays,arrays['anchors']),'candidate':validation_rows(arrays,candidate)}
    policies={k:fit_policy(v) for k,v in rows.items()}
    result={'dataset_manifest_sha256':dataset_hash,'baseline_model_sha256':base_hash,
        'candidate_model_sha256':file_hash(run/'best.onnx'),'policies':policies,
        'selection_data':'validation only; no real development predictions used'}
    write_json(run/'validation_policy.json',result);write_json(run/'validation_predictions.json',rows)
    return result
