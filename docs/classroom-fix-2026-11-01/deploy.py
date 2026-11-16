"""Narrow source deployment with baseline checks, encrypted backup and rollback."""
from pathlib import Path
import ast
import hashlib
import io
import json
import os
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

ROOT = Path('/opt/xiaowo')
stage = Path(sys.argv[1]).resolve()
manifest = json.loads((stage / 'manifest.json').read_text())
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / '.env')
load_dotenv('/etc/xiaowa-backup.env')
from xiaowo_web.settings import WebSettings
settings = WebSettings.from_env()
with sqlite3.connect(settings.app_db_path.as_uri() + '?mode=ro', uri=True) as connection:
    active = connection.execute("SELECT count(*) FROM web_chat_runs WHERE status IN ('queued','running')").fetchone()[0]
if active:
    raise SystemExit('DEPLOY_DEFERRED_ACTIVE_CHAT')

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None

before = {}
for item in manifest:
    rel = Path(item['path'])
    if rel.is_absolute() or '..' in rel.parts or rel.suffix not in {'.py', '.json'}:
        raise SystemExit('INVALID_MANIFEST_PATH')
    if digest(ROOT / rel) != item['before'] or digest(stage / rel) != item['after']:
        raise SystemExit('SOURCE_BASELINE_CHANGED:' + str(rel))
    content = (stage / rel).read_bytes()
    ast.parse(content, filename=str(rel)) if rel.suffix == '.py' else json.loads(content)
    before[str(rel)] = (ROOT / rel).read_bytes() if (ROOT / rel).exists() else None

key = os.environ.get('XIAOWO_BACKUP_KEY', '')
if len(key) < 32 or key in {settings.data_key, settings.mobile_vault_key, settings.session_secret}:
    raise SystemExit('INDEPENDENT_BACKUP_KEY_REQUIRED')
archive = io.BytesIO()
with tarfile.open(fileobj=archive, mode='w:gz') as tar:
    members = {path: data for path, data in before.items() if data is not None}
    members['release-manifest.json'] = json.dumps(manifest, indent=2).encode()
    for name, data in members.items():
        member = tarfile.TarInfo(name)
        member.size, member.mode = len(data), 0o644
        tar.addfile(member, io.BytesIO(data))
nonce = os.urandom(12)
aad = b'xiaowa-classroom-code-v1'
cipher = AESGCM(hashlib.sha256(key.encode()).digest())
encrypted = cipher.encrypt(nonce, archive.getvalue(), aad)
assert cipher.decrypt(nonce, encrypted, aad) == archive.getvalue()
backup = Path('/var/backups/xiaowa-encrypted/releases') / (
    'classroom-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ') + '.tar.gcm')
with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
    stream.write(aad + b'\0' + nonce + encrypted)
    stream.flush()
    os.fsync(stream.fileno())

def put(data, target):
    owner = target.stat() if target.exists() else ROOT.stat()
    fd, temporary = tempfile.mkstemp(prefix='.classroom-', dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
        os.chmod(temporary, 0o644)
        os.chown(temporary, owner.st_uid, owner.st_gid)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)

def healthy():
    for _ in range(35):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live', timeout=2) as response:
                if response.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False

try:
    for item in manifest:
        put((stage / item['path']).read_bytes(), ROOT / item['path'])
    subprocess.run(['systemctl', 'restart', 'xiaowo-web'], check=True, timeout=45)
    if not healthy() or any(digest(ROOT / item['path']) != item['after'] for item in manifest):
        raise RuntimeError('POST_DEPLOY_CHECK_FAILED')
    print(json.dumps({'result': 'deployed', 'files': len(manifest), 'backup': str(backup),
                      'live': 200, 'hashes_match': True}))
except BaseException:
    for path, data in before.items():
        target = ROOT / path
        if data is None:
            target.unlink(missing_ok=True)
        else:
            put(data, target)
    subprocess.run(['systemctl', 'restart', 'xiaowo-web'], check=True, timeout=45)
    print(json.dumps({'result': 'rolled_back', 'healthy': healthy(), 'backup': str(backup)}))
    raise
