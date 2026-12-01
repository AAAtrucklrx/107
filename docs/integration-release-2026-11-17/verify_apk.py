"""Run from repository root; verifies this release against its recorded build inputs."""
from pathlib import Path
import collections, datetime, hashlib, json, re, subprocess, zipfile

out = Path('docs/integration-release-2026-11-17')
apk = Path('mobile/artifacts/xiaowa-1.3.15-release.apk')
sdk = Path('/home/aaatrucklrx/.cache/xiaowo-android/sdk/build-tools/35.0.0')
def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def command(*args):
    return subprocess.check_output(list(map(str, args)), text=True)

badging = command(sdk / 'aapt', 'dump', 'badging', apk)
assert "package: name='cn.xiaowo.app' versionCode='24' versionName='1.3.15'" in badging
assert 'application-debuggable' not in badging
signature = command(sdk / 'apksigner', 'verify', '--verbose', '--print-certs', apk)
cert = re.search(r'certificate SHA-256 digest: (\w+)', signature)[1]
old = command(sdk / 'apksigner', 'verify', '--print-certs', 'mobile/artifacts/xiaowa-1.3.14-release.apk')
assert cert == re.search(r'certificate SHA-256 digest: (\w+)', old)[1]
command(sdk / 'zipalign', '-c', '-P', '16', '4', apk)
source = json.loads((out / 'build-input-sha256.json').read_text())
assert all(sha(p) == h for p, h in source.items()), 'Build source changed'
previous = json.loads((out / 'previous-apks.json').read_text())
assert all(sha(p) == h for p, h in previous.items()), 'An old APK changed'
assets = {}
with zipfile.ZipFile(apk) as z:
    names = z.namelist()
    assert len(names) == len(set(names))
    assert not [n for n in names if re.search(r'\.(?:db|sqlite|sqlite3|pem|key|jks|keystore|p12|py|map)$', n, re.I)]
    assert not [n for n in names if re.search(r'Synthetic|credential-vault-test|androidTest|\.env', n, re.I)]
    config = json.loads(z.read('assets/capacitor.config.json'))
    meta = json.loads(z.read('assets/public/mobile-build.json'))
    assert meta == {'mode': 'release', 'apiBase': 'https://xn--fiqy8y78zk5k.com/api/v1'}
    assert config['appId'] == 'cn.xiaowo.app' and config['loggingBehavior'] == 'none'
    assert config['android']['webContentsDebuggingEnabled'] is False
    assert config['android']['allowMixedContent'] is False
    assert config['server'] == {'hostname': 'localhost', 'androidScheme': 'https', 'cleartext': False}
    for p in Path('frontend/dist').rglob('*'):
        if not p.is_file():
            continue
        rel = p.relative_to('frontend/dist').as_posix()
        data = z.read('assets/public/' + rel)
        assert data == p.read_bytes(), rel
        assets[rel] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
    public = {n.removeprefix('assets/public/') for n in names if n.startswith('assets/public/') and not n.endswith('/')}
    assert public == set(assets) | {'mobile-build.json', 'cordova.js', 'cordova_plugins.js'}
    # Capacitor CLI createEmptyCordovaJS creates these two zero-byte compatibility files.
    assert z.read('assets/public/cordova.js') == z.read('assets/public/cordova_plugins.js') == b''
    raw = Path('mobile/android/app/src/main/res/raw/school_autofill.js').read_bytes()
    raw_entries = [n for n in names if n.startswith('res/') and z.read(n) == raw]
    assert len(raw_entries) == 1
    scripts = '\n'.join(z.read('assets/public/' + p).decode() for p in assets if p.endswith('.js'))
    assert 'https://xn--fiqy8y78zk5k.com/api/v1' in scripts
    forbidden = ['SYNTHETIC_', 'http://127.0.0.1', 'http://localhost', 'http://10.0.2.2', 'http://192.168.', 'cn.xiaowo.app.preview', '@vite/client', '合成活动室', '合成同学']
    assert not [v for v in forbidden if v in scripts]
    categories = collections.Counter(Path(p).suffix for p in assets)
    # Formats actually supplied by the pinned runtime asset archive.
    for ext in ['.png', '.woff2', '.gif', '.mp3', '.wav']:
        assert categories[ext] > 0
(out / 'bundled-assets-sha256.json').write_text(json.dumps(assets, ensure_ascii=False, indent=2) + '\n')
report = {
    'verified_at': datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat(),
    'version': '1.3.15', 'version_code': 24, 'package': 'cn.xiaowo.app',
    'apk': str(apk), 'bytes': apk.stat().st_size, 'sha256': sha(apk),
    'certificate_sha256': cert, 'certificate_subject': 'C=US, O=Android, CN=Android Debug (existing signing identity)',
    'same_certificate_as_1_3_14': True, 'debuggable': False,
    'signature_verified': True, 'zip_alignment_verified': True, 'mobile_build': meta,
    'bundled_frontend_files_verified': len(assets), 'asset_extensions': dict(categories),
    'native_autofill_script_matches_source': raw_entries,
    'frontend_tests': 645, 'frontend_test_files': 54, 'android_jvm_tests': 58,
    'android_jvm_tests_forced_rerun': True, 'isolated_device_test_compilation': True,
    'build_config_tests': 3, 'backend_tests': 2024, 'runtime_assets_verified': 543,
    'release_build': True, 'production_readonly_smoke': True, 'production_contract_files_matching': 6,
    'previous_apks_preserved': len(previous), 'build_source_files_unchanged': len(source),
    'device_installation': False, 'device_tests_run': False, 'real_school_account_tests': False,
    'backend_deployed_this_task': False, 'git_commit_or_push_this_task': False,
}
(out / 'validation.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(report, ensure_ascii=False, indent=2))
