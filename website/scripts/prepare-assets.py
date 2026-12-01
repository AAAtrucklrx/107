#!/usr/bin/env python3
"""Prepare external website media without retouching or generating image content.

Requires Pillow. Images stay ignored by Git according to the repository policy.
The background is resized in full, with no crop, recoloring, or character changes.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
from pathlib import Path

from PIL import Image, ImageOps


WEBSITE = Path(__file__).resolve().parents[1]
DEFAULT_SOURCE = WEBSITE.parents[1] / "调研" / "小蛙官网视觉迭代_20261118"


def copy_unchanged(source: Path, target: Path, output: Path) -> dict:
    """Keep font binaries, CSS, notices, and the original mascot byte-identical."""
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    payload = target.read_bytes()
    assert payload == source.read_bytes(), f"Copy differed from source: {source.name}"
    return {
        "file": target.relative_to(output).as_posix(),
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "transform": "byte-identical copy",
    }


def prepare_fonts(frontend: Path, output: Path) -> tuple[list[dict], list[dict]]:
    source = frontend / "src/appearance/fonts"
    css = (source / "misans.css").read_text(encoding="utf-8")
    references = re.findall(r'url\(["\']?\./([^"\')]+)["\']?\)', css)
    fonts = sorted(source.glob("*.woff2"))
    if set(references) != {font.name for font in fonts}:
        raise ValueError("Restore all existing MiSans WOFF2 subsets referenced by misans.css first.")
    font_entries = [copy_unchanged(font, output / "fonts" / font.name, output) for font in fonts]
    accompanying = [copy_unchanged(source / name, output / "fonts" / name, output)
                    for name in ("misans.css", "LICENSE.txt", "README.md")]
    return font_entries, accompanying


def optimize(source: Path, target: Path, width: int, *, quality: int) -> dict:
    with Image.open(source) as opened:
        picture = ImageOps.exif_transpose(opened).convert("RGB")
        original_size = picture.size
        height = round(picture.height * width / picture.width)
        picture = picture.resize((width, height), Image.Resampling.LANCZOS)
        picture.save(target, "WEBP", quality=quality, method=6, exact=True)
    payload = target.read_bytes()
    return {
        "file": target.name,
        "width": width,
        "height": height,
        "bytes": len(payload),
        "sha256": hashlib.sha256(payload).hexdigest(),
        "source_size": list(original_size),
        "transform": "full-frame resize and WebP compression; no crop or retouch",
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--output-dir", type=Path, default=WEBSITE / "public" / "assets")
    parser.add_argument("--frontend-dir", type=Path, default=WEBSITE.parent / "frontend",
                        help="Existing App frontend with its external runtime assets restored.")
    options = parser.parse_args()
    output = options.output_dir
    output.mkdir(parents=True, exist_ok=True)
    entries = []
    background = options.source_dir / "user-campus-background-original.png"
    for width in (1600, 960, 640):
        entry = optimize(background, output / f"campus-{width}.webp", width, quality=83)
        entry["provenance"] = "User-provided original campus image, 1448 x 1086."
        entries.append(entry)

    service = options.source_dir / "phone-services-clean-candidate.png"
    entry = optimize(service, output / "app-services.webp", 780, quality=90)
    entry["provenance"] = "Real Android App 1.3.15 screenshot captured on 2026-11-18; public services only."
    entry["data"] = "No visible personal identity, grades, account details, or school credentials."
    entries.append(entry)

    for name in ("academic", "schedule", "chat"):
        original = output / f"app-{name}-demo.png"
        if original.is_file():
            entry = optimize(original, output / f"app-{name}-demo.webp", 780, quality=90)
            entry["provenance"] = "Current unmodified App React frontend, local browser render with intercepted synthetic API data."
            entry["data"] = ("Synthetic interface demonstration only; no live AI answer, fabricated opening hours, or official source claims."
                             if name == "chat" else "All academic identity, grades, and scheduling data are synthetic; in-screen demonstration label.")
            entries.append(entry)

    mascot_source = options.frontend_dir / "public/naiwa/frog/idle.png"
    mascot = copy_unchanged(mascot_source, output / "naiwa-idle.png", output)
    with Image.open(mascot_source) as original:
        mascot.update(width=original.width, height=original.height)
    mascot["provenance"] = "Existing frontend/public/naiwa/frog/idle.png; yugh6 (握石竹) / Naiwa."
    entries.append(mascot)
    fonts, accompanying = prepare_fonts(options.frontend_dir, output)
    accompanying.append(copy_unchanged(options.frontend_dir / "public/naiwa/NAIWA-LICENCE.txt",
                                     output / "NAIWA-LICENCE.txt", output))

    (output / "manifest.json").write_text(json.dumps({
        "prepared_on": "2026-11-18",
        "external_runtime_assets": True,
        "images": entries,
        "fonts": fonts,
        "accompanying_files": accompanying,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(output), "images": entries,
                      "font_subsets": len(fonts), "font_bytes": sum(font["bytes"] for font in fonts),
                      "accompanying_files": [item["file"] for item in accompanying]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
