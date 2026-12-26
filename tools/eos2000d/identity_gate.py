#!/usr/bin/env python3
"""Exact identity gate for the EOS 2000D / Rebel T7 firmware 1.1.0 target.

The gate accepts one camera identity only:

    model 0x432, firmware 1.1.0, exact 32 MiB ROM1 SHA-256 from the manifest.

No other camera model, firmware version or ROM image is accepted. The gate
does not enable a camera build; it only qualifies the supplied ROM1 file for
the 2000D.110 skeleton.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST = ROOT / "docs/2000D-110/rom-manifest.json"

MODEL_ID = "0x432"
FIRMWARE = "1.1.0"
ROM_NAME = "ROM1.BIN"
ROM_SIZE = 33554432
ROM_SHA256 = "7c17f49c5521ffe2fa140371a1bcb6353874b94d5c2669982b86f35e639c1a12"


def validate_manifest(manifest_path: Path) -> list[str]:
    errors: list[str] = []
    try:
        manifest = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return [f"cannot read identity manifest: {exc}"]
    target = manifest.get("target") if isinstance(manifest, dict) else None
    images = manifest.get("images") if isinstance(manifest, dict) else None
    if not isinstance(target, dict) or not isinstance(images, dict):
        return ["identity manifest lacks target or images"]
    if target.get("model_id") != MODEL_ID:
        errors.append(f"manifest model_id is not {MODEL_ID}")
    if target.get("firmware") != FIRMWARE:
        errors.append(f"manifest firmware is not {FIRMWARE}")
    rom = images.get(ROM_NAME)
    if not isinstance(rom, dict):
        errors.append(f"manifest lacks {ROM_NAME}")
        return errors
    if rom.get("actual_sha256") != ROM_SHA256:
        errors.append("manifest ROM1 SHA-256 does not match the accepted 1.1.0 image")
    if rom.get("size_bytes") != ROM_SIZE:
        errors.append("manifest ROM1 size does not match the accepted 32 MiB image")
    return errors


def validate_identity(manifest_path: Path, model: str, firmware: str,
                      rom_path: Path | None) -> list[str]:
    errors = validate_manifest(manifest_path)
    if model != MODEL_ID:
        errors.append(f"refused model {model!r}; only {MODEL_ID} is accepted")
    if firmware != FIRMWARE:
        errors.append(f"refused firmware {firmware!r}; only {FIRMWARE} is accepted")
    if rom_path is None or str(rom_path) == "":
        errors.append("ROM1 path is required for the exact identity gate")
        return errors
    path = Path(rom_path)
    if not path.is_file():
        errors.append("ROM1 file does not exist")
        return errors
    data = path.read_bytes()
    if len(data) != ROM_SIZE:
        errors.append(f"ROM1 size is {len(data)}, expected {ROM_SIZE}")
    digest = hashlib.sha256(data).hexdigest()
    if digest != ROM_SHA256:
        errors.append("ROM1 SHA-256 does not match accepted firmware 1.1.0")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--firmware", required=True)
    parser.add_argument("--rom", type=Path)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args()
    errors = validate_identity(args.manifest, args.model, args.firmware, args.rom)
    if errors:
        for error in errors:
            print(f"REFUSED: {error}")
        return 1
    print("2000D.110 exact identity gate passed: model 0x432, firmware 1.1.0, ROM1 SHA-256 verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
