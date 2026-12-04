#!/usr/bin/env python3
"""Package only website runtime files and the approved APK, with a hash manifest."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import tarfile
from datetime import datetime, timezone
from latest_manifest import LATEST_PATH, latest_from_resources, validate_latest


def demo_provenance(approval, catalog, asset_manifest):
    """Require current consent and one independently produced record per demo."""
    if approval.get('screenshotData') != 'fictional' or approval.get('screenshotAssetDirectory') != 'demo-v2':
        raise SystemExit('Only fictional demo-v2 screenshots are approved for publication')
    revoked = approval.get('revokedScreenshotAuthorization') or {}
    if revoked.get('assetDirectory') != 'phone' or revoked.get('publiclyApproved') is not False:
        raise SystemExit('The old personal phone screenshot authorization must remain revoked')
    items = catalog.get('items', [])
    ids = [item.get('id') for item in items]
    if len(items) < 22 or any(not isinstance(value, str) or not re.fullmatch(r'[a-z0-9][a-z0-9-]*', value) for value in ids):
        raise SystemExit('The demo catalog must contain at least 22 safe image IDs')
    if len(set(ids)) != len(ids) or approval.get('screenshotIds') != ids:
        raise SystemExit('Publication approval does not cover the demo catalog')
    images = {}
    for record in asset_manifest.get('images', []):
        name = record.get('file')
        if not isinstance(name, str) or name in images:
            raise SystemExit('Missing or duplicate asset manifest file: ' + str(name))
        if 'phone' in Path(name.replace('\\', '/')).parts:
            raise SystemExit('Revoked phone assets must not remain in the release asset manifest')
        images[name] = record
    selected = {}
    for item in items:
        name = item.get('image')
        if name != f"demo-v2/{item['id']}.webp":
            raise SystemExit('Only the approved demo-v2 image paths may be packaged')
        record = images.get(name)
        if record is None:
            raise SystemExit('Missing demo asset provenance: ' + name)
        if (record.get('kind') != 'app-ui-demo' or record.get('data') != 'fictional'
                or record.get('source') != 'isolated App fixture preview'):
            raise SystemExit('Screenshot does not have independent fictional demo provenance: ' + name)
        source = record.get('sourcePath')
        if not isinstance(source, str) or not source.strip():
            raise SystemExit('Missing raw demo source path: ' + name)
        source_path = Path(source.replace('\\', '/'))
        if (source_path.suffix.lower() not in {'.png', '.jpg', '.jpeg'} or 'phone' in source_path.parts
                or '小蛙官网真机截图_' in source):
            raise SystemExit('Demo provenance points to an invalid or revoked source: ' + name)
        if any(type(record.get(field)) is not int or record[field] <= 0 for field in ('bytes', 'width', 'height')):
            raise SystemExit('Missing or invalid demo dimensions/size: ' + name)
        if not isinstance(record.get('sha256'), str) or not re.fullmatch(r'[a-f0-9]{64}', record['sha256']):
            raise SystemExit('Missing or invalid demo hash: ' + name)
        selected[name] = record
    return selected


root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('--output', required=True, type=Path)
parser.add_argument('--nginx-config', type=Path, default=root / 'deploy/xiaowa-domain.conf')
args = parser.parse_args()
output = args.output.resolve()
resources = json.loads((root / 'content/resources.json').read_text())
approval = json.loads((root / 'content/publication.json').read_text())
catalog = json.loads((root / 'content/screenshots.json').read_text())
asset_manifest = json.loads((root / 'public/assets/manifest.json').read_text())
apk = resources['apk']
if apk.get('publiclyApproved') is not True or approval.get('approved') is not True:
    raise SystemExit('Publication approval does not cover this release')
demo_images = demo_provenance(approval, catalog, asset_manifest)
client = root / 'dist/client'
latest = latest_from_resources(apk)
if validate_latest(json.loads((client / LATEST_PATH).read_text())) != latest:
    raise SystemExit('Built latest.json does not match the approved resources; rebuild the website')
if apk['localPreview']['repositoryRelativePath'] != 'mobile/artifacts/' + latest['fileName']:
    raise SystemExit('Unexpected local APK path')
names = ['index.html','privacy.html','robots.txt','sitemap.xml', LATEST_PATH]
names += ['assets/' + name for name in ('campus-1600.webp','campus-960.webp','campus-640.webp','naiwa-idle.png','NAIWA-LICENCE.txt')]
names += ['assets/' + item['image'] for item in catalog['items']]
names += [str(path.relative_to(client)) for path in (client / 'assets').iterdir() if path.is_file() and path.suffix in {'.js', '.css'}]
names += [str(path.relative_to(client)) for path in (client / 'assets/fonts').iterdir() if path.suffix == '.woff2' or path.name in {'misans.css','LICENSE.txt'}]
files = {name: client / name for name in sorted(set(names))}
files['downloads/' + apk['fileName']] = root.parent / apk['localPreview']['repositoryRelativePath']
records = {}
for name, path in files.items():
    if path.is_symlink(): raise SystemExit('Symlinks are not release files')
    if 'phone' in Path(name).parts: raise SystemExit('Revoked phone files cannot be packaged')
    data = path.read_bytes()
    if path.suffix in {'.html', '.js', '.css', '.json'} and re.search(rb'(?<![A-Za-z0-9_-])phone(?:/|\\/)', data):
        raise SystemExit('Built website still references revoked phone images: ' + name)
    records[name] = {'bytes': len(data), 'sha256': hashlib.sha256(data).hexdigest()}
if records['downloads/' + apk['fileName']] != {'bytes': apk['bytes'], 'sha256': apk['sha256']}:
    raise SystemExit('APK bytes do not match approved version')
for record in asset_manifest['images']:
    name = 'assets/' + record['file']
    if name in records and records[name] != {'bytes': record['bytes'], 'sha256': record['sha256']}:
        raise SystemExit('Website image differs from verified asset: ' + name)
for name, record in demo_images.items():
    if records.get('assets/' + name) != {'bytes': record['bytes'], 'sha256': record['sha256']}:
        raise SystemExit('Demo image differs from its approved provenance: ' + name)
output.mkdir(parents=True, exist_ok=False)
archive = output / 'website.tar.gz'
with tarfile.open(archive, 'w:gz') as bundle:
    for name,path in files.items(): bundle.add(path, arcname=name, recursive=False)
release_id = output.name
manifest = {'release_id': release_id, 'created_at': datetime.now(timezone.utc).isoformat(), 'site': approval['websiteUrl'], 'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(), 'nginx_sha256': hashlib.sha256(args.nginx_config.read_bytes()).hexdigest(), 'files': records, 'latest': latest}
(output / 'release-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({'release_id': release_id, 'output': str(output), 'archive_sha256': manifest['archive_sha256'], 'files': len(records), 'uncompressed_bytes': sum(record['bytes'] for record in records.values())}, ensure_ascii=False))
