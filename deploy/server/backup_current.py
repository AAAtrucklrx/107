"""Back up the current deployment databases with independent retention folders."""
from pathlib import Path
import json
import os
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from deploy.server.backup_personal import backup
from xiaowo_web.settings import WebSettings


def main():
    settings = WebSettings.from_env()
    key = os.environ.get('XIAOWO_BACKUP_KEY', '')
    if len(key) < 32 or key in {settings.data_key, settings.mobile_vault_key, settings.session_vault_key, settings.session_secret}:
        raise ValueError('a distinct backup key is required')
    root = Path(os.environ.get('XIAOWO_BACKUP_DIR', '/var/backups/xiaowa-encrypted'))
    targets = {'app': settings.app_db_path, 'review': settings.review_db_path}
    if settings.mobile_auth_enabled:
        targets['mobile'] = settings.mobile_auth_db_path
    if any(not path.is_file() for path in targets.values()):
        raise FileNotFoundError('a required deployment database is missing')
    results = {name: backup(path, root / name, key) for name, path in targets.items()}
    # One-time deployment/migration snapshots have a disclosed 28-day bound.
    # Only known encrypted archive extensions are eligible for cleanup.
    cutoff = time.time() - 28 * 86400
    removed = 0
    for folder in ('migration', 'legacy', 'releases'):
        directory = root / folder
        for path in directory.glob('*.gcm') if directory.is_dir() else []:
            if path.is_file() and not path.is_symlink() and path.stat().st_mtime <= cutoff:
                path.unlink()
                removed += 1
    print(json.dumps({'databases': results, 'expired_archives_removed': removed}, sort_keys=True))


if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        print(json.dumps({'status': 'backup_failed', 'error': type(exc).__name__}), file=sys.stderr)
        raise SystemExit(1)
