"""Pilot logistic match verification from manually labelled, frozen face-match scores.

Never loads pixels, trains an encoder, changes app thresholds, or uploads data.
"""
import math
import random
from collections import Counter

import numpy as np
import eval_metrics
import eval_store

FEATURES = ['top1_similarity', 'top1_minus_runner_up']


def dataset(data_dir):
    rows=[];excluded=Counter();seen={};image_groups={}
    for item in eval_store.list_frames(data_dir):
        frame=eval_store.load_frame(data_dir,item['id'])
        label=eval_store.latest_label(data_dir,item['id'])
        if not label: excluded['unlabelled_frames']+=1;continue
        if label.get('prediction_revealed'):excluded['revealed_frames']+=1;continue
        if eval_store.digest(eval_store.frame_path(data_dir,frame['id'],'.jpg').read_bytes())!=frame['image_sha256']:
            raise ValueError('Captured image bytes changed; resolve this before using their labels')
        truth=[t for t in label['faces'] if t['identity'] not in ('cant_determine','false_detection')]
        predicted=[p for p in frame['faces'] if p.get('bbox') and p.get('candidates')
                   and p.get('detector_confidence',1)>=frame['thresholds']['detector']]
        group=f"{frame['show_id']}:S{frame['season']}E{frame['episode']}"
        for target_i,pred_i in eval_metrics.match_boxes(predicted,truth).items():
            pred=predicted[pred_i];candidates=pred['candidates']
            score=float(candidates[0]['score']);second=float(candidates[1]['score']) if len(candidates)>1 else 0.
            if not all(math.isfinite(x) and -1.001<=x<=1.001 for x in (score,second)):
                excluded['invalid_scores']+=1;continue
            identity=truth[target_i]['identity'];y=int(candidates[0]['character_id']==identity)
            image_hash=frame['image_sha256']
            if image_hash in image_groups and image_groups[image_hash]!=group:
                raise ValueError('An identical image occurs in different episode groups; resolve duplicates before training')
            image_groups[image_hash]=group
            key=(image_hash,tuple(pred['bbox']),candidates[0]['character_id'])
            if key in seen:
                if seen[key]!=y:raise ValueError('Conflicting identity labels for the same captured face')
                excluded['duplicate_faces']+=1;continue
            seen[key]=y
            rows.append({'frame_id':frame['id'],'image_sha256':image_hash,'group':group,
                         'show_id':frame['show_id'],'label_revision':label['revision'],
                         'label_sha256':eval_store.digest(eval_store.json_bytes(label)),
                         'complete_frame':bool(label.get('complete')),
                         'features':[score,score-second],'correct':y,
                         'gallery':frame.get('gallery',{}),'model':frame.get('model',{})})
    return rows,dict(excluded)


def split(rows,seed=41):
    groups=sorted({r['group'] for r in rows})
    if len(groups)<3:raise ValueError('At least three distinct episodes are required for this pilot')
    random.Random(seed).shuffle(groups)
    test=set(groups[:max(1,round(len(groups)/3))])
    train=[r for r in rows if r['group'] not in test];held=[r for r in rows if r['group'] in test]
    if len({r['correct'] for r in train})<2:raise ValueError('Training needs both correct and incorrect matches')
    if len({r['image_sha256'] for r in train}&{r['image_sha256'] for r in held}):raise ValueError('Image leakage across partitions')
    return train,held


def fit(rows,l2=1.,max_iterations=50):
    x=np.asarray([r['features'] for r in rows],dtype=float);y=np.asarray([r['correct'] for r in rows],dtype=float)
    if len(set(y))<2:raise ValueError('Both outcome classes are required')
    mean=x.mean(0);scale=x.std(0)+1e-9
    z=np.c_[(x-mean)/scale,np.ones(len(x))];beta=np.zeros(z.shape[1]);reg=np.diag([l2,l2,0.])
    converged=False
    for iteration in range(1,max_iterations+1):
        p=1/(1+np.exp(-np.clip(z@beta,-40,40)))
        gradient=z.T@(p-y)+reg@beta
        hessian=(z*(p*(1-p))[:,None]).T@z+reg+np.eye(z.shape[1])*1e-9
        step=np.linalg.solve(hessian,gradient);beta-=step
        if np.max(np.abs(step))<1e-8:converged=True;break
    return {'schema_version':1,'type':'logistic_match_verifier','features':FEATURES,
            'mean':mean.tolist(),'scale':scale.tolist(),'coefficients':beta[:-1].tolist(),'intercept':float(beta[-1]),
            'objective':'sum binary cross-entropy + 0.5 * L2 * squared non-intercept coefficients',
            'l2':l2,'optimizer':'Newton/IRLS, full batch','max_iterations':max_iterations,
            'iterations':iteration,'converged':converged,'threshold':.5}


def predict(model,rows):
    x=np.asarray([r['features'] for r in rows],dtype=float)
    z=((x-np.array(model['mean']))/np.array(model['scale']))@np.array(model['coefficients'])+model['intercept']
    return 1/(1+np.exp(-np.clip(z,-40,40)))


def metrics(rows,accepted,probabilities=None):
    y=np.array([r['correct'] for r in rows],dtype=bool);a=np.asarray(accepted,dtype=bool)
    tp=int((a&y).sum());fp=int((a&~y).sum());tn=int((~a&~y).sum());fn=int((~a&y).sum())
    result={'n':len(rows),'correct_accepted':tp,'wrong_accepted':fp,'incorrect_rejected':tn,'correct_rejected':fn,
            'accepted_name_precision':tp/(tp+fp) if tp+fp else None,
            'acceptance_rate':float(a.mean()),'correct_proposal_acceptance':tp/(tp+fn) if tp+fn else None}
    if probabilities is not None:
        p=np.clip(probabilities,1e-9,1-1e-9)
        result['log_loss']=float(-(y*np.log(p)+(~y)*np.log(1-p)).mean())
        result['brier']=float(((p-y)**2).mean())
    return result


def run(rows,seed=41):
    train,test=split(rows,seed)
    model=fit(train)
    p=predict(model,test)
    train_p=predict(model,train)
    report={'scope':'pilot, episode-held-out labelled identity proposals only',
            'dataset_faces':len(rows),'independent_frames':len({r['image_sha256'] for r in rows}),
            'shows':len({r['show_id'] for r in rows}),'episodes':len({r['group'] for r in rows}),
            'train_faces':len(train),'test_faces':len(test),'seed':seed,
            'train_groups':sorted({r['group'] for r in train}),'test_groups':sorted({r['group'] for r in test}),
            'training':metrics(train,train_p>=.5,train_p),
            'test_verifier':metrics(test,p>=.5,p),
            'test_existing_cutoff':metrics(test,[r['features'][0]>=.5 for r in test]),
            'deployment_recommended':False,
            'limits':['Small manually selected sample; not a real-world benchmark.',
                      'Split by episode, not unseen identities; same-show characters can occur in both partitions.',
                      'Only explicitly labelled detected faces are used, including labels on incomplete frames. This does not measure detection/identification recall.',
                      'Revealed-before-labelling items are excluded. Near-duplicate scenes can still exist.',
                      'L2=1, decision threshold=0.5 and max_iterations=50 were fixed before this run; test data is not used for model selection.',
                      'No encoder weights, active calibration or app thresholds were changed.']}
    candidate=report['test_verifier'];baseline=report['test_existing_cutoff']
    report['more_correct_without_more_wrong']=candidate['correct_accepted']>baseline['correct_accepted'] and candidate['wrong_accepted']<=baseline['wrong_accepted']
    return model,report
