"""Scoped deployment with verified encrypted rollback; run as root on new host."""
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
with sqlite3.connect(settings.app_db_path.as_uri() + '?mode=ro', uri=True) as db:
    if db.execute("SELECT count(*) FROM web_chat_runs WHERE status IN ('queued','running')").fetchone()[0]:
        raise SystemExit('DEFERRED_ACTIVE_CHAT')

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None

sources = manifest['before']
allow = {'agents/qa/recommendation.py', 'agents/qa/domain.py', 'agents/qa/nodes.py',
         'tools/activity_tools.py', 'services/cas_client.py', 'services/jw_reconnect.py',
         'xiaowo_web/campus/service.py', 'xiaowo_web/api/routers/campus.py'}
assert set(sources) == allow
assert set(manifest['files']) == allow | {str(p.relative_to(stage)) for p in (stage / 'frontend/dist').rglob('*') if p.is_file()}
assert (stage / 'frontend/dist/index.html').is_file()
for name, expected in sources.items():
    assert digest(root / name) == expected, 'BASELINE_CHANGED: ' + name
for name, expected in manifest['files'].items():
    rel = Path(name)
    assert not rel.is_absolute() and '..' not in rel.parts
    assert name in allow or name.startswith('frontend/dist/')
    assert not (stage / rel).is_symlink()
    assert digest(stage / rel) == expected, 'STAGED_HASH_MISMATCH'
dist = root / 'frontend/dist'
assert dist.is_dir() and not dist.is_symlink()
assert shutil.disk_usage(root).free > sum((stage / name).stat().st_size for name in manifest['files']) * 3 + 100_000_000
key = os.environ.get('XIAOWO_BACKUP_KEY', '')
assert len(key) >= 32 and key not in {settings.data_key, settings.mobile_vault_key, settings.session_secret}
previous = {name: (root / name).read_bytes() if (root / name).exists() else None for name in sources}
archive = io.BytesIO()
with tarfile.open(fileobj=archive, mode='w:gz') as tar:
    for name in sources:
        if previous[name] is not None: tar.add(root / name, arcname=name)
    tar.add(dist, arcname='frontend/dist')
    info = tarfile.TarInfo('release-manifest.json')
    data = json.dumps(manifest).encode(); info.size = len(data)
    tar.addfile(info, io.BytesIO(data))
nonce, aad = os.urandom(12), b'xiaowa-campus-reliability-v1'
cipher = AESGCM(hashlib.sha256(key.encode()).digest())
encrypted = cipher.encrypt(nonce, archive.getvalue(), aad)
assert cipher.decrypt(nonce, encrypted, aad) == archive.getvalue()
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup = Path('/var/backups/xiaowa-encrypted/releases') / f'campus-reliability-{stamp}.tar.gcm'
with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
    stream.write(aad + b'\0' + nonce + encrypted); stream.flush(); os.fsync(stream.fileno())
owner = (root / 'services/cas_client.py').stat()
old_dist = root / 'frontend' / ('.campus-old-' + stamp)
new_dist = root / 'frontend' / ('.campus-new-' + stamp)
shutil.copytree(stage / 'frontend/dist', new_dist)
for path in [new_dist, *new_dist.rglob('*')]: os.chown(path, owner.st_uid, owner.st_gid)

def put_source(name, data):
    target = root / name
    if data is None:
        target.unlink(missing_ok=True)
        return
    fd, temp = tempfile.mkstemp(prefix='.campus-', dir=target.parent)
    try:
        with os.fdopen(fd, 'wb') as stream: stream.write(data)
        os.chmod(temp, 0o644); os.chown(temp, owner.st_uid, owner.st_gid)
        os.replace(temp, target)
    finally:
        if os.path.exists(temp): os.unlink(temp)

def healthy():
    for _ in range(35):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live', timeout=2) as response:
                if response.status == 200: return True
        except Exception: pass
        time.sleep(1)
    return False

try:
    subprocess.run(['systemctl','stop','xiaowo-web'], check=True, timeout=45)
    dist.rename(old_dist); new_dist.rename(dist)
    for name in sources: put_source(name, (stage / name).read_bytes())
    subprocess.run(['systemctl','start','xiaowo-web'], check=True, timeout=45)
    assert healthy(), 'HEALTH_FAILED'
    assert all(digest(root / name) == expected for name, expected in manifest['files'].items())
except BaseException:
    for name, data in previous.items(): put_source(name, data)
    if old_dist.exists():
        if dist.exists(): shutil.rmtree(dist)
        old_dist.rename(dist)
    subprocess.run(['systemctl','restart','xiaowo-web'], check=True, timeout=45)
    print(json.dumps({'result':'rolled_back','healthy':healthy(),'backup':str(backup)}))
    raise
else:
    shutil.rmtree(old_dist)
    print(json.dumps({'result':'deployed','live':200,'hashes_match':True,'files':len(manifest['files']),'backend_files':len(sources),'backup':str(backup)}))
