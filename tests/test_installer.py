"""Installer regressions: fake Xcode + temporary repositories; never install tools or touch the app."""
import html
import os
from pathlib import Path
import re
import subprocess
import pytest

ROOT=Path(__file__).resolve().parents[1]
BOOTSTRAP=ROOT/'scripts/bootstrap.sh'


def bash(code,tmp_path,**extra):
    env=dict(os.environ,BOOTSTRAP_UNDER_TEST=str(BOOTSTRAP),GOLDFISHBRAIN_BOOTSTRAP_SOURCE_ONLY='1',
             GIT_CONFIG_GLOBAL='/dev/null',GIT_CONFIG_NOSYSTEM='1',**{k:str(v) for k,v in extra.items()})
    return subprocess.run(['/bin/bash','-c','set -euo pipefail; source "$BOOTSTRAP_UNDER_TEST";\n'+code],
                          cwd=tmp_path,env=env,text=True,capture_output=True,timeout=20)


@pytest.fixture
def xcode(tmp_path):
    developer=tmp_path/'Xcode Fixture.app/Contents/Developer'
    binary=developer/'usr/bin/xcodebuild';binary.parent.mkdir(parents=True)
    (developer/'Platforms/MacOSX.platform').mkdir(parents=True)
    binary.write_text('''#!/bin/bash
printf '%s\\n' "$*" >> "$FIXTURE_CALLS"
case "$1" in -version) exit 0;; -checkFirstLaunchStatus) test -f "$FIXTURE_READY";; *) exit 91;; esac
''');binary.chmod(0o755)
    return {'FIXTURE_XCODE':developer,'FIXTURE_READY':tmp_path/'ready','FIXTURE_CALLS':tmp_path/'calls',
            'FIXTURE_INSTALLED':tmp_path/'installed','FIXTURE_OPEN':tmp_path/'open-calls'}


def test_ready_xcode_continues_without_opening_app_store(tmp_path,xcode):
    xcode['FIXTURE_READY'].touch()
    result=bash('''gb_find_xcode(){ printf '%s\\n' "$FIXTURE_XCODE"; }
open(){ echo unexpected >&2; return 92; }
gb_ensure_xcode
printf 'SELECTED=%s\\n' "$DEVELOPER_DIR"
''',tmp_path,**xcode)
    assert result.returncode==0,result.stderr
    assert 'SELECTED='+str(xcode['FIXTURE_XCODE']) in result.stdout
    assert xcode['FIXTURE_CALLS'].read_text().splitlines()==['-version','-checkFirstLaunchStatus']


def test_missing_xcode_opens_store_then_waits_for_user_first_launch(tmp_path,xcode):
    result=bash('''gb_find_xcode(){ test -f "$FIXTURE_INSTALLED" || return 1; printf '%s\\n' "$FIXTURE_XCODE"; }
open(){ printf '%s\\n' "$1" >> "$FIXTURE_OPEN"; case "$1" in macappstore:*) touch "$FIXTURE_INSTALLED";; *) touch "$FIXTURE_READY";; esac; }
sleep(){ :; }
gb_ensure_xcode
''',tmp_path,GOLDFISHBRAIN_XCODE_WAIT_SECONDS=15,**xcode)
    assert result.returncode==0,result.stderr
    opened=xcode['FIXTURE_OPEN'].read_text().splitlines()
    assert opened==['macappstore://apps.apple.com/app/id497799835',str(xcode['FIXTURE_XCODE']).removesuffix('/Contents/Developer')]
    assert 'continues' in result.stdout.lower() or 'continuing' in result.stdout.lower()
    assert '-license' not in xcode['FIXTURE_CALLS'].read_text()


def test_incomplete_first_launch_opens_xcode_and_resumes(tmp_path,xcode):
    result=bash('''gb_find_xcode(){ printf '%s\\n' "$FIXTURE_XCODE"; }
open(){ printf '%s\\n' "$1" > "$FIXTURE_OPEN"; touch "$FIXTURE_READY"; }
sleep(){ :; }
gb_ensure_xcode
''',tmp_path,GOLDFISHBRAIN_XCODE_WAIT_SECONDS=5,**xcode)
    assert result.returncode==0,result.stderr
    assert 'macappstore' not in xcode['FIXTURE_OPEN'].read_text()


def test_wait_timeout_explains_safe_rerun_instead_of_folder_deletion(tmp_path):
    result=bash('gb_find_xcode(){ return 1; }; open(){ :; }; gb_ensure_xcode',tmp_path,
                GOLDFISHBRAIN_XCODE_WAIT_SECONDS=0)
    assert result.returncode!=0
    assert 'same website command' in result.stderr and 'No folder needs deleting' in result.stderr


def test_full_xcode_detection_skips_empty_developer_dir_and_command_line_tools(tmp_path,xcode):
    result=bash('DEVELOPER_DIR=""; gb_find_xcode || true',tmp_path,**xcode)
    assert not result.stdout or result.stdout.strip(), 'An empty DEVELOPER_DIR must not select /usr/bin/xcodebuild'
    assert result.stdout.strip()!='/'
    result=bash('DEVELOPER_DIR="$FIXTURE_XCODE"; gb_find_xcode',tmp_path,**xcode)
    assert result.returncode==0 and result.stdout.strip()==str(xcode['FIXTURE_XCODE'])
    import shutil
    shutil.rmtree(xcode['FIXTURE_XCODE']/'Platforms')
    result=bash('DEVELOPER_DIR="$FIXTURE_XCODE"; gb_find_xcode || true',tmp_path,**xcode)
    assert result.stdout.strip()!=str(xcode['FIXTURE_XCODE'])


def git(*args,cwd):
    return subprocess.check_output(['git','-c','user.name=Installer Fixture','-c','user.email=fixture@example.invalid',
        '-c','core.hooksPath=/dev/null',*map(str,args)],cwd=cwd,text=True,stderr=subprocess.DEVNULL).strip()


@pytest.fixture
def remote(tmp_path):
    seed=tmp_path/'seed';seed.mkdir();git('init','-b','main',cwd=seed)
    (seed/'mac').mkdir();(seed/'mac/project.yml').write_text('fixture')
    (seed/'install.sh').write_text('#!/bin/bash\nprintf "fixture installer ran\\n"\n')
    (seed/'.gitignore').write_text('data/\nvenv/\n')
    git('add','.',cwd=seed);git('commit','-m','Fixture',cwd=seed)
    bare=tmp_path/'remote.git';git('init','--bare',bare,cwd=tmp_path)
    git('remote','add','origin',bare,cwd=seed);git('push','-u','origin','main',cwd=seed)
    git('symbolic-ref','HEAD','refs/heads/main',cwd=bare)
    return seed,bare


def test_first_download_and_repeated_command_reuse_the_same_checkout(tmp_path,remote):
    _,bare=remote;target=tmp_path/'install path/goldfish-brain'
    target.parent.mkdir()
    code='GB_REPO_URL="$FIXTURE_REMOTE"; gb_ensure_checkout "$FIXTURE_TARGET"'
    result=bash(code,tmp_path,FIXTURE_REMOTE=bare,FIXTURE_TARGET=target)
    assert result.returncode==0,result.stderr
    (target/'data').mkdir();(target/'data/config.json').write_text('private fixture settings')
    result=bash(code,tmp_path,FIXTURE_REMOTE=bare,FIXTURE_TARGET=target)
    assert result.returncode==0,result.stderr
    assert 'Reusing' in result.stdout
    assert (target/'data/config.json').read_text()=='private fixture settings'


def test_clean_existing_download_fast_forwards_without_touching_data(tmp_path,remote):
    seed,bare=remote;target=tmp_path/'download';git('clone',bare,target,cwd=tmp_path)
    (target/'data').mkdir();(target/'data/notes.txt').write_text('keep my notes')
    (seed/'new-version.txt').write_text('updated');git('add','.',cwd=seed);git('commit','-m','Update fixture',cwd=seed);git('push',cwd=seed)
    result=bash('GB_REPO_URL="$FIXTURE_REMOTE"; gb_ensure_checkout "$FIXTURE_TARGET"',tmp_path,FIXTURE_REMOTE=bare,FIXTURE_TARGET=target)
    assert result.returncode==0,result.stderr
    assert (target/'new-version.txt').read_text()=='updated'
    assert (target/'data/notes.txt').read_text()=='keep my notes'


def test_local_edits_are_preserved_and_not_reset(tmp_path,remote):
    _,bare=remote;target=tmp_path/'download';git('clone',bare,target,cwd=tmp_path)
    original=(target/'install.sh').read_text()+'# my local edit\n';(target/'install.sh').write_text(original)
    before=git('rev-parse','HEAD',cwd=target)
    result=bash('GB_REPO_URL="$FIXTURE_REMOTE"; gb_ensure_checkout "$FIXTURE_TARGET"',tmp_path,FIXTURE_REMOTE=bare,FIXTURE_TARGET=target)
    assert result.returncode==0,result.stderr
    assert (target/'install.sh').read_text()==original and git('rev-parse','HEAD',cwd=target)==before


def test_unrelated_existing_folder_is_not_overwritten(tmp_path,remote):
    _,bare=remote;target=tmp_path/'download';target.mkdir();(target/'keep.txt').write_text('keep')
    result=bash('GB_REPO_URL="$FIXTURE_REMOTE"; gb_ensure_checkout "$FIXTURE_TARGET"',tmp_path,FIXTURE_REMOTE=bare,FIXTURE_TARGET=target)
    assert result.returncode!=0 and (target/'keep.txt').read_text()=='keep'
    assert not (target/'.git').exists()


def test_running_from_inside_existing_project_finds_root(tmp_path,remote):
    _,bare=remote;target=tmp_path/'download';git('clone',bare,target,cwd=tmp_path)
    result=bash('GB_REPO_URL="$FIXTURE_REMOTE"; gb_select_checkout; printf "%s\\n" "$GB_CHECKOUT_DIR"',target/'mac',FIXTURE_REMOTE=bare)
    assert result.returncode==0 and result.stdout.strip()==str(target)


def test_bootstrap_checks_xcode_before_download_and_executes_installer(tmp_path,remote):
    _,bare=remote;target=tmp_path/'download'
    result=bash('''GB_REPO_URL="$FIXTURE_REMOTE"
gb_require_macos(){ :; }
gb_ensure_xcode(){ printf 'xcode preflight finished\\n'; }
gb_bootstrap_main
''',tmp_path,FIXTURE_REMOTE=bare,GOLDFISHBRAIN_INSTALL_DIR=target)
    assert result.returncode==0,result.stderr
    assert result.stdout.index('xcode preflight finished')<result.stdout.index('Downloading')<result.stdout.index('fixture installer ran')


def test_website_buttons_and_readme_share_the_resumable_command():
    command='/bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Hydrazinev/goldfish-brain/main/scripts/bootstrap.sh)"'
    page=(ROOT/'site/index.html').read_text()
    for element in ('hero-command','install-command'):
        text=re.search(r'<code id="'+element+r'">(.*?)</code>',page).group(1)
        assert html.unescape(text)==command
    assert command in (ROOT/'README.md').read_text()
    assert 'No folder needs deleting' in BOOTSTRAP.read_text()


def test_existing_install_script_waits_for_xcode_then_reaches_engine_setup(tmp_path,xcode):
    import shutil
    checkout=tmp_path/'existing-download';(checkout/'scripts').mkdir(parents=True)
    shutil.copy2(ROOT/'install.sh',checkout/'install.sh')
    shutil.copy2(BOOTSTRAP,checkout/'scripts/bootstrap.sh')
    result=bash('''export DEVELOPER_DIR="$FIXTURE_XCODE"
uname(){ printf 'Darwin\\n'; }; export -f uname
sw_vers(){ printf '14.0\\n'; }; export -f sw_vers
open(){ touch "$FIXTURE_READY"; }; export -f open
sleep(){ :; }; export -f sleep
xcodegen(){ :; }; export -f xcodegen
python3(){ printf 'reached fake engine setup\\n'; return 53; }; export -f python3
exec /bin/bash "$FIXTURE_CHECKOUT/install.sh"
''',tmp_path,FIXTURE_CHECKOUT=checkout,GOLDFISHBRAIN_XCODE_WAIT_SECONDS=5,**xcode)
    assert result.returncode==53,result.stderr
    assert 'Finish Xcode setup' in result.stdout
    assert 'Xcode is ready' in result.stdout
    assert 'reached fake engine setup' in result.stdout
    assert not (checkout/'venv').exists()    # no Python packages, model, app build or actual installation
