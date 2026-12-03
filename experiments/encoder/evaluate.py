#!/usr/bin/env python3
"""Compare frozen and fine-tuned encoders once on the existing development corpus.

This is actor identification on already-detected, explicitly labelled face crops,
not complete-frame recall or an untouched final benchmark. No threshold/test tuning.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import time
import math

import cv2
import numpy as np
import onnxruntime as ort
import onnx

from dataset import crop_path,file_hash,load_manifest,write_json
from model import input_blob
from policy import apply_policy


def normalized(x):
    norms=np.linalg.norm(x,axis=-1,keepdims=True)
    if not np.isfinite(x).all() or np.any(norms<1e-10):raise ValueError('Invalid face embeddings.')
    return x/norms


def embeddings(path,root,rows,batch_size=8):
    opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
    graph=onnx.load(str(path))
    for output in graph.graph.output:
        output.type.tensor_type.shape.dim[0].ClearField('dim_value')
        output.type.tensor_type.shape.dim[0].dim_param='batch'
    session=ort.InferenceSession(graph.SerializeToString(),sess_options=opts,providers=['CPUExecutionProvider'])
    vectors=[];elapsed=0.
    for start in range(0,len(rows),batch_size):
        images=[cv2.imread(str(crop_path(root,r))) for r in rows[start:start+batch_size]]
        if any(i is None or i.shape!=(112,112,3) for i in images):raise ValueError('Expected aligned 112px crops.')
        blob=input_blob(images);t=time.perf_counter()
        output=session.run([session.get_outputs()[0].name],{session.get_inputs()[0].name:blob})[0]
        elapsed+=time.perf_counter()-t;vectors.extend(output)
    return normalized(np.array(vectors)),1000*elapsed/max(1,len(rows))


def predictions(refs,queries,ref_vectors,query_vectors,threshold=.5):
    grouped=defaultdict(list)
    for r,v in zip(refs,ref_vectors):grouped[r['actor_id']].append(v)
    gallery={a:normalized(np.mean(v,axis=0)) for a,v in grouped.items()}
    result=[]
    for q,v in zip(queries,query_vectors):
        identities=q['gallery_actors']
        if not set(identities)<=set(gallery):raise ValueError('Incomplete frozen enrollment gallery.')
        scores=np.array([float(gallery[a]@v) for a in identities]);best=int(scores.argmax())
        predicted=identities[best];unknown=q['actor_id'] is None
        ordered=np.sort(scores)
        margin=float(ordered[-1]-ordered[-2]) if len(ordered)>1 else float(ordered[-1]+1)
        result.append({'frame_id':q['frame_id'],'group':q['group'],'unknown':unknown,
            'correct_top1':not unknown and predicted==q['actor_id'],
            'accepted':bool(scores[best]>=threshold),'score':float(scores[best]),'margin':margin,
            'target_actor':q['actor_id'],'predicted_actor':predicted})
    return result


def metrics(rows):
    n=len(rows);known=[r for r in rows if not r['unknown']];unknown=[r for r in rows if r['unknown']]
    accepted=sum(r['accepted'] for r in rows)
    correct=sum(r['accepted'] and r['correct_top1'] for r in rows)
    wrong=accepted-correct
    unknown_accepts=sum(r['accepted'] for r in unknown)
    return {'faces':n,'known_faces':len(known),'unknown_faces':len(unknown),
        'correct_names_accepted':correct,'wrong_names_accepted':wrong,
        'unknown_false_accepts':unknown_accepts,'rejected':n-accepted,
        'known_top1_accuracy':sum(r['correct_top1'] for r in known)/len(known) if known else None,
        'known_correct_acceptance':correct/len(known) if known else None,
        'accepted_name_precision':correct/accepted if accepted else None,
        'unknown_false_accept_rate':unknown_accepts/len(unknown) if unknown else None,
        'unknown_false_accept_wilson95':wilson(unknown_accepts,len(unknown)),
        'wrong_name_rate':wrong/n if n else None}


def wilson(successes,total,z=1.95996398454):
    if total==0:return None
    p=successes/total;den=1+z*z/total
    centre=(p+z*z/(2*total))/den
    half=z*math.sqrt(p*(1-p)/total+z*z/(4*total*total))/den
    return [max(0.,centre-half),min(1.,centre+half)]


def paired_bootstrap(baseline,candidate,seed=41,repetitions=1000):
    groups=sorted({r['group'] for r in baseline});rng=np.random.default_rng(seed)
    a={g:[r for r in baseline if r['group']==g] for g in groups}
    b={g:[r for r in candidate if r['group']==g] for g in groups}
    values=defaultdict(list)
    for _ in range(repetitions):
        selected=rng.choice(groups,len(groups),replace=True)
        ma=metrics([r for g in selected for r in a[g]]);mb=metrics([r for g in selected for r in b[g]])
        for key in ('known_top1_accuracy','known_correct_acceptance','unknown_false_accept_rate','wrong_name_rate'):
            if ma[key] is not None and mb[key] is not None:values[key].append(mb[key]-ma[key])
    return {'unit':'episode','clusters':len(groups),'repetitions':repetitions,
        'candidate_minus_baseline_95_percentile_intervals':{k:[float(v) for v in np.percentile(x,[2.5,97.5])] for k,x in values.items()},
        'limitation':'Very few episode clusters; intervals are unstable and not broad population guarantees.'}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',type=Path,required=True);p.add_argument('--run-dir',type=Path,required=True)
    p.add_argument('--out-dir',type=Path,required=True);p.add_argument('--final',action='store_true')
    p.add_argument('--policy-path',type=Path)
    a=p.parse_args();m=load_manifest(a.dataset)
    if a.final:p.error('This corpus was previously examined. Collect new groups after holdout_reservation.json for a separate final protocol.')
    if a.out_dir.exists():p.error('Use a fresh evaluation output directory.')
    config=json.loads((a.run_dir/'config.json').read_text())
    summary=json.loads((a.run_dir/'training_summary.json').read_text())
    if config['dataset_manifest_sha256']!=m['_sha256']:p.error('Run and dataset manifests differ.')
    base=Path(config['base_model']);candidate=a.run_dir/'best.onnx'
    if file_hash(base)!=config['base_model_sha256'] or file_hash(candidate)!=summary['best_model_sha256']:
        p.error('A frozen model file changed.')
    enrollment=[r for r in m['references'] if r.get('enrollment',True)]
    enrollment_hashes={r['crop_sha256'] for r in enrollment}
    queries=[q for q in m['development_faces'] if q['crop_sha256'] not in enrollment_hashes]
    if not queries:p.error('No non-duplicate real development crops are available.')
    if any(q['actor_id'] in {r['actor_id'] for r in m['references'] if r['split']=='train'} for q in queries if q['actor_id']):
        p.error('Development identity leaked into training.')
    a.out_dir.mkdir(parents=True,mode=0o700)
    write_json(a.out_dir/'evaluation_protocol.json',{'dataset_manifest_sha256':m['_sha256'],
        'base_model_sha256':file_hash(base),'candidate_model_sha256':file_hash(candidate),
        'threshold':.5,'scope':'previously_examined_development_only','best_epoch':summary['best_epoch'],
        'gallery_policy':m['gallery_policy'],'test_used_for_epoch_or_threshold_selection':False})
    rows={};latency={}
    for name,path in [('baseline',base),('candidate',candidate)]:
        refs,_=embeddings(path,a.dataset,enrollment)
        vectors,ms=embeddings(path,a.dataset,queries)
        rows[name]=predictions(enrollment,queries,refs,vectors);latency[name]=ms
    report={'scope':'pilot, actor identification on explicitly labelled detected crops; not complete-frame recall',
        'baseline':metrics(rows['baseline']),'candidate':metrics(rows['candidate']),
        'threshold':.5,'cpu_encoder_ms_per_face_batch8_threads2':latency,
        'paired_episode_bootstrap':paired_bootstrap(rows['baseline'],rows['candidate'],config['seed']),
        'excluded_identical_enrollment_crops':len(m['development_faces'])-len(queries),
        'exclusions_before_crop_evaluation':m['excluded'],'limits':m['limits'],
        'deployed':False,'deployment_recommended':False}
    report['more_correct_without_more_wrong']=(report['candidate']['correct_names_accepted']>report['baseline']['correct_names_accepted']
        and report['candidate']['wrong_names_accepted']<=report['baseline']['wrong_names_accepted'])
    if a.policy_path:
        policy=json.loads(a.policy_path.read_text())
        if (policy['dataset_manifest_sha256']!=m['_sha256'] or policy['baseline_model_sha256']!=file_hash(base)
                or policy['candidate_model_sha256']!=file_hash(candidate)):
            raise ValueError('Validation policy is bound to different frozen data/models.')
        report['validation_selected_acceptance']={name:metrics(apply_policy(items,policy['policies'][name])) for name,items in rows.items()}
        report['validation_policy_sha256']=file_hash(a.policy_path)
    write_json(a.out_dir/'report.json',report);write_json(a.out_dir/'predictions.json',rows)
    print(json.dumps(report,indent=2))


if __name__=='__main__':main()
