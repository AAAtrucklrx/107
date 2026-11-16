"""Deploy only answer composition and public web assets; encrypted rollback first."""
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from datetime import datetime, timezone
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv

root = Path('/opt/xiaowo')
stage = Path(sys.argv[1]).resolve()
manifest = json.loads((stage / 'manifest.json').read_text())
os.chdir(root)
sys.path.insert(0, str(root))
load_dotenv(root / '.env')
load_dotenv('/etc/xiaowa-backup.env')
from xiaowo_web.settings import WebSettings
settings = WebSettings.from_env()
with sqlite3.connect(settings.app_db_path.as_uri() + '?mode=ro', uri=True) as connection:
    if connection.execute("SELECT count(*) FROM web_chat_runs WHERE status IN ('queued','running')").fetchone()[0]:
        raise SystemExit('DEFERRED_ACTIVE_CHAT')

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

target = root / 'agents/qa/nodes.py'
dist = root / 'frontend/dist'
assert digest(target) == manifest['before_nodes'], 'BASELINE_CHANGED'
assert not dist.is_symlink() and dist.is_dir()
for name, expected in manifest['files'].items():
    rel = Path(name)
    assert not rel.is_absolute() and '..' not in rel.parts
    assert name == 'nodes.py' or name.startswith('dist/')
    assert digest(stage / rel) == expected, 'STAGED_HASH_MISMATCH'
assert shutil.disk_usage(root).free > sum((stage / name).stat().st_size for name in manifest['files']) * 3 + 100_000_000
key = os.environ.get('XIAOWO_BACKUP_KEY', '')
assert len(key) >= 32 and key not in {settings.data_key, settings.mobile_vault_key, settings.session_secret}
archive = io.BytesIO()
with tarfile.open(fileobj=archive, mode='w:gz') as tar:
    tar.add(target, arcname='agents/qa/nodes.py')
    tar.add(dist, arcname='frontend/dist')
nonce, aad = os.urandom(12), b'xiaowa-light-results-v1'
cipher = AESGCM(hashlib.sha256(key.encode()).digest())
encrypted = cipher.encrypt(nonce, archive.getvalue(), aad)
assert cipher.decrypt(nonce, encrypted, aad) == archive.getvalue()
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup = Path('/var/backups/xiaowa-encrypted/releases') / f'light-results-{stamp}.tar.gcm'
with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
    stream.write(aad + b'\0' + nonce + encrypted)
    stream.flush(); os.fsync(stream.fileno())
previous_source = target.read_bytes()
owner = target.stat()
old_dist = root / 'frontend' / ('.light-results-old-' + stamp)
new_dist = root / 'frontend' / ('.light-results-new-' + stamp)
shutil.copytree(stage / 'dist', new_dist)
for path in [new_dist, *new_dist.rglob('*')]:
    os.chown(path, owner.st_uid, owner.st_gid)

def put_source(data):
    fd, name = tempfile.mkstemp(prefix='.light-results-', dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.chmod(name, 0o644); os.chown(name, owner.st_uid, owner.st_gid)
        os.replace(name, target)
    finally:
        if os.path.exists(name): os.unlink(name)

def healthy():
    for _ in range(35):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live', timeout=2) as response:
                if response.status == 200: return True
        except Exception:
            pass
        time.sleep(1)
    return False

try:
    dist.rename(old_dist)
    new_dist.rename(dist)
    put_source((stage / 'nodes.py').read_bytes())
    subprocess.run(['systemctl', 'restart', 'xiaowo-web'], check=True, timeout=45)
    assert healthy(), 'HEALTH_FAILED'
    assert digest(target) == manifest['files']['nodes.py']
    assert all(digest(dist / name.removeprefix('dist/')) == expected for name, expected in manifest['files'].items() if name.startswith('dist/'))
except BaseException:
    put_source(previous_source)
    if old_dist.exists():
        if dist.exists(): shutil.rmtree(dist)
        old_dist.rename(dist)
    subprocess.run(['systemctl', 'restart', 'xiaowo-web'], check=True, timeout=45)
    print(json.dumps({'result':'rolled_back','healthy':healthy(),'backup':str(backup)}))
    raise
else:
    shutil.rmtree(old_dist)
    print(json.dumps({'result':'deployed','live':200,'hashes_match':True,'files':len(manifest['files']),'backup':str(backup)}))
