"""Privacy boundaries: fake credentials, temporary images, no capture or network."""
import importlib.util
import io
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api_routes
import buddy
import config_store
import keystore
from show_jobs import ShowSetupRunner


@pytest.fixture
def private_api(tmp_path):
    cfg = tmp_path / 'config.json'
    db = SimpleNamespace(get_ready_shows=lambda: [])
    keys = SimpleNamespace(KEYS=keystore.KEYS, get_key=lambda *a: 'dummy-key', delete_key=lambda *a: None)
    deps = api_routes.ApiDeps(config_path=cfg, env_path=tmp_path/'.env', get_db=lambda: db,
        keystore=keys, key_check=None, runner=SimpleNamespace(status=lambda: None, cancel=lambda: None),
        tmdb_get=lambda *a: {}, permissions=lambda: {}, data_dir=tmp_path,
        capture_log_dir=tmp_path/'logs')
    app = FastAPI()
    api_routes.install(app, deps)
    with TestClient(app, base_url='http://127.0.0.1:8000') as client:
        yield client, tmp_path, cfg


@pytest.mark.parametrize('headers', [
    {'Origin': 'https://untrusted.example'}, {'Host': 'untrusted.example:8000'},
    {'Origin': 'chrome-extension://arbitrary'}, {'Origin': 'null'},
    {'Sec-Fetch-Site': 'cross-site'}, {'Origin': 'http://localhost:3000'},
])
def test_untrusted_requests_cannot_change_privacy(private_api, headers):
    client, root, cfg = private_api
    response = client.post('/api/buddy', json={'share_only_window': False, 'disclosure_ack': True}, headers=headers)
    assert response.status_code == 403
    assert not cfg.exists()


def test_same_origin_and_native_requests_work(private_api):
    client, _, _ = private_api
    assert client.get('/api/state').status_code == 200
    response = client.get('/api/state', headers={'Origin': 'http://127.0.0.1:8000'})
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-store'


def test_debug_retention_is_off_and_delete_is_scoped(private_api):
    client, root, cfg = private_api
    assert client.get('/api/privacy').json()['save_debug_captures'] is False
    for path in [root/'last_capture.jpg', root/'logs/last_capture.jpg', root/'feedback/old.jpg',
                 root/'eval/frames/keep.jpg', root/'shows/reference.jpg']:
        path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'private test image')
    (root/'feedback/feedback.jsonl').write_text('keep report')
    assert client.post('/api/privacy/delete-screenshots', json={'confirmation': 'no'}).status_code == 400
    assert client.post('/api/privacy/delete-screenshots', json={'confirmation': 'DELETE'}).status_code == 200
    assert not (root/'last_capture.jpg').exists()
    assert not (root/'logs/last_capture.jpg').exists()
    assert not (root/'feedback/old.jpg').exists()
    assert (root/'eval/frames/keep.jpg').exists() and (root/'shows/reference.jpg').exists()
    assert (root/'feedback/feedback.jsonl').read_text() == 'keep report'


def test_identify_retains_nothing_until_opted_in(tmp_path, monkeypatch):
    import base64
    import server
    cfg = tmp_path/'config.json'
    monkeypatch.setattr(server, '_CONFIG_PATH', cfg)
    raw = b'\xff\xd8test-only-jpeg'
    encoded = base64.b64encode(raw).decode()
    server._save_last_capture(encoded, None, tmp_path)
    assert not (tmp_path/'last_capture.jpg').exists()
    config_store.update_config(cfg, {'save_debug_captures': True})
    server._save_last_capture(encoded, None, tmp_path)
    assert (tmp_path/'last_capture.jpg').read_bytes() == raw
    assert (tmp_path/'last_capture.jpg').stat().st_mode & 0o777 == 0o600


def test_feedback_does_not_copy_old_capture_when_retention_off(private_api):
    client, root, _ = private_api
    (root/'last_capture.jpg').write_bytes(b'old screenshot')
    response = client.post('/api/feedback', json={'show_id':'s','kind':'wrong'})
    assert response.status_code == 200
    assert not list((root/'feedback').glob('*.jpg'))


def test_deleted_key_blocks_environment_and_file_fallback(private_api, monkeypatch):
    client, root, cfg = private_api
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'dummy-old-key')
    (root/'.env').write_text('ANTHROPIC_API_KEY=dummy-file-key\n')
    assert client.delete('/api/keys/ANTHROPIC_API_KEY').status_code == 200
    assert client.get('/api/state').json()['setup']['anthropic_key'] is False
    fake = lambda *a, **kw: SimpleNamespace(returncode=44, stdout='')
    assert keystore.get_key('ANTHROPIC_API_KEY', root/'.env', runner=fake, config_path=cfg) == ''


def test_deleted_key_is_not_exported_on_restart(tmp_path, monkeypatch):
    cfg=tmp_path/'data/config.json'
    config_store.update_config(cfg, {'disabled_keys':['ANTHROPIC_API_KEY']})
    monkeypatch.setenv('ANTHROPIC_API_KEY','dummy-inherited-value')
    keystore.export_to_environ(tmp_path/'.env',runner=lambda *a,**k: SimpleNamespace(returncode=44,stdout=''))
    assert 'ANTHROPIC_API_KEY' not in os.environ


def test_legacy_missing_chrome_never_captures(monkeypatch):
    monkeypatch.setattr(buddy, '_front_netflix_window', lambda: None)
    monkeypatch.setattr(buddy, '_chrome_window_id', lambda *a: None)
    monkeypatch.setattr(buddy.subprocess, 'run', lambda *a, **k: pytest.fail('Must not capture the display'))
    with pytest.raises(RuntimeError):
        buddy._capture_b64(window_only=True)


@pytest.mark.parametrize('url', ['https://mail.google.com/', 'https://netflix.com.evil.test/watch/1',
    'https://evil.test/?url=netflix.com/watch/1', 'http://netflix.com/watch/1'])
def test_unrelated_browser_page_is_not_a_capture_target(url):
    from chrome_scripts import parse_capture_window
    assert parse_capture_window(f'1|||{url}|||Netflix|||0|||0|||1200|||800') is None


def test_legacy_tab_switch_discards_image(monkeypatch):
    import numpy as np
    before = ('1', 'https://www.netflix.com/watch/1', 'Netflix', (0,0,1200,800))
    readings = iter([before, None])
    monkeypatch.setattr(buddy, '_front_netflix_window', lambda: next(readings))
    monkeypatch.setattr(buddy, '_chrome_window_id', lambda *a: 123)
    monkeypatch.setattr(buddy.subprocess, 'run', lambda *a, **k: None)
    monkeypatch.setattr('cv2.imread', lambda *a: np.ones((8,8,3), dtype='uint8'))
    with pytest.raises(RuntimeError, match='changed'):
        buddy._capture_b64(window_only=True)


def test_job_details_redact_credentials(tmp_path):
    secret = 'dummy-secret/+value'
    line = f'HTTP error: https://api.themoviedb.org/x?api_key=dummy-secret%2F%2Bvalue&lang=en; {secret}'
    fake = SimpleNamespace(stdout=io.StringIO(line+'\n'), wait=lambda: 1)
    runner = ShowSetupRunner(tmp_path/'unused.db', tmp_path,
        lambda: {'TMDB_API_KEY': secret}, spawn=lambda *a, **kw: fake)
    runner._job = {'details': []}
    runner._run_proc(['fake-no-process'])
    details = str(runner.status())
    assert secret not in details and 'dummy-secret%2F%2Bvalue' not in details
    assert '[REDACTED]' in details


def test_connection_diagnostic_never_sends_saved_image(tmp_path, monkeypatch):
    path = Path(__file__).parents[1]/'scripts/check_claude.py'
    spec = importlib.util.spec_from_file_location('privacy_check_claude', path)
    script = importlib.util.module_from_spec(spec); spec.loader.exec_module(script)
    (tmp_path/'data').mkdir(); (tmp_path/'data/last_capture.jpg').write_bytes(b'private image')
    monkeypatch.setattr(script, 'ROOT', tmp_path)
    monkeypatch.setattr(keystore, 'get_key', lambda *a: 'dummy')
    monkeypatch.setattr(script.llm, 'make_client', lambda *a: object())
    calls = []
    monkeypatch.setattr(script.llm, 'ask', lambda *a, **kw: calls.append(kw) or 'OK')
    assert script.main() == 0
    assert len(calls) == 1 and not calls[0].get('image_b64')
