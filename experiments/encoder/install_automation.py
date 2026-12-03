#!/usr/bin/env python3
"""Install/remove one per-user launchd research job. Never installs a system daemon."""
import argparse
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys

from dataset import write_json

ROOT=Path(__file__).resolve().parents[2]
LABEL='com.goldfishbrain.encoder-research'


def install(uninstall=False):
    work=ROOT/'data/training/automation';work.mkdir(parents=True,exist_ok=True,mode=0o700)
    target=Path.home()/'Library/LaunchAgents'/(LABEL+'.plist')
    domain='gui/'+str(os.getuid())
    subprocess.run(['launchctl','bootout',domain+'/'+LABEL],capture_output=True)
    settings_path=work/'settings.json'
    if uninstall:
        if settings_path.exists():
            settings=json.loads(settings_path.read_text());settings['enabled']=False;write_json(settings_path,settings)
        target.unlink(missing_ok=True)
        print('Research job removed; private datasets and reports were kept.');return
    python=ROOT/'data/training/env/bin/python'
    if not python.is_file():raise RuntimeError('Create the isolated training environment first.')
    if settings_path.exists():
        settings=json.loads(settings_path.read_text());settings['enabled']=True;write_json(settings_path,settings)
    payload={'Label':LABEL,'ProgramArguments':[str(python),str(Path(__file__).resolve().with_name('automate.py')),'--require-app'],
        'WorkingDirectory':str(ROOT),'RunAtLoad':True,'StartInterval':900,'Nice':10,
        'ProcessType':'Background','LowPriorityIO':True,'LimitLoadToSessionType':'Aqua',
        'StandardOutPath':str(work/'scheduled.log'),'StandardErrorPath':str(work/'scheduled-errors.log')}
    raw=plistlib.dumps(payload)
    (work/'launchagent.plist').write_bytes(raw)
    target.parent.mkdir(parents=True,exist_ok=True)
    temp=target.with_suffix('.tmp');temp.write_bytes(raw);temp.chmod(0o600);temp.replace(target)
    subprocess.run(['launchctl','bootstrap',domain,str(target)],check=True)
    print('Installed '+LABEL+' (checks every 15 minutes while the app is running).')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--uninstall',action='store_true')
    install(p.parse_args().uninstall)
