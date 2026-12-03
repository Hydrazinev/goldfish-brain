#!/usr/bin/env python3
"""Add newly human-labelled training/validation faces; reserved-final pixels are never read."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil

import cv2

from dataset import crop_path,digest,file_hash,load_manifest,write_json
from intake import cast_actors,read_label


def extend(base_dir,data_dir,queue_path,out_dir,detector_factory=None,align=None,match_boxes=None):
    base_dir=Path(base_dir);data_dir=Path(data_dir);out_dir=Path(out_dir)
    if out_dir.exists():raise ValueError('Use a new dataset directory.')
    base=load_manifest(base_dir);queue=json.loads(Path(queue_path).read_text())
    if queue['base_dataset_sha256']!=base['_sha256']:raise ValueError('Queue and frozen dataset differ.')
    # Copy only the frozen baseline dataset; model/test outcomes never select new examples.
    shutil.copytree(base_dir,out_dir)
    actor_for,_=cast_actors(data_dir);train=set(queue['training_actors'])
    detector=Path(base['base_model_path']).parent/'det_10g.onnx'
    if file_hash(detector)!=base['detector_sha256']:raise ValueError('Detector changed since the base dataset.')
    if detector_factory is None:
        import onnxruntime as ort
        from insightface.model_zoo.scrfd import SCRFD
        from insightface.utils.face_align import norm_crop
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'src'))
        import eval_metrics
        opts=ort.SessionOptions();opts.intra_op_num_threads=2;opts.inter_op_num_threads=1
        detection=SCRFD(model_file=str(detector),session=ort.InferenceSession(str(detector),sess_options=opts,providers=['CPUExecutionProvider']))
        detection.prepare(ctx_id=-1,input_size=(640,640),det_thresh=.5)
        align=norm_crop;match_boxes=eval_metrics.match_boxes
    else:
        if align is None or match_boxes is None:raise ValueError('Custom detector requires alignment and overlap matching.')
        detection=detector_factory(detector)
    additions=[];versions={};seen=set();counts={'train':0,'validation':0,'calibration_unknown':0,'unmatched_faces':0}
    for fid,entry in sorted(queue['frames'].items()):
        if entry['role'] not in ('train','validation') or entry['status']!='labelled':continue
        label,label_hash=read_label(data_dir,fid)
        if label_hash!=entry['label_sha256'] or not label or label.get('prediction_revealed'):
            raise ValueError('Labels changed after intake; retry on the next automation cycle.')
        source=data_dir/'eval/frames'/(fid+'.jpg')
        if source.is_symlink() or file_hash(source)!=entry['image_sha256']:raise ValueError('Captured frame changed.')
        image=cv2.imread(str(source))
        if image is None:raise ValueError('Unreadable labelled frame.')
        truth=[f for f in label['faces'] if (actor_for.get(f['identity']) in train
            or (entry['role']=='validation' and f['identity'] in ('extra','not_in_gallery')))]
        boxes,kps=detection.detect(image)
        matched=match_boxes([{'bbox':b[:4].tolist()} for b in boxes],truth)
        counts['unmatched_faces']+=len(truth)-len(matched)
        versions[fid]=label_hash
        for ti,di in matched.items():
            face=truth[ti];key=(entry['image_sha256'],tuple(face['bbox']))
            if key in seen:continue
            seen.add(key);unknown=face['identity'] in ('extra','not_in_gallery')
            actor='unknown-face:'+fid+':'+str(ti) if unknown else actor_for[face['identity']]
            if actor in base['held_out_actors']:raise ValueError('Held-out actor reached the training intake.')
            crop=align(image,kps[di],image_size=112)
            name='crops/scene-'+digest((fid+repr(face['bbox'])).encode())+'.png'
            if not cv2.imwrite(str(out_dir/name),crop):raise OSError('Could not write aligned scene crop.')
            (out_dir/name).chmod(0o600)
            split='calibration_unknown' if unknown else entry['role'];counts[split]+=1
            additions.append({'actor_id':actor,'show_id':entry['show_id'],'character_id':face['identity'],
                'source_sha256':entry['image_sha256'],'crop':name,'crop_sha256':file_hash(out_dir/name),
                'split':split,'enrollment':False,'label_source':'human_labelled_scene',
                'frame_id':fid,'group':entry['group'],'label_sha256':label_hash})
    base.pop('_sha256',None);base['references']+=additions
    base['automated_scene_intake']={'queue_sha256':file_hash(queue_path),'label_versions':versions,'counts':counts,
        'reserved_final_used':False}
    write_json(out_dir/'manifest.json',base);load_manifest(out_dir)
    print(json.dumps(counts,indent=2));return counts


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('base-dataset','data-dir','queue','out-dir'):p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args();extend(a.base_dataset,a.data_dir,a.queue,a.out_dir)
