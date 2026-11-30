"""Local screenshot retention and credential redaction. Never uploads data."""
import os
import re
import tempfile
import threading
from pathlib import Path
from urllib.parse import quote, quote_plus

import config_store

LOCK = threading.RLock()


def redact(text, secrets=()):
    text = str(text)
    for secret in sorted({s for s in secrets if s and len(s) >= 8}, key=len, reverse=True):
        for value in (secret, quote(secret, safe=''), quote_plus(secret)):
            text = text.replace(value, '[REDACTED]')
    return re.sub(r'(?i)([?&](?:api_key|access_token|token|key)=)[^&\s\'"<>]+',
                  r'\1[REDACTED]', text)


def capture_paths(data_dir, log_dir=None):
    root = Path(data_dir)
    paths = [root/'last_capture.jpg', root/'last_capture.jpg.tmp']
    if log_dir is not None:
        paths.append(Path(log_dir)/'last_capture.jpg')
    folder = root/'feedback'
    if not folder.is_symlink():
        paths.extend(p for p in folder.glob('*') if p.suffix.lower() in ('.jpg', '.jpeg', '.png'))
    return paths


def delete_images(data_dir, log_dir=None):
    with LOCK:
        for path in capture_paths(data_dir, log_dir):
            if path.is_file() or path.is_symlink():
                path.unlink()


def save_capture(data_dir, config_path, raw):
    with LOCK:
        if config_store.read_config(config_path).get('save_debug_captures') is not True:
            return
        folder = Path(data_dir)
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix='.capture-')
        try:
            with os.fdopen(fd, 'wb') as stream:
                stream.write(raw)
            os.replace(tmp, folder/'last_capture.jpg')
        finally:
            Path(tmp).unlink(missing_ok=True)
