"""Read-only source/patch verification; never imports the app or reads its .env."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Backend source root")
    parser.add_argument("phase", choices=("before", "after"))
    args = parser.parse_args()
    release = Path(__file__).resolve().parent
    manifest = json.loads((release / "manifest.json").read_text())
    names = {"tools/activity_tools.py", "xiaowo_web/campus/service.py"}
    if set(manifest["files"]) != names or manifest["patch"] != "activity-module.patch":
        raise SystemExit("UNEXPECTED_FILE_SCOPE")
    patch = (release / manifest["patch"]).read_bytes()
    if hashlib.sha256(patch).hexdigest() != manifest["patch_sha256"]:
        raise SystemExit("PATCH_HASH_MISMATCH")
    root = args.root.resolve(strict=True)
    results = {}
    for name in sorted(names):
        target = root / name
        if target.is_symlink() or not target.resolve(strict=True).is_relative_to(root):
            raise SystemExit("SOURCE_PATH_REJECTED: " + name)
        source = target.read_bytes()
        actual = hashlib.sha256(source).hexdigest()
        if actual != manifest["files"][name][args.phase + "_sha256"]:
            raise SystemExit("SOURCE_HASH_MISMATCH: " + name)
        compile(source, name, "exec")
        results[name] = actual
    print(json.dumps({"phase": args.phase, "status": "verified", "files": results}, sort_keys=True))


if __name__ == "__main__":
    main()
