#!/usr/bin/env python3
"""Copy original Naiwa frames/audio without re-encoding and verify every byte.

Only frog/, audio/, and asset-manifest.json are replaced. Source assets and any
licensing notices next to the output are never modified. No image dependency is
required; PNG dimensions are read from the original IHDR header.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import tempfile
import time


AUDIO_NAMES = (
    "frog-original-laugh.wav",
    "frog-andi.mp3",
    "frog-hello.mp3",
    "frog-gajiaosai.mp3",
    "frog-gagadilashui.mp3",
)
AUDIO_SOURCE_NAMES = {"frog-andi.mp3": "egg-andi.mp3"}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def copy_exact(source: Path, destination: Path, relative_name: str) -> dict:
    original = source.read_bytes()
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(original)
    if destination.read_bytes() != original:
        raise RuntimeError(f"Copied asset differs: {relative_name}")
    record = {
        "source": relative_name,
        "output": relative_name,
        "sourceSha256": digest(original),
        "outputSha256": digest(original),
        "bytes": len(original),
        "byteIdentical": True,
    }
    if source.suffix.lower() == ".png":
        if original[:8] != b"\x89PNG\r\n\x1a\n" or original[12:16] != b"IHDR":
            raise RuntimeError(f"Invalid PNG header: {relative_name}")
        record["width"], record["height"] = struct.unpack(">II", original[16:24])
    return record


def verify_output(output: Path, manifest: dict) -> None:
    records = [*manifest["frames"], manifest["metadata"], *manifest["audio"]]
    for record in records:
        file = output / record["output"]
        if digest(file.read_bytes()) != record["outputSha256"]:
            raise RuntimeError(f"Bundled asset hash differs: {record['output']}")
    expected = {record["output"] for record in records}
    actual = {
        file.relative_to(output).as_posix()
        for folder in (output / "frog", output / "audio")
        for file in folder.rglob("*")
        if file.is_file()
    }
    if expected != actual:
        raise RuntimeError("Bundled frame/audio inventory does not match the manifest.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, help="Asset folder containing frog/ and audio/")
    parser.add_argument("--output", type=Path, default=Path(__file__).resolve().parents[2] / "frontend/public/naiwa")
    parser.add_argument("--verify-only", action="store_true", help="Check bundled asset hashes without the source collection")
    arguments = parser.parse_args()
    output = arguments.output.resolve()
    if arguments.verify_only:
        manifest = json.loads((output / "asset-manifest.json").read_text(encoding="utf-8"))
        verify_output(output, manifest)
        print(f"Verified {manifest['frameCount']} original PNG frames, metadata, and {len(manifest['audio'])} original audio files.")
        return
    if arguments.source is None:
        parser.error("--source is required unless --verify-only is used.")
    source = arguments.source.resolve()
    if source == output or source in output.parents or output in source.parents:
        parser.error("Source and output directories must not contain each other.")
    frames = sorted((source / "frog").rglob("*.png"))
    if not frames:
        parser.error("No source frog PNG frames found.")
    start = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="xiaowa-original-pet-") as temporary:
        staging = Path(temporary)
        copied = [copy_exact(frame, staging / frame.relative_to(source), frame.relative_to(source).as_posix()) for frame in frames]
        metadata = copy_exact(source / "frog/metadata.json", staging / "frog/metadata.json", "frog/metadata.json")
        audio = []
        for name in AUDIO_NAMES:
            source_name = AUDIO_SOURCE_NAMES.get(name, name)
            record = copy_exact(source / "audio" / source_name, staging / "audio" / name, f"audio/{name}")
            record["source"] = f"audio/{source_name}"
            audio.append(record)
        # Refuse publication if the source collection changed during the build.
        for record in [*copied, metadata, *audio]:
            if digest((source / record["source"]).read_bytes()) != record["sourceSha256"]:
                raise RuntimeError(f"Source changed during build: {record['source']}")
        manifest = {
            "version": 1,
            "format": "original-png",
            "verification": "Every copied file matches its original bytes and SHA-256; no image/audio re-encoding, frame removal, or resolution change.",
            "frameCount": len(copied),
            "frameBytes": sum(record["bytes"] for record in copied),
            "audioBytes": sum(record["bytes"] for record in audio),
            "metadata": metadata,
            "frames": copied,
            "audio": audio,
        }
        verify_output(staging, manifest)
        output.mkdir(parents=True, exist_ok=True)
        for name in ("frog", "audio"):
            destination = output / name
            if destination.exists():
                shutil.rmtree(destination)
            shutil.copytree(staging / name, destination)
        (output / "asset-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        verify_output(output, manifest)
    print(json.dumps({"frames": len(copied), "frameBytes": manifest["frameBytes"], "audioBytes": manifest["audioBytes"], "elapsedSeconds": round(time.monotonic() - start, 2), "byteIdentical": True}, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
