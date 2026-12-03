"""Local show deletion. No keys, network calls, evaluation frames or feedback are involved."""
from contextlib import nullcontext
from copy import deepcopy
from pathlib import Path
import re
import shutil
import uuid

import config_store
import timeline
from show_jobs import JobBusy


def delete_show(db, config_path, data_dir, runner, show_id, on_deleted=None):
    if not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_-]{0,159}', show_id):
        raise ValueError('Invalid show identifier')
    data = Path(data_dir).resolve()
    shows = data / 'shows'
    folder = shows / show_id
    if shows.is_symlink() or folder.is_symlink() or folder.resolve().parent != shows.resolve():
        raise ValueError('Show files must be stored inside the local shows folder')
    staged = shows / ('.deleting-' + uuid.uuid4().hex)
    guard = runner.idle_for_delete(show_id) if hasattr(runner, 'idle_for_delete') else nullcontext()
    with guard, config_store.locked_config():
        job = runner.status() if runner else None
        if job and job.get('state') == 'running':
            raise JobBusy('Wait for the current setup to finish or cancel before deleting a show.')
        if not db.get_show(show_id):
            raise FileNotFoundError('Show not found')
        moved = written = False
        original = {}

        def remove_position(cfg):
            original.update(deepcopy(cfg))
            cfg['subtitle_epoch'] = str(uuid.uuid4())
            positions = dict(config_store.positions(cfg))
            positions.pop(show_id, None)
            cfg['positions'] = positions
            if cfg.get('show_id') == show_id:
                cfg.update(show_id=None, season=1, episode=1)

        try:
            if folder.exists():
                folder.rename(staged)
                moved = True
            with db.deleting_show(show_id):
                config_store.update_config(config_path, remove_position)
                written = True
        except Exception:
            if moved:
                staged.rename(folder)
            if written:
                def restore(cfg):
                    cfg.clear()
                    cfg.update(original)
                config_store.update_config(config_path, restore)
            raise
        timeline.clear_visual()
        if on_deleted:
            on_deleted(show_id)
        cleanup_pending = False
        if moved:
            try:
                shutil.rmtree(staged)
            except OSError:
                cleanup_pending = True
        return {'ok': True, 'cleanup_pending': cleanup_pending}
