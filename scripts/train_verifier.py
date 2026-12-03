#!/usr/bin/env python3
"""Train a local verifier pilot on real labelled match scores, never the face encoder."""
import argparse
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
import eval_store
import verifier_training as training


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--data-dir',type=Path,default=ROOT/'data')
    p.add_argument('--out-dir',type=Path,required=True)
    p.add_argument('--seed',type=int,default=41)
    args=p.parse_args()
    rows,excluded=training.dataset(args.data_dir)
    train,test=training.split(rows,args.seed)
    manifest={'schema_version':1,'seed':args.seed,'matching_policy':'eval_metrics.overlap >= 0.5',
              'dataset_sha256':eval_store.digest(eval_store.json_bytes(rows)),
              'excluded':excluded,'rows':rows,'train_groups':sorted({r['group'] for r in train}),
              'test_groups':sorted({r['group'] for r in test})}
    args.out_dir.mkdir(parents=True,exist_ok=False,mode=0o700)
    # Freeze membership and labels before fitting or examining predictions.
    eval_store.atomic_write(args.out_dir/'manifest.json',eval_store.json_bytes(manifest))
    model,report=training.run(rows,args.seed)
    model['dataset_sha256']=manifest['dataset_sha256']
    report['excluded']=excluded
    eval_store.atomic_write(args.out_dir/'model.json',eval_store.json_bytes(model))
    eval_store.atomic_write(args.out_dir/'report.json',eval_store.json_bytes(report))
    print(json.dumps({'trained_model':model['type'],'faces':len(rows),'train_faces':report['train_faces'],
        'test_faces':report['test_faces'],'optimizer':model['optimizer'],'iterations':model['iterations'],
        'converged':model['converged'],'test_verifier':report['test_verifier'],
        'test_existing_cutoff':report['test_existing_cutoff'],'deployed':False},indent=2))


if __name__=='__main__':main()
