import hashlib
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/restore_runtime_assets.py'


def fixture(tmp_path, name='frontend/public/naiwa/test.png', symlink=False):
    archive = tmp_path / 'assets.tar.gz'
    with tarfile.open(archive, 'w:gz') as bundle:
        entry = tarfile.TarInfo(name)
        if symlink:
            entry.type = tarfile.SYMTYPE
            entry.linkname = '/tmp/outside'
            bundle.addfile(entry)
        else:
            entry.size = 5
            bundle.addfile(entry, io.BytesIO(b'hello'))
    manifest = tmp_path / 'manifest.json'
    manifest.write_text(json.dumps({
        'archive_sha256': hashlib.sha256(archive.read_bytes()).hexdigest(),
        'files': [{'path': name, 'size': 5,
                   'sha256': hashlib.sha256(b'hello').hexdigest()}],
    }))
    root = tmp_path / 'checkout'
    root.mkdir()
    return archive, manifest, root


def run(archive, manifest, root, *args):
    return subprocess.run([sys.executable, str(SCRIPT), str(archive),
                           '--manifest', str(manifest), '--root', str(root), *args],
                          capture_output=True, text=True)


def test_restore_and_repeat_preserve_verified_files(tmp_path):
    archive, manifest, root = fixture(tmp_path)
    result = run(archive, manifest, root)
    assert result.returncode == 0, result.stderr
    target = root / 'frontend/public/naiwa/test.png'
    assert target.read_bytes() == b'hello'
    assert run(archive, manifest, root).returncode == 0


def test_corrupt_archive_writes_nothing(tmp_path):
    archive, manifest, root = fixture(tmp_path)
    archive.write_bytes(archive.read_bytes() + b'changed')
    result = run(archive, manifest, root)
    assert result.returncode != 0
    assert 'SHA-256' in result.stderr
    assert list(root.iterdir()) == []


def test_modified_existing_asset_is_not_overwritten(tmp_path):
    archive, manifest, root = fixture(tmp_path)
    target = root / 'frontend/public/naiwa/test.png'
    target.parent.mkdir(parents=True)
    target.write_bytes(b'local edit')
    result = run(archive, manifest, root)
    assert result.returncode != 0
    assert 'existing' in result.stderr
    assert target.read_bytes() == b'local edit'


def test_tar_traversal_is_rejected(tmp_path):
    archive, manifest, root = fixture(tmp_path, '../escape.png')
    result = run(archive, manifest, root)
    assert result.returncode != 0
    assert 'path' in result.stderr
    assert not (tmp_path / 'escape.png').exists()


def test_symlinks_are_rejected(tmp_path):
    archive, manifest, root = fixture(tmp_path, symlink=True)
    result = run(archive, manifest, root)
    assert result.returncode != 0
    assert 'regular' in result.stderr
    assert list(root.iterdir()) == []


def test_file_hash_mismatch_writes_nothing(tmp_path):
    archive, manifest, root = fixture(tmp_path)
    content = json.loads(manifest.read_text())
    content['files'][0]['sha256'] = '0' * 64
    manifest.write_text(json.dumps(content))
    result = run(archive, manifest, root)
    assert result.returncode != 0
    assert 'SHA-256' in result.stderr
    assert list(root.iterdir()) == []
