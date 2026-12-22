"""Counterfactual heap budget for the 1.1.0 startup snapshots.

Use verified controls and frame runs. Never change allocator state, accept a
hardware address or infer a reservation from a successful capacity test.
"""
import argparse
import json
from pathlib import Path
from . import heap_lifetime as heap
from .qemu_reset_report import check_pair, require
from .qemu_lab import check_result


def project(snapshot, size):
    checked = heap.verify(snapshot)
    require(type(size) is int and 0 <= size <= heap.LAST-heap.FIRST and size % 4 == 0,
            "invalid tail budget")
    # Move the model sentinel down as well. Do not count a partial header
    # as a usable free block or compact any observed live allocations.
    fence = heap.LAST-size
    free = []
    for addr, _, _, raw in snapshot["rings"][1][1:-1]:
        retained = min(raw & ~1, fence-addr)
        if retained >= 12:
            free.append(retained)
    overlaps = sum(addr + (raw & ~1) > fence for addr, _, _, raw in snapshot["rings"][0][1:])
    return dict(pc=checked["pc"], overlaps=overlaps, original_free=checked["free_bytes"],
                remaining=sum(free), largest=max(free, default=0), reserved_for_ml=False)


def summarize(records, sizes):
    rows = []
    for size in sizes:
        samples = [project(r, size) for r in records]
        require(samples, "missing heap samples")
        rows.append(dict(tail=size, samples=len(samples),
                         conflicting_samples=sum(s["overlaps"] > 0 for s in samples),
                         minimum_free=min(s["remaining"] for s in samples),
                         smallest_largest_block=min(s["largest"] for s in samples),
                         reserved_for_ml=False))
    return rows


def budget(root, digest):
    check_pair(root/"frame", lab_hash=digest, lab_case="frame")
    snapshots, stamps = [], set()
    for i in (1, 2):
        paths = [root/case/f"reset-window-{i}" for case in ("control", "frame")]
        control, diagnostic = [json.loads((p/"result.json").read_text()) for p in paths]
        check_result(control, None, False)
        heap.compare_control(control, diagnostic)
        for p in paths:
            with (p/"flashif.jsonl").open() as stream:
                stamp = json.loads(stream.readline())["time_monotonic_ns"]
            require(type(stamp) is int and stamp > 0 and stamp not in stamps, "duplicate trace")
            stamps.add(stamp)
        snapshots.extend(control["heap_lifetime"])
        snapshots.extend(diagnostic["heap_lifetime"])
    return summarize(snapshots, [k*1024 for k in (0, 128, 256, 512, 1024, 1536, 2048)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="output of --startup-frame --trace")
    parser.add_argument("--digest", required=True, help="SHA-256 of independently built frame image")
    args = parser.parse_args()
    print(json.dumps(budget(args.root, args.digest), indent=2))
