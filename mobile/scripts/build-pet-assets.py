#!/usr/bin/env python3
"""Verify or copy the offline pet collection pinned by the checked-in manifest."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile

PUBLIC = Path(__file__).resolve().parents[2] / 'frontend/public/naiwa'
MANIFEST = 'asset-manifest.json'
MEDIA = {'.png', '.webp', '.mp3', '.wav', '.ogg', '.gif', '.jpg', '.jpeg'}


def check(path, row):
    if not path.is_file():
        raise ValueError(f'Missing asset: {path}')
    with path.open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    if digest != row['outputSha256'] or path.stat().st_size != row['bytes']:
        raise ValueError(f'Asset bytes or SHA-256 differ: {path}')


def inventory(folder):
    return {p.relative_to(folder).as_posix() for p in folder.rglob('*')
            if p.is_file() and (p.suffix in MEDIA or p.name == 'metadata.json')}


def verify(folder, manifest):
    rows = [*manifest['frames'], manifest['metadata'], *manifest['images'], *manifest['audio']]
    expected = {row['output'] for row in rows}
    if len(expected) != len(rows):
        raise ValueError('Duplicate asset path in manifest')
    if len(manifest['frames']) != 449 or any(
        not row['byteIdentical'] or row['sourceSha256'] != row['outputSha256']
        for row in manifest['frames']
    ):
        raise ValueError('The 449 classic frames must match their original bytes')
    audio = manifest['audio']
    if manifest['audioBytes'] != sum(row['bytes'] for row in audio):
        raise ValueError('Audio byte total differs from the manifest')
    if len({row['outputSha256'] for row in audio}) != len(audio):
        raise ValueError('Duplicate audio content in manifest')
    for row in rows:
        check(folder / row['output'], row)
    for notice in manifest['notices']:
        check(folder / notice['output'], notice)
    unexpected = inventory(folder) - expected
    if unexpected:
        raise ValueError(f'Unlisted assets: {sorted(unexpected)}')


def rebuild(source, output, manifest):
    """Accept a restored collection or the original frog/ + audio/ preview layout."""
    if source == output or source in output.parents or output in source.parents:
        raise ValueError('Source and output directories must not contain each other')
    rows = [*manifest['frames'], manifest['metadata'], *manifest['images'], *manifest['audio']]
    unknown = inventory(output) - {row['output'] for row in rows}
    if unknown:
        raise ValueError(f'Existing output has unlisted assets: {sorted(unknown)}')
    with tempfile.TemporaryDirectory(prefix='xiaowa-pet-') as temporary:
        staging = Path(temporary)
        for row in rows:
            name = row['output']
            candidate = source / name
            if not candidate.exists() and row['byteIdentical']:
                candidate = source / row['source']
            if not candidate.exists() and not name.startswith('frog/'):
                # Older preview collections lack the added voices and artwork.
                # Use the verified local bundle for those missing assets.
                candidate = PUBLIC / name
            check(candidate, row)
            target = staging / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(candidate, target)
        for notice in PUBLIC.iterdir():
            if notice.suffix in {'.md', '.txt'} or notice.name == MANIFEST:
                shutil.copyfile(notice, staging / notice.name)
        verify(staging, manifest)
        shutil.copytree(staging, output, dirs_exist_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='Offline asset collection')
    parser.add_argument('--output', type=Path, default=PUBLIC)
    parser.add_argument('--verify-only', action='store_true')
    args = parser.parse_args()
    if not args.verify_only and args.source is None:
        parser.error('--source is required unless --verify-only is used')
    output = args.output.resolve()
    manifest = json.loads((PUBLIC / MANIFEST).read_text(encoding='utf-8'))
    try:
        if not args.verify_only:
            rebuild(args.source.resolve(), output, manifest)
        if (output / MANIFEST).read_bytes() != (PUBLIC / MANIFEST).read_bytes():
            raise ValueError('Output manifest differs from the checked-in manifest')
        verify(output, manifest)
    except (ValueError, OSError) as exc:
        parser.exit(1, f'Pet asset verification failed: {exc}\n')
    print(f"Verified {len(manifest['frames'])} original PNG frames, metadata, "
          f"{len(manifest['images'])} WebP images and {len(manifest['audio'])} sounds.")


if __name__ == '__main__':
    main()
