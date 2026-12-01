#!/usr/bin/env python3
"""Encode newly captured synthetic App UI screenshots without changing their content."""
import argparse
import hashlib
import json
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--source', type=Path, required=True)
args = parser.parse_args()
source = args.source.resolve()
catalog = json.loads((ROOT / 'content/screenshots.json').read_text())
publication = json.loads((ROOT / 'content/publication.json').read_text())
assert publication['screenshotData'] == 'fictional'
assert publication['screenshotAssetDirectory'] == 'demo-v2'
assets = ROOT / 'public/assets'
manifest_path = assets / 'manifest.json'
manifest = json.loads(manifest_path.read_text())
assert not any(i['file'].startswith('phone/') for i in manifest['images'])
rows = []
for item in catalog['items']:
    assert item['image'] == f"demo-v2/{item['id']}.webp"
    raw = source / f"{item['id']}.jpg"
    if not raw.is_file():
        raise SystemExit(f'Missing reviewed screenshot: {raw}')
    with Image.open(raw) as image:
        if image.format != 'JPEG' or image.width < 380 or image.height < 800:
            raise SystemExit(f'Unexpected screenshot format/size: {raw}')
        dest = assets / item['image']
        dest.parent.mkdir(parents=True, exist_ok=True)
        image.save(dest, 'WEBP', quality=92, method=6)
        rows.append({
            'file': item['image'], 'kind': 'app-ui-demo', 'data': 'fictional',
            'source': 'isolated App fixture preview', 'sourcePath': str(raw),
            'source_sha256': hashlib.sha256(raw.read_bytes()).hexdigest(),
            'source_bytes': raw.stat().st_size, 'width': image.width, 'height': image.height,
            'sha256': hashlib.sha256(dest.read_bytes()).hexdigest(), 'bytes': dest.stat().st_size,
            'prepared_on': '2026-11-18',
            'provenance': 'Current App frontend rendered locally with independently invented fixtures; captured through Codex browser UI.',
            'transform': 'JPEG to WebP encoding only; no resize, pixel retouch, redrawing, or personal screenshot reuse.',
            'authorization': {'local_preview': True, 'public_release': True,
                'scope': 'User requested replacement of personal website data with fictional demonstrations.'}
        })
manifest['images'] = [i for i in manifest['images'] if not i['file'].startswith('demo-v2/')] + rows
manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
report = {'prepared_on': '2026-11-18', 'personal_data': False, 'items': rows,
    'fixture_sha256': hashlib.sha256((ROOT / 'demo-preview/fixtures.mjs').read_bytes()).hexdigest()}
(source / 'capture-manifest.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
print(json.dumps({'encoded': len(rows), 'total_bytes': sum(i['bytes'] for i in rows)}, ensure_ascii=False))
