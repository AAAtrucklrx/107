"""Scoped public-source excerpt deploy; encrypted rollback includes removal of newly added modules."""
import hashlib, io, json, os, sqlite3, subprocess, sys, tarfile, tempfile, time
from pathlib import Path
from datetime import datetime, timezone
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from dotenv import load_dotenv
ROOT=Path('/opt/xiaowo');stage=Path(sys.argv[1]).resolve()
os.chdir(ROOT);sys.path.insert(0,str(ROOT));load_dotenv(ROOT/'.env');load_dotenv('/etc/xiaowa-backup.env')
from xiaowo_web.settings import WebSettings
settings=WebSettings.from_env()
manifest=json.loads((stage/'manifest.json').read_text())
allow={'xiaowo_web/chat/runner.py', 'xiaowo_web/chat/manager.py', 'xiaowo_web/evidence/pipeline.py', 'xiaowo_web/evidence/excerpts.py'}
assert set(manifest['files'])==set(manifest['before'])==allow
assert {name for name, value in manifest['before'].items() if value is None} == {'xiaowo_web/evidence/excerpts.py'}, 'UNEXPECTED_NEW_MODULE'
assert hashlib.sha256((stage/'review-manifest.json').read_bytes()).hexdigest()==manifest['review_manifest_sha256'], 'REVIEW_MANIFEST_MISMATCH'
hashof=lambda p:hashlib.sha256(p.read_bytes()).hexdigest() if p.exists() else None
for name in allow:
 assert hashof(ROOT/name)==manifest['before'][name], 'BASELINE_CHANGED: '+name
 assert hashof(stage/name)==manifest['files'][name], 'UPLOAD_MISMATCH: '+name
 compile((stage/name).read_text(),name,'exec')
with sqlite3.connect(settings.app_db_path.as_uri()+'?mode=ro',uri=True) as db:
 assert db.execute("select count(*) from web_chat_runs where status in ('queued','running')").fetchone()[0]==0,'ACTIVE_CHAT'
key=os.environ.get('XIAOWO_BACKUP_KEY','');assert len(key)>=32
assert key not in {settings.data_key,settings.mobile_vault_key,settings.session_secret}
previous={n:(ROOT/n).read_bytes() if (ROOT/n).exists() else None for n in allow}
archive=io.BytesIO()
with tarfile.open(fileobj=archive,mode='w:gz') as tar:
 for n,data in previous.items():
  if data is not None:
   info=tarfile.TarInfo(n);info.size=len(data);tar.addfile(info,io.BytesIO(data))
 data=json.dumps(manifest).encode();info=tarfile.TarInfo('release-manifest.json');info.size=len(data);tar.addfile(info,io.BytesIO(data))
aad=b'xiaowa-ui-source-v1';nonce=os.urandom(12);cipher=AESGCM(hashlib.sha256(key.encode()).digest())
sealed=cipher.encrypt(nonce,archive.getvalue(),aad);assert cipher.decrypt(nonce,sealed,aad)==archive.getvalue()
stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup=Path('/var/backups/xiaowa-encrypted/releases')/f'ui-source-{stamp}.tar.gcm'
with os.fdopen(os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),'wb') as f:
 f.write(aad+b'\0'+nonce+sealed);f.flush();os.fsync(f.fileno())
owner=(ROOT/'xiaowo_web/chat/runner.py').stat()
def put(name,data):
 p=ROOT/name
 if data is None:p.unlink(missing_ok=True);return
 fd,tmp=tempfile.mkstemp(prefix='.ui-source-deploy-',dir=p.parent)
 try:
  with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
  os.chmod(tmp,0o644);os.chown(tmp,owner.st_uid,owner.st_gid);os.replace(tmp,p)
 finally:
  if os.path.exists(tmp):os.unlink(tmp)
def healthy():
 import urllib.request
 for _ in range(35):
  try:
   with urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/live',timeout=2) as r:
    if r.status==200:return True
  except Exception:pass
  time.sleep(1)
 return False
try:
 subprocess.run(['systemctl','stop','xiaowo-web'],check=True,timeout=45)
 for n in allow:put(n,(stage/n).read_bytes())
 subprocess.run(['systemctl','start','xiaowo-web'],check=True,timeout=45)
 assert healthy(),'HEALTH_FAILED'
 assert all(hashof(ROOT/n)==manifest['files'][n] for n in allow)
except BaseException:
 for n,data in previous.items():put(n,data)
 subprocess.run(['systemctl','restart','xiaowo-web'],check=True,timeout=45)
 print(json.dumps({'result':'rolled_back','healthy':healthy(),'backup':str(backup)}));raise
print(json.dumps({'result':'deployed','healthy':True,'backup':str(backup),'files':sorted(allow)}))
