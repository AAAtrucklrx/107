#!/usr/bin/env python3
"""Restore the separately delivered runtime assets after verifying the manifest."""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
import tarfile

ROOT = Path(__file__).resolve().parents[1]
ASSET_ROOTS = (
    'frontend/src/appearance/assets/', 'frontend/src/mascot/assets/',
    'frontend/public/naiwa/', 'frontend/src/appearance/fonts/',
)
NATIVE_PORTRAIT = 'mobile/android/app/src/main/res/drawable-nodpi/naiwa_portrait.webp'


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def restore(archive, manifest_path, root):
    manifest = json.loads(manifest_path.read_text())
    if sha256(archive) != manifest['archive_sha256']:
        raise ValueError('archive SHA-256 mismatch')
    root = root.resolve()
    expected = {item['path']: item for item in manifest['files']}
    if len(expected) != len(manifest['files']):
        raise ValueError('duplicate manifest path')
    pending = []
    with tarfile.open(archive, 'r:gz') as bundle:
        members = bundle.getmembers()
        if len(members) != len(expected) or {m.name for m in members} != set(expected):
            raise ValueError('archive path list differs from manifest')
        for member in members:
            name = member.name
            path = PurePosixPath(name)
            if (path.is_absolute() or '..' in path.parts or str(path) != name
                    or not (name.startswith(ASSET_ROOTS) or name == NATIVE_PORTRAIT)):
                raise ValueError(f'unsafe asset path: {name}')
            if not member.isfile():
                raise ValueError(f'asset must be a regular file: {name}')
            item = expected[name]
            if member.size != item['size']:
                raise ValueError(f'asset size mismatch: {name}')
            payload = bundle.extractfile(member).read()
            if hashlib.sha256(payload).hexdigest() != item['sha256']:
                raise ValueError(f'asset SHA-256 mismatch: {name}')
            target = root / name
            if any(p.is_symlink() for p in (target, *target.parents) if p != root.parent):
                raise ValueError(f'symlink in destination path: {name}')
            if target.exists():
                if not target.is_file() or sha256(target) != item['sha256']:
                    raise ValueError(f'existing asset differs; preserve or move it first: {name}')
            else:
                pending.append((target, payload))
    # Validate the entire bundle and all existing files before writing anything.
    for target, payload in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as stream:
            stream.write(payload)
    return len(expected), len(pending)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    parser.add_argument('--root', type=Path, default=ROOT)
    parser.add_argument('--manifest', type=Path,
                        default=ROOT / 'docs/assets/runtime-assets-20261204-r2.json')
    args = parser.parse_args()
    try:
        total, written = restore(args.archive, args.manifest, args.root)
    except (OSError, ValueError, KeyError, tarfile.TarError) as exc:
        print(f'Asset restore failed: {exc}', file=sys.stderr)
        return 1
    print(f'Verified {total} assets; restored {written} files.')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
