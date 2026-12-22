#!/usr/bin/env python3
"""Analyze structured EOS 2000D memory-validation records."""

from __future__ import annotations

import argparse
import json
from pathlib import Path


def valid_region(region) -> bool:
    """Exclusive upper bound may be exactly one past the final ARM byte."""
    return (isinstance(region, dict) and type(region.get("start")) is int and
            type(region.get("end")) is int and 0 <= region["start"] < region["end"] <= 1 << 32)


def overlaps(a: dict, b: dict) -> bool:
    return a["start"] < b["end"] and b["start"] < a["end"]


def analyze(records: list[dict], drift_limit: int = 0) -> list[str]:
    if type(drift_limit) is not int or drift_limit < 0:
        return ["invalid free-memory drift limit"]
    if not isinstance(records, list) or not records:
        return ["no memory record list supplied"]

    errors: list[str] = []
    free_values: list[int] = []
    for index, record in enumerate(records):
        prefix = f"record {index}"
        if not isinstance(record, dict) or not any(
                key in record for key in ("ml_region", "free_memory", "canary_ok")):
            errors.append(f"{prefix}: missing memory observations")
            continue
        if "ml_region" in record or "canon_regions" in record:
            ml = record.get("ml_region")
            regions = record.get("canon_regions")
            if not valid_region(ml):
                errors.append(f"{prefix}: invalid ML region")
            if not isinstance(regions, list) or not regions:
                errors.append(f"{prefix}: missing Canon regions")
            else:
                for region in regions:
                    if not valid_region(region):
                        errors.append(f"{prefix}: invalid Canon region")
                    elif valid_region(ml) and overlaps(ml, region):
                        errors.append(
                            f"{prefix}: ML region overlaps Canon region {region.get('name')!r}"
                        )

        if "canary_ok" in record and record["canary_ok"] is not True:
            errors.append(f"{prefix}: canary failure or invalid flag")
        if "free_memory" in record:
            value = record["free_memory"]
            if type(value) is int and 0 <= value <= 1 << 32:
                free_values.append(value)
            else:
                errors.append(f"{prefix}: invalid free-memory value")

    if len(free_values) >= 2:
        drift = max(free_values) - min(free_values)
        if drift > drift_limit:
            errors.append(f"free-memory drift {drift} exceeds limit {drift_limit}")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--drift-limit", type=int, default=0)
    args = parser.parse_args()

    try:
        records = json.loads(args.input.read_text(encoding="utf-8"))
    except (ValueError, OSError) as error:
        parser.error(str(error))
    errors = analyze(records, args.drift_limit)
    if errors:
        for error in errors:
            print(f"ERROR: {error}")
        return 1
    print("supplied memory checks passed (coverage of all Canon regions is unverified)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
