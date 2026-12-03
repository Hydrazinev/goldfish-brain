#!/usr/bin/env python3
"""Bounded local research automation. No screenshots, identity labels or production-model writes."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime,timezone
import fcntl
import json
import os
from pathlib import Path
import signal
import subprocess
import shutil
import sys
import time
import urllib.request

from dataset import digest,file_hash,load_manifest,write_json
from intake import now,refresh_queue

ROOT=Path(__file__).resolve().parents[2]


def app_ready():
    try:
        with urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=2) as response:
            return json.load(response).get('status')=='ok'
    except Exception:return False


def stop_process(process):
    if process.poll() is not None:return
    os.killpg(process.pid,signal.SIGTERM)
    try:process.wait(timeout=5)
    except subprocess.TimeoutExpired:os.killpg(process.pid,signal.SIGKILL);process.wait()


def child(command,log,require_app=False,timeout=1800):
    environment=dict(os.environ,NO_ALBUMENTATIONS_UPDATE='1',MPLCONFIGDIR='/private/tmp/goldfish-training-mpl',
                     OMP_NUM_THREADS='2',OPENBLAS_NUM_THREADS='2')
    started=checked=time.monotonic()
    with Path(log).open('w') as stream:
        process=subprocess.Popen([str(x) for x in command],stdout=stream,stderr=subprocess.STDOUT,
            env=environment,cwd=ROOT,start_new_session=True)
        try:
            while process.poll() is None:
                time.sleep(.5)
                if time.monotonic()-started>timeout:raise RuntimeError('Research stage exceeded its time limit.')
                if require_app and time.monotonic()-checked>=5:
                    checked=time.monotonic()
                    if not app_ready():raise RuntimeError('App closed; research stage stopped.')
            if process.returncode:raise RuntimeError(f'Research stage failed; inspect {Path(log).name}.')
        except BaseException:
            stop_process(process);raise


def new_labels(queue,consumed):
    entries=[e for fid,e in queue['frames'].items() if e['role'] in ('train','validation')
        and e['status']=='labelled' and e['label_sha256']!=consumed.get(fid)]
    return {'train_faces':sum(e['eligible_faces'] for e in entries if e['role']=='train'),
        'validation_faces':sum(e['eligible_faces'] for e in entries if e['role']=='validation'),
        'train_episodes':len({e['group'] for e in entries if e['role']=='train' and e['eligible_faces']}),
        'validation_episodes':len({e['group'] for e in entries if e['role']=='validation' and e['eligible_faces']})}


def select_validation(results):
    """No development reports are accepted by this selection function."""
    candidates=[]
    for name,result in results.items():
        for kind,policy in result['policies'].items():
            c=policy['validation']
            if c['wrong_accepted']:raise ValueError('Validation policy violated its stated wrong-name constraint.')
            # Prefer the existing encoder on a tie; more experiments cannot silently force a replacement.
            candidates.append(((c['correct_accepted'],kind=='baseline',name=='control'),name,kind))
    _,name,kind=max(candidates)
    return {'run':name,'encoder':kind,'basis':'validation correct acceptance with zero observed validation wrong names',
            'production_switch':False,'final_test_used':False}


def check_sources(plan):
    if {p.name for p in Path(__file__).parent.glob('*.py')}!=set(plan['source_hashes']):
        raise RuntimeError('Research source changed during this cycle; stopped before publishing a result.')
    for name,expected in plan['source_hashes'].items():
        if file_hash(Path(__file__).parent/name)!=expected:
            raise RuntimeError('Research source changed during this cycle; stopped before publishing a result.')


def cycle(base_dataset,work_dir,data_dir,check_only=False,require_app=False):
    work=Path(work_dir).resolve();work.mkdir(parents=True,exist_ok=True,mode=0o700)
    lock=(work/'automation.lock').open('a')
    try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:lock.close();return {'state':'busy'}
    try:
        settings_path=work/'settings.json'
        settings=json.loads(settings_path.read_text()) if settings_path.exists() else {
            'schema_version':1,'enabled':True,'minimum_new_train_faces':20,'minimum_new_validation_faces':10,
            'minimum_train_episodes':2,'minimum_validation_episodes':1,'minimum_cycle_hours':24,
            'max_disk_gb':5,'max_epochs':20,'max_variants':2}
        if not settings_path.exists():write_json(settings_path,settings)
        if not settings['enabled']:return {'state':'disabled'}
        if require_app and not app_ready():return {'state':'waiting_for_app'}
        manifest=load_manifest(base_dataset)
        queue=refresh_queue(data_dir,manifest,work/'queue.json')
        state_path=work/'state.json';state=json.loads(state_path.read_text()) if state_path.exists() else {'completed_cycles':[],'consumed_labels':{}}
        ready=new_labels(queue,state['consumed_labels'])
        def status(name,**extra):
            value={'state':name,'updated_at':now(),'new_labels':ready,'queue':queue['summary'],
                'labelling_url':queue['labelling_url'],**extra}
            write_json(work/'status.json',value);return value
        if check_only:return status('queue_updated')
        initial=not state['completed_cycles']
        if not initial and (ready['train_faces']<settings['minimum_new_train_faces']
                or ready['validation_faces']<settings['minimum_new_validation_faces']
                or ready['train_episodes']<settings['minimum_train_episodes']
                or ready['validation_episodes']<settings['minimum_validation_episodes']):
            return status('waiting_for_human_labels')
        if not initial:
            last=datetime.fromisoformat(state['completed_cycles'][-1]['completed_at'])
            if (datetime.now(timezone.utc)-last).total_seconds()<settings['minimum_cycle_hours']*3600:
                return status('daily_training_budget_wait')
        if state.get('last_attempt_at'):
            attempt=datetime.fromisoformat(state['last_attempt_at'])
            if (datetime.now(timezone.utc)-attempt).total_seconds()<settings['minimum_cycle_hours']*3600:
                return status('attempt_budget_wait')
        usage=sum(p.stat().st_size for p in work.rglob('*') if p.is_file() and not p.is_symlink())
        if usage>(settings['max_disk_gb']-1.5)*1024**3:return status('disk_budget_reached')
        state['last_attempt_at']=now();write_json(state_path,state)
        cycle_dir=work/'cycles'/datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        cycle_dir.mkdir(parents=True,mode=0o700)
        dataset=Path(base_dataset).resolve()
        if not initial:
            dataset=cycle_dir/'dataset';status('preparing_human_labelled_data')
            child([ROOT/'venv/bin/python',Path(__file__).with_name('extend_dataset.py'),
                '--base-dataset',base_dataset,'--data-dir',data_dir,'--queue',work/'queue.json','--out-dir',dataset],
                cycle_dir/'prepare.log',require_app)
        frozen=load_manifest(dataset)
        if not initial:
            usable=frozen['automated_scene_intake']['counts']
            if usable['train']<settings['minimum_new_train_faces'] or usable['validation']<settings['minimum_new_validation_faces']:
                return status('waiting_for_usable_labelled_faces',usable=usable)
        plan={'created_at':now(),'dataset':str(dataset),'dataset_manifest_sha256':frozen['_sha256'],
            'base_model_sha256':frozen['base_model_sha256'],'variants':['control','tv'],
            'max_epochs':max(1,min(20,settings['max_epochs'])),'selection_data':'synthetic/scene validation only',
            'development_data_role':'historical monitoring after winner is frozen; never selection',
            'reserved_final_used':False,'source_hashes':{p.name:file_hash(p) for p in Path(__file__).parent.glob('*.py')}}
        write_json(cycle_dir/'plan.json',plan)
        snapshot=cycle_dir/'source';snapshot.mkdir(mode=0o700)
        for source in Path(__file__).parent.glob('*.py'):shutil.copy2(source,snapshot/source.name)
        from policy import calibrate_run
        results={}
        for name,profile in [('control','mild'),('tv','tv')]:
            check_sources(plan)
            run=cycle_dir/name;status('training',variant=name,cycle=str(cycle_dir))
            child([sys.executable,Path(__file__).with_name('train.py'),'--dataset',dataset,'--out-dir',run,
                '--epochs',str(plan['max_epochs']),'--profile',profile,'--stress-validation','--device','auto'],
                cycle_dir/(name+'.log'),require_app)
            check_sources(plan)
            results[name]=calibrate_run(run,frozen['base_model_sha256'],frozen['_sha256'])
        check_sources(plan)
        winner=select_validation(results);write_json(cycle_dir/'selection.json',winner)
        # Only after selection is frozen, report existing development results for the selected run.
        selected_run=cycle_dir/winner['run'];status('development_monitoring',cycle=str(cycle_dir))
        child([sys.executable,Path(__file__).with_name('evaluate.py'),'--dataset',dataset,
            '--run-dir',selected_run,'--out-dir',cycle_dir/'development',
            '--policy-path',selected_run/'validation_policy.json'],cycle_dir/'development.log',require_app)
        report=json.loads((cycle_dir/'development/report.json').read_text())
        check_sources(plan)
        summary={'completed_at':now(),'cycle':str(cycle_dir),'winner':winner,
            'fixed_cutoff':{k:report[k] for k in ('baseline','candidate')},
            'validation_selected_acceptance':report.get('validation_selected_acceptance'),
            'production_changed':False,'fresh_final_test_run':False}
        write_json(cycle_dir/'summary.json',summary)
        state['completed_cycles'].append({'completed_at':summary['completed_at'],'cycle':str(cycle_dir)})
        state['consumed_labels'].update({fid:e['label_sha256'] for fid,e in queue['frames'].items()
            if e['role'] in ('train','validation') and e['status']=='labelled'})
        write_json(state_path,state)
        return status('complete',latest_summary=str(cycle_dir/'summary.json'))
    except Exception as exc:
        write_json(work/'status.json',{'state':'failed','updated_at':now(),'error':str(exc)})
        raise
    finally:fcntl.flock(lock,fcntl.LOCK_UN);lock.close()


if __name__=='__main__':
    def interrupted(signum,frame):raise KeyboardInterrupt()
    signal.signal(signal.SIGTERM,interrupted)
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',type=Path,default=ROOT/'data/training/encoder-pilot-v1')
    p.add_argument('--work-dir',type=Path,default=ROOT/'data/training/automation')
    p.add_argument('--data-dir',type=Path,default=ROOT/'data')
    p.add_argument('--check-only',action='store_true');p.add_argument('--require-app',action='store_true')
    a=p.parse_args();print(json.dumps(cycle(a.dataset,a.work_dir,a.data_dir,a.check_only,a.require_app),indent=2))
