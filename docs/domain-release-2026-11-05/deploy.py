"""One-time domain configuration on 150.158.32.37; root, existing venv required.

Preserves IP nginx vhosts and all auth keys. Encrypts rollback material with the
existing backup key, then changes only public_origin and adds a domain vhost.
"""
import hashlib
import io
import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
from datetime import datetime, timezone

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import dotenv_values

ROOT = Path('/opt/xiaowo')
ORIGIN = 'https://xn--fiqy8y78zk5k.com'
ENV = ROOT / '.env'
VHOST = Path('/etc/nginx/sites-available/xiaowa-domain')
ENABLED = Path('/etc/nginx/sites-enabled/xiaowa-domain')
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))
from xiaowo_web.settings import WebSettings

source = dict(os.environ)
source.update(dotenv_values(ENV))
old_settings = WebSettings.from_env(source)
assert old_settings.public_origin == 'https://150.158.32.37', 'BASELINE_ORIGIN_CHANGED'
new_settings = WebSettings.from_env({**source, 'XIAOWO_PUBLIC_ORIGIN': ORIGIN})
assert new_settings.cookie_secure and new_settings.mobile_auth_enabled == old_settings.mobile_auth_enabled
assert new_settings.mobile_vault_key == old_settings.mobile_vault_key
with sqlite3.connect(old_settings.app_db_path.as_uri() + '?mode=ro', uri=True) as db:
    assert not db.execute("SELECT count(*) FROM web_chat_runs WHERE status IN ('queued','running')").fetchone()[0], 'DEFERRED_ACTIVE_CHAT'
assert not VHOST.exists() and not ENABLED.exists() and not ENABLED.is_symlink(), 'DOMAIN_ALREADY_CONFIGURED'
config = Path(sys.argv[1]).read_bytes()
assert b'server_name xn--fiqy8y78zk5k.com' in config and b'150.158.32.37' not in config
assert Path('/etc/letsencrypt/live/xiaowa-domain/fullchain.pem').is_file()
previous = ENV.read_bytes()
candidate, count = re.subn(rb'(?m)^XIAOWO_PUBLIC_ORIGIN=[^\r\n]*', b'XIAOWO_PUBLIC_ORIGIN=' + ORIGIN.encode(), previous)
assert count == 1, 'ORIGIN_MUST_BE_UNIQUE'

backup_env = dotenv_values('/etc/xiaowa-backup.env')
key = backup_env.get('XIAOWO_BACKUP_KEY', '')
assert len(key) >= 32 and key not in {old_settings.data_key, old_settings.session_secret, old_settings.mobile_vault_key}
archive = io.BytesIO()
with tarfile.open(fileobj=archive, mode='w:gz') as tar:
    tar.add(ENV, arcname='opt/xiaowo/.env')
    tar.add('/etc/nginx/sites-available', arcname='etc/nginx/sites-available')
    tar.add('/etc/nginx/sites-enabled', arcname='etc/nginx/sites-enabled')
    data = json.dumps({'old_origin': old_settings.public_origin, 'new_origin': ORIGIN,
                       'new_vhost': str(VHOST), 'new_enabled': str(ENABLED)}).encode()
    info = tarfile.TarInfo('domain-manifest.json'); info.size = len(data)
    tar.addfile(info, io.BytesIO(data))
aad = b'xiaowa-domain-v1'
nonce = os.urandom(12)
cipher = AESGCM(hashlib.sha256(key.encode()).digest())
encrypted = cipher.encrypt(nonce, archive.getvalue(), aad)
assert cipher.decrypt(nonce, encrypted, aad) == archive.getvalue()
stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup = Path('/var/backups/xiaowa-encrypted/releases') / f'domain-{stamp}.tar.gcm'
with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
    stream.write(aad + b'\0' + nonce + encrypted)
    stream.flush(); os.fsync(stream.fileno())
env_stat = ENV.stat()

def put_env(content):
    fd, temp = tempfile.mkstemp(prefix='.domain-', dir=ROOT)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content); stream.flush(); os.fsync(stream.fileno())
        os.chmod(temp, env_stat.st_mode & 0o777)
        os.chown(temp, env_stat.st_uid, env_stat.st_gid)
        os.replace(temp, ENV)
    finally:
        if os.path.exists(temp): os.unlink(temp)

def run(*args):
    subprocess.run(args, check=True, timeout=45)

def healthy():
    for _ in range(40):
        try:
            with urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live', timeout=2) as response:
                if response.status == 200: return True
        except Exception:
            pass
        time.sleep(1)
    return False

try:
    VHOST.write_bytes(config); VHOST.chmod(0o644)
    ENABLED.symlink_to(VHOST)
    run('nginx', '-t')
    put_env(candidate)
    run('systemctl', 'restart', 'xiaowo-web')
    assert healthy(), 'HEALTH_FAILED'
    run('systemctl', 'reload', 'nginx')
except BaseException:
    put_env(previous)
    ENABLED.unlink(missing_ok=True); VHOST.unlink(missing_ok=True)
    run('nginx', '-t')
    run('systemctl', 'restart', 'xiaowo-web')
    run('systemctl', 'reload', 'nginx')
    print(json.dumps({'result': 'rolled_back', 'healthy': healthy(), 'backup': str(backup)}))
    raise
print(json.dumps({'result': 'deployed', 'live': 200, 'public_origin': ORIGIN, 'backup': str(backup)}))
