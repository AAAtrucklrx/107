#!/usr/bin/env python3
"""Install one verified static release, preserve the API proxy, and roll back failures."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from datetime import datetime, timezone

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('stage', type=Path)
parser.add_argument('release_id')
parser.add_argument('archive_sha256')
parser.add_argument('nginx_baseline_sha256')
parser.add_argument('--static-only', action='store_true', help='Switch current without writing or reloading nginx')
parser.add_argument('--download-routes-only', action='store_true', help='Require all other nginx configuration to stay unchanged')
args = parser.parse_args()
if args.static_only and args.download_routes_only:
    parser.error('--static-only and --download-routes-only are mutually exclusive')
stage = args.stage.resolve()
release_id = args.release_id
expected_archive_hash = args.archive_sha256
expected_nginx_hash = args.nginx_baseline_sha256
if os.geteuid() != 0 or not re.fullmatch(r'website-\d{8}T\d{6}Z', release_id):
    raise SystemExit('Root and a valid release ID are required')
archive = stage / 'website.tar.gz'
config = Path('/etc/nginx/sites-available/xiaowa-domain')
base = Path('/var/www/xiaowa-website')
release = base / 'releases' / release_id
current = base / 'current'
backup = Path('/var/backups/xiaowa-website') / release_id

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True).stdout.strip()

def atomic_config(source, target):
    descriptor, name = tempfile.mkstemp(prefix='.xiaowa-', dir=target.parent)
    try:
        with os.fdopen(descriptor, 'wb') as stream:
            stream.write(source.read_bytes())
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, 0o644)
        os.replace(name, target)
    finally:
        if os.path.exists(name): os.unlink(name)

if digest(archive) != expected_archive_hash:
    raise SystemExit('Transfer archive checksum mismatch')
if digest(config) != expected_nginx_hash:
    raise SystemExit('Nginx baseline changed; refusing overwrite')
if release.exists() or backup.exists() or (current.exists() and not current.is_symlink()):
    raise SystemExit('Release/backup path already exists or current is not a symlink')
previous = os.readlink(current) if current.is_symlink() else None
if args.static_only and (previous is None or not current.is_dir()):
    raise SystemExit('Static-only deployment requires an existing release to roll back to')
manifest = json.loads((stage / 'release-manifest.json').read_text())
if manifest['release_id'] != release_id or manifest['archive_sha256'] != expected_archive_hash:
    raise SystemExit('Manifest identity mismatch')
if not args.static_only:
    if digest(stage / 'xiaowa-domain.conf') != manifest['nginx_sha256']:
        raise SystemExit('New nginx checksum mismatch')
    # Preserve the existing API proxy block exactly.
    old_config = config.read_text()
    new_config = (stage / 'xiaowa-domain.conf').read_text()
    api_blocks = lambda text: re.findall(r'    location /api/ \{.*?\n    \}', text, flags=re.S)
    if api_blocks(old_config) != api_blocks(new_config):
        raise SystemExit('The existing API routes must stay byte-for-byte unchanged')
    revoked_routes = lambda text: re.findall(r'    location \^~ /assets/phone/ \{.*?\n    \}', text, flags=re.S)
    if not revoked_routes(old_config) or revoked_routes(old_config) != revoked_routes(new_config):
        raise SystemExit('The revoked phone asset routes must stay byte-for-byte unchanged')
    if args.download_routes_only:
        download_routes = re.compile(r'^    location (?=[^\n]*?/downloads/)[^\n]+(?: \{[^\n]*\}[^\n]*| \{\n.*?\n    \})\n', re.M | re.S)
        if not download_routes.search(old_config) or not download_routes.search(new_config):
            raise SystemExit('Expected nginx download routes in both configurations')
        if download_routes.sub('', old_config) != download_routes.sub('', new_config):
            raise SystemExit('Nginx configuration outside the download routes changed')
backup.mkdir(parents=True, mode=0o700)
backup.chmod(0o700)
shutil.copy2(config, backup / 'nginx-before.conf')
shutil.copy2(stage / 'release-manifest.json', backup / 'release-manifest.json')
state = {'previous_target': previous, 'release_target': str(release), 'config': str(config), 'base': str(base), 'baseline_sha256': expected_nginx_hash, 'static_only': args.static_only}
(backup / 'state.json').write_text(json.dumps(state, indent=2) + '\n')
rollback_source = '''#!/usr/bin/env python3
import json, os, subprocess, tempfile
from pathlib import Path
backup=Path(__file__).resolve().parent
state=json.loads((backup/'state.json').read_text())
base=Path(state['base']); current=base/'current'; temporary=base/'.rollback-current'
if state['static_only'] and (not current.is_symlink() or os.readlink(current) != state['release_target']):
    raise SystemExit('Current website release changed; refusing to roll back another release')
if temporary.is_symlink(): temporary.unlink()
if state['previous_target']:
    temporary.symlink_to(state['previous_target']); os.replace(temporary,current)
elif current.is_symlink(): current.unlink()
if state['static_only']:
    print('Previous static release restored.')
    raise SystemExit(0)
target=Path(state['config'])
descriptor,name=tempfile.mkstemp(prefix='.xiaowa-rollback-',dir=target.parent)
with os.fdopen(descriptor,'wb') as stream:
    stream.write((backup/'nginx-before.conf').read_bytes()); stream.flush(); os.fsync(stream.fileno())
os.chmod(name,0o644); os.replace(name,target)
subprocess.run(['nginx','-t'],check=True)
subprocess.run(['systemctl','reload','nginx'],check=True)
print('Previous website configuration restored; API process was not restarted.')
'''
(backup / 'rollback.py').write_text(rollback_source)
(backup / 'rollback.py').chmod(0o700)
files = manifest['files']
latest = manifest['latest']
apk_path = 'downloads/' + latest['fileName']
apk_record = {'bytes': latest['size'], 'sha256': latest['sha256']}
if files.get(apk_path) != apk_record or 'downloads/latest.json' not in files:
    raise SystemExit('Archive manifest is missing the approved update files')
with tarfile.open(archive, 'r:gz') as bundle:
    members = bundle.getmembers()
    if len(members) != len(files) or {member.name for member in members} != set(files):
        raise SystemExit('Archive members differ from manifest')
    for member in members:
        path = PurePosixPath(member.name)
        if not member.isfile() or path.is_absolute() or '..' in path.parts:
            raise SystemExit('Unsafe archive member')
        data = bundle.extractfile(member).read()
        if len(data) != files[member.name]['bytes'] or hashlib.sha256(data).hexdigest() != files[member.name]['sha256']:
            raise SystemExit('Archive file checksum mismatch')
    release.mkdir(parents=True, mode=0o755)
    for member in members:
        target = release / member.name
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        target.write_bytes(bundle.extractfile(member).read())
        target.chmod(0o644)
for name, entry in files.items():
    if digest(release / name) != entry['sha256']:
        raise SystemExit('Installed file checksum mismatch')
if args.static_only and (not current.is_symlink() or os.readlink(current) != previous or digest(config) != expected_nginx_hash):
    raise SystemExit('Current release or nginx baseline changed during installation')
temporary = base / ('.current-' + release_id)
temporary.symlink_to(release)
os.replace(temporary, current)
try:
    if not args.static_only:
        atomic_config(stage / 'xiaowa-domain.conf', config)
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
    # Wait for the exact new index bytes to become live.
    deadline = time.monotonic() + 8
    ready_attempts = 0
    while True:
        ready_attempts += 1
        result = subprocess.run(['curl', '--noproxy', '*', '--fail', '--silent', '--show-error', '--max-time', '2', '--resolve', 'xn--fiqy8y78zk5k.com:443:127.0.0.1', 'https://xn--fiqy8y78zk5k.com/'], capture_output=True)
        if result.returncode == 0 and hashlib.sha256(result.stdout).hexdigest() == files['index.html']['sha256']:
            break
        if time.monotonic() >= deadline:
            raise RuntimeError('New homepage did not become active; curl status ' + str(result.returncode))
        time.sleep(0.2)
    for path in ('/privacy.html', '/api/v1/health/live', '/api/v1/health/ready'):
        run('curl', '--noproxy', '*', '--fail', '--silent', '--show-error', '--max-time', '15', '--resolve', 'xn--fiqy8y78zk5k.com:443:127.0.0.1', 'https://xn--fiqy8y78zk5k.com' + path)
    latest_body = subprocess.run(['curl', '--noproxy', '*', '--fail', '--silent', '--show-error', '--max-time', '15', '--resolve', 'xn--fiqy8y78zk5k.com:443:127.0.0.1', 'https://xn--fiqy8y78zk5k.com/downloads/latest.json'], check=True, capture_output=True).stdout
    if hashlib.sha256(latest_body).hexdigest() != files['downloads/latest.json']['sha256'] or json.loads(latest_body) != latest:
        raise ValueError('Actual HTTPS update manifest does not match the release')
    downloaded = subprocess.run(['curl', '--noproxy', '*', '--fail', '--silent', '--show-error', '--max-time', '30', '--resolve', 'xn--fiqy8y78zk5k.com:443:127.0.0.1', 'https://xn--fiqy8y78zk5k.com/' + apk_path], check=True, capture_output=True).stdout
    if len(downloaded) != files[apk_path]['bytes'] or hashlib.sha256(downloaded).hexdigest() != files[apk_path]['sha256']:
        raise ValueError('Actual HTTPS APK download does not match the release')
except Exception:
    subprocess.run([sys.executable, str(backup / 'rollback.py')], check=True)
    raise
receipt = {'release_id': release_id, 'deployed_at': datetime.now(timezone.utc).isoformat(), 'archive_sha256': digest(archive), 'nginx_before_sha256': expected_nginx_hash, 'nginx_after_sha256': digest(config), 'nginx_reloaded': not args.static_only, 'files_verified': len(files), 'release': str(release), 'backup': str(backup), 'previous_target': previous, 'rollback': 'sudo -n python3 ' + str(backup / 'rollback.py'), 'api_proxy_unchanged': True, 'backend_restart': False, 'local_https_health': 'passed', 'homepage_ready_attempts': ready_attempts, 'https_apk_sha256': hashlib.sha256(downloaded).hexdigest()}
(backup / 'deployment.json').write_text(json.dumps(receipt, indent=2) + '\n')
print(json.dumps(receipt, indent=2))
