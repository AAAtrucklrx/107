"""Scoped API-only rollout; prepare locally, execute explicitly on the new host.

Usage: sudo /opt/xiaowo/.venv/bin/python /tmp/xiaowa-api-only-ID/deploy.py STAGE
STAGE must be /tmp/xiaowa-api-only-ID and contain manifest.json, the five source
files at repository-relative paths, and the three nginx files beside this script.

Manifest schema (all digests are lowercase SHA-256):
{
  "version": 1, "target_host": "150.158.32.37",
  "before": {"xiaowo_web/main.py": "...", ... all five SOURCES},
  "files": {"xiaowo_web/main.py": "...", ... all five SOURCES},
  "nginx_before": {"xiaowa-domain.nginx": "...", ... all three NGINX},
  "nginx_files": {"xiaowa-domain.nginx": "...", ... all three NGINX},
  "frontend_before": {"dist/index.html": "...", ... every frontend file},
  "frontend_bytes": 30450464
}

No plaintext environment, cookie, database, or key is placed in the stage. The
old environment, changed sources/nginx, and exact frontend tree are backed up
with the existing independent backup key. No cert, data, or auth store is changed.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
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
ENV = ROOT / '.env'
FRONTEND = ROOT / 'frontend'
ORIGIN = 'https://xn--fiqy8y78zk5k.com'
MACHINE_SHA256 = '9ccd9142c26ad4329ab80ad509680cbfdeea5bafacd30e87693d353e4f0eeb62'
SOURCES = frozenset({
    'xiaowo_web/main.py', 'xiaowo_web/settings.py',
    'xiaowo_web/api/dependencies.py', 'xiaowo_web/api/routers/auth.py',
    'xiaowo_web/api/routers/system.py',
})
NGINX = {
    'xiaowa-domain.nginx': Path('/etc/nginx/sites-available/xiaowa-domain'),
    'xiaowo-https.nginx': Path('/etc/nginx/sites-available/xiaowo-https'),
    'xiaowo-http.nginx': Path('/etc/nginx/sites-available/xiaowo'),
}
AAD = b'xiaowa-apk-domain-api-only-v1'


def require(condition, code):
    if not condition:
        raise RuntimeError(code)


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def regular(path):
    require(path.is_file() and not path.is_symlink(), 'EXPECTED_REGULAR_FILE')
    require(path.resolve() == path.absolute(), 'SYMLINK_PATH_REJECTED')


def frontend_snapshot(path):
    require(path.is_dir() and not path.is_symlink(), 'FRONTEND_NOT_DIRECTORY')
    require(path.resolve() == path.absolute(), 'FRONTEND_SYMLINK_PARENT')
    require({p.name for p in path.iterdir()} == {'dist'}, 'UNEXPECTED_FRONTEND_CONTENT')
    require((path / 'dist/index.html').is_file(), 'FRONTEND_INDEX_MISSING')
    files, size = {}, 0
    for child in sorted(path.rglob('*')):
        require(not child.is_symlink(), 'FRONTEND_SYMLINK_REJECTED')
        if child.is_dir():
            continue
        require(stat.S_ISREG(child.stat().st_mode), 'FRONTEND_SPECIAL_FILE_REJECTED')
        files[child.relative_to(path).as_posix()] = digest(child)
        size += child.stat().st_size
    return files, size


def atomic_put(path, data, metadata):
    fd, name = tempfile.mkstemp(prefix='.api-only-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(name, stat.S_IMODE(metadata.st_mode))
        os.chown(name, metadata.st_uid, metadata.st_gid)
        os.replace(name, path)
        fd = os.open(path.parent, os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def run(*args, timeout=45):
    result = subprocess.run(args, capture_output=True, timeout=timeout)
    require(result.returncode == 0, 'COMMAND_FAILED_' + Path(args[0]).name)
    return result.stdout


def healthy():
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for _ in range(35):
        try:
            with opener.open('http://127.0.0.1:8000/api/v1/health/live', timeout=2) as response:
                if response.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(1)
    return False


def verify_status(host, path, expected, scheme='https'):
    # systemctl reload signals nginx; old workers can briefly retain old routes.
    # Require the final status, but allow bounded convergence after the HUP.
    port = 443 if scheme == 'https' else 80
    for attempt in range(10):
        code = run('curl', '--noproxy', '*', '--silent', '--show-error',
                   '--connect-timeout', '5', '--max-time', '15',
                   '--resolve', f'{host}:{port}:127.0.0.1', '-o', '/dev/null',
                   '-w', '%{http_code}', f'{scheme}://{host}{path}').decode().strip()
        if code == expected:
            return
        print(json.dumps({'check': 'nginx_reload_convergence', 'host': host,
                          'path': path, 'status': code, 'expected': expected,
                          'attempt': attempt + 1}), flush=True)
        if attempt < 9:
            time.sleep(0.5)
    raise RuntimeError(f'API_ONLY_CHECK_FAILED_{host}_{path}_{code}_EXPECTED_{expected}')


def verify_https():
    for host in ('xn--fiqy8y78zk5k.com', 'www.xn--fiqy8y78zk5k.com', '150.158.32.37'):
        for path, expected in (('/api/v1/health/live', '200'), ('/', '410'), ('/academic', '410')):
            verify_status(host, path, expected)
        verify_status(host, '/.well-known/acme-challenge/api-only-not-present', '404', 'http')


def main():
    require(os.geteuid() == 0, 'ROOT_REQUIRED')
    require(digest(Path('/etc/machine-id')) == MACHINE_SHA256, 'WRONG_SERVER')
    require(len(sys.argv) == 2, 'ONE_STAGE_ARGUMENT_REQUIRED')
    stage = Path(sys.argv[1]).absolute()
    require(stage.parent == Path('/tmp') and stage.name.startswith('xiaowa-api-only-'), 'INVALID_STAGE')
    require(stage.resolve() == stage and not stage.is_symlink(), 'STAGE_SYMLINK_REJECTED')
    regular(stage / 'manifest.json')
    manifest = json.loads((stage / 'manifest.json').read_text())
    require(manifest.get('version') == 1 and manifest.get('target_host') == '150.158.32.37', 'WRONG_MANIFEST')
    require(set(manifest['before']) == set(manifest['files']) == SOURCES, 'SOURCE_ALLOWLIST_MISMATCH')
    require(set(manifest['nginx_before']) == set(manifest['nginx_files']) == set(NGINX), 'NGINX_ALLOWLIST_MISMATCH')
    for group in ('before', 'files', 'nginx_before', 'nginx_files', 'frontend_before'):
        require(all(isinstance(v, str) and re.fullmatch(r'[0-9a-f]{64}', v)
                    for v in manifest[group].values()), 'INVALID_HASH')
    require(isinstance(manifest['frontend_bytes'], int) and manifest['frontend_bytes'] > 0, 'INVALID_FRONTEND_SIZE')
    targets = {name: ROOT / name for name in SOURCES} | NGINX
    staged = {}
    for name, target in targets.items():
        regular(target)
        regular(stage / name)
        before_group, new_group = ('before', 'files') if name in SOURCES else ('nginx_before', 'nginx_files')
        require(digest(target) == manifest[before_group][name], 'BASELINE_CHANGED_' + name)
        require(digest(stage / name) == manifest[new_group][name], 'STAGED_HASH_MISMATCH_' + name)
        staged[name] = (stage / name).read_bytes()
        require(hashlib.sha256(staged[name]).hexdigest() == manifest[new_group][name], 'STAGED_CONTENT_CHANGED')
        if name in SOURCES:
            compile(staged[name], name, 'exec')
    for target in NGINX.values():
        link = Path('/etc/nginx/sites-enabled') / target.name
        require(link.is_symlink() and link.resolve() == target, 'NGINX_LINK_CHANGED')
    tree, tree_bytes = frontend_snapshot(FRONTEND)
    require(tree == manifest['frontend_before'] and tree_bytes == manifest['frontend_bytes'], 'FRONTEND_BASELINE_CHANGED')
    require(shutil.disk_usage(ROOT).free > tree_bytes * 3 + 100_000_000, 'INSUFFICIENT_DISK')
    regular(ENV)
    require(stat.S_IMODE(ENV.stat().st_mode) & 0o077 == 0, 'ENV_NOT_PRIVATE')
    os.chdir(ROOT)
    sys.path.insert(0, str(ROOT))
    from xiaowo_web.settings import WebSettings
    source = dict(os.environ)
    source.update(dotenv_values(ENV))
    settings = WebSettings.from_env(source)
    require(settings.public_origin == ORIGIN and settings.mobile_auth_enabled, 'AUTH_BASELINE_CHANGED')
    with sqlite3.connect(settings.app_db_path.as_uri() + '?mode=ro', uri=True) as db:
        require(not db.execute("SELECT count(*) FROM web_chat_runs WHERE status IN ('queued','running')").fetchone()[0], 'DEFERRED_ACTIVE_CHAT')
    previous_env = ENV.read_bytes()
    candidate, count = re.subn(rb'(?m)^[ \t]*(?:export[ \t]+)?XIAOWO_API_ONLY[ \t]*=[^\r\n]*',
                               b'XIAOWO_API_ONLY=true', previous_env)
    require(count <= 1, 'DUPLICATE_API_ONLY_SETTING')
    if count == 0:
        candidate += (b'' if candidate.endswith(b'\n') else b'\n') + b'XIAOWO_API_ONLY=true\n'
    parsed_before = dotenv_values(stream=io.StringIO(previous_env.decode('utf-8')))
    parsed_after = dotenv_values(stream=io.StringIO(candidate.decode('utf-8')))
    require(parsed_after == {**parsed_before, 'XIAOWO_API_ONLY': 'true'}, 'ENV_SCOPE_CHANGED')
    previous = {path: path.read_bytes() for path in [ENV, *targets.values()]}
    metadata = {path: path.stat() for path in previous}
    key = dotenv_values('/etc/xiaowa-backup.env').get('XIAOWO_BACKUP_KEY', '')
    require(len(key) >= 32 and key not in {settings.data_key, settings.mobile_vault_key,
            settings.session_secret, settings.session_vault_key}, 'INDEPENDENT_BACKUP_KEY_REQUIRED')
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode='w:gz') as tar:
        for path in previous:
            tar.add(path, arcname=str(path).lstrip('/'))
        for target in NGINX.values():
            link = Path('/etc/nginx/sites-enabled') / target.name
            tar.add(link, arcname=str(link).lstrip('/'))
        tar.add(FRONTEND, arcname='opt/xiaowo/frontend')
        data = json.dumps(manifest, sort_keys=True).encode()
        info = tarfile.TarInfo('release-manifest.json')
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    nonce = os.urandom(12)
    cipher = AESGCM(hashlib.sha256(key.encode()).digest())
    encrypted = cipher.encrypt(nonce, archive.getvalue(), AAD)
    require(cipher.decrypt(nonce, encrypted, AAD) == archive.getvalue(), 'BACKUP_VERIFICATION_FAILED')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup = Path('/var/backups/xiaowa-encrypted/releases') / f'apk-domain-{stamp}.tar.gcm'
    require(backup.parent.resolve() == backup.parent, 'BACKUP_SYMLINK_REJECTED')
    with os.fdopen(os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), 'wb') as stream:
        stream.write(AAD + b'\0' + nonce + encrypted)
        stream.flush()
        os.fsync(stream.fileno())
    quarantine = ROOT / ('.frontend-apk-domain-' + stamp)
    require(not quarantine.exists() and not quarantine.is_symlink(), 'QUARANTINE_EXISTS')
    moved = False
    modified = False
    try:
        run('systemctl', 'stop', 'xiaowo-web')
        # Recheck after stopping: never replace an intervening deployment/config.
        require(all(path.read_bytes() == value for path, value in previous.items()), 'CONCURRENT_CHANGE')
        require(frontend_snapshot(FRONTEND) == (tree, tree_bytes), 'FRONTEND_CHANGED')
        modified = True
        for name, path in targets.items():
            atomic_put(path, staged[name], metadata[path])
        atomic_put(ENV, candidate, metadata[ENV])
        validation = (
            'from dotenv import dotenv_values; from xiaowo_web.settings import WebSettings; '
            's=WebSettings.from_env(dict(dotenv_values("/opt/xiaowo/.env"))); '
            'assert s.api_only and s.mobile_auth_enabled; '
            'assert s.public_origin == "https://xn--fiqy8y78zk5k.com"'
        )
        run(str(ROOT / '.venv/bin/python'), '-c', validation)
        FRONTEND.rename(quarantine)
        moved = True
        run('systemctl', 'start', 'xiaowo-web')
        require(healthy(), 'HEALTH_FAILED')
        run('nginx', '-t')
        run('systemctl', 'reload', 'nginx')
        verify_https()
        for name, path in targets.items():
            group = 'files' if name in SOURCES else 'nginx_files'
            require(digest(path) == manifest[group][name], 'DEPLOYED_HASH_MISMATCH')
        require(ENV.read_bytes() == candidate and not FRONTEND.exists(), 'FINAL_STATE_MISMATCH')
        require(frontend_snapshot(quarantine) == (tree, tree_bytes), 'QUARANTINE_CHANGED')
    except BaseException:
        # Stop new code before restoring old code/config; never mix runtimes.
        failures = []
        for command in (('systemctl', 'stop', 'xiaowo-web'),):
            try:
                run(*command)
            except Exception:
                failures.append('stop')
        if modified:
            for path, data in previous.items():
                try:
                    atomic_put(path, data, metadata[path])
                except Exception:
                    failures.append('restore_file')
        if moved:
            try:
                require(not FRONTEND.exists(), 'RESTORE_DESTINATION_OCCUPIED')
                quarantine.rename(FRONTEND)
            except Exception:
                failures.append('restore_frontend')
        for command in (('nginx', '-t'), ('systemctl', 'start', 'xiaowo-web'), ('systemctl', 'reload', 'nginx')):
            try:
                run(*command)
            except Exception:
                failures.append(command[-1])
        print(json.dumps({'result': 'rollback_failed' if failures else 'rolled_back',
                          'failures': failures, 'healthy': healthy(), 'backup': str(backup)}))
        raise
    # Commit point: all live checks passed. Cleanup failure cannot safely roll
    # back a partially deleted frontend; keep the healthy API and report its path.
    try:
        shutil.rmtree(quarantine)
    except Exception:
        print(json.dumps({'result': 'deployed_cleanup_pending', 'backup': str(backup),
                          'cleanup_path': str(quarantine), 'live': 200}))
        return 2
    print(json.dumps({'result': 'deployed', 'live': 200, 'api_only': True,
                      'backend_files': len(SOURCES), 'nginx_files': len(NGINX),
                      'removed_frontend_files': len(tree), 'removed_frontend_bytes': tree_bytes,
                      'hashes_match': True, 'backup': str(backup)}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
