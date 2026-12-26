"""Read-only Canon 2000D.110 heap accounting for the optional frame experiment.

See docs/2000D-110/startup-frame.md. Read link/size triples only. No allocated
payload, address outside the observed heap, or candidate write is requested.
"""
import struct

BASE, END = 0x2d0000, 0xd00000
FIRST, LAST = BASE + 0x58, END - 12
CANDIDATE = 0xc80000
STOPS = (0xfe0c1b80, 0xfe174bc8, 0xfe2aa948, 0xfe0d3d98)
LIMIT = 16384


def require(test, message):
    if not test:
        raise ValueError(message)


def capture(read, pc):
    """Traverse both rings with the guest halted, bounded before each read."""
    require(pc in STOPS, "unrecognized heap stop")
    return dict(pc=pc, **read_rings(read))


def read_rings(read):
    """Read the heap independently of the frame experiment's stop sequence."""

    def words(address, n):
        raw = read(address, n * 4)
        require(len(raw) == n * 4, "truncated heap read")
        return struct.unpack(f"<{n}I", raw)

    require(words(0x35858, 1) == (BASE,), "unexpected heap pointer")
    size, remaining = words(BASE + 0x1c, 2)
    require(size == END - BASE, "unexpected heap extent")
    seen, lists = set(), []
    for head in (BASE, BASE + 12):
        prev, nxt, flag = words(head, 3)
        ring = [[head, prev, nxt, flag]]
        while nxt != head:
            require(FIRST <= nxt <= LAST and nxt % 4 == 0 and nxt not in seen
                    and len(seen) < LIMIT, "invalid heap link or cycle")
            seen.add(nxt)
            item = [nxt, *words(nxt, 3)]
            ring.append(item)
            nxt = item[2]
        lists.append(ring)
    snapshot = dict(capacity=size, remaining=remaining, rings=lists)
    verify_rings(snapshot)
    return snapshot


def verify(snapshot):
    """Both linked lists must independently reconcile with all extent boundaries."""
    require(isinstance(snapshot, dict) and snapshot.get("pc") in STOPS and
            type(snapshot.get("pc")) is int, "invalid heap observation")
    return dict(pc=hex(snapshot["pc"]), **verify_rings(snapshot))


def verify_rings(snapshot):
    require(isinstance(snapshot, dict) and type(snapshot.get("remaining")) is int
            and type(snapshot.get("capacity")) is int and snapshot["capacity"] == END-BASE,
            "invalid heap observation")
    rings = snapshot.get("rings")
    require(isinstance(rings, list) and len(rings) == 2, "missing heap rings")
    spans = []
    free_bytes = 0
    for idx, ring in enumerate(rings):
        require(isinstance(ring, list) and 1 <= len(ring) <= LIMIT+1 and
                all(isinstance(n, list) and len(n) == 4 and
                    all(type(x) is int and 0 <= x < 2**32 for x in n) for n in ring),
                "malformed heap ring")
        require(ring[0][0] == BASE + idx * 12 and ring[0][3] == 0, "wrong heap list head")
        for i, (address, prev, nxt, raw) in enumerate(ring):
            require(prev == ring[i-1][0] and nxt == ring[(i+1) % len(ring)][0],
                    "broken heap links")
            if not i:
                continue
            if address == LAST:
                require(idx == 1 and i == len(ring)-1 and raw == 1, "bad heap sentinel")
                continue
            size = raw & ~1
            require(FIRST <= address < LAST and address % 4 == 0 and size >= 12 and
                    size % 4 == 0 and address + size <= LAST, "invalid heap block")
            if idx:
                free_bytes += size
            spans.append((address, address+size, idx))
    require(rings[1][-1][0] == LAST and len(spans) < LIMIT and
            free_bytes == snapshot["remaining"], "heap sentinel or free count mismatch")
    cursor, owner = FIRST, None
    for start, end, free in sorted(spans):
        require(start == cursor, "gap or overlap in Canon heap")
        if start <= CANDIDATE < end:
            owner = "free list" if free else "allocated list"
        cursor = end
    require(cursor == LAST and owner is not None, "incomplete heap coverage")
    return dict(allocated=len(rings[0])-1,
                free_blocks=len(rings[1])-2, free_bytes=free_bytes,
                candidate=owner, reserved_for_ml=False)


def check_lifetime(result):
    records = result.get("heap_lifetime")
    require(isinstance(records, list) and len(records) == len(STOPS), "missing heap observations")
    summaries = [verify(r) for r in records]
    expected = [f"0x{pc:08X}" for pc in STOPS]
    require([s["pc"] for s in result["stages"] if s["pc"] in expected] == expected and
            [r["pc"] for r in records] == list(STOPS), "wrong heap stop sequence")
    require(summaries[0]["free_bytes"] == LAST - FIRST and summaries[0]["free_blocks"] == 1
            and all(s["allocated"] > 0 for s in summaries[1:]), "missing heap use")
    return summaries


def compare_control(control, diagnostic):
    """Compare only invariants. Task timing can change later allocation order."""
    observed = diagnostic["lab"]["frame"]
    require("lab" not in control and "-device" not in control["command"] and
            control["repeat"] == diagnostic["repeat"] and
            control["control_frame"] == {k: observed[k] for k in ("before", "reuse")},
            "inconsistent control stack or device")
    check_lifetime(control)
    check_lifetime(diagnostic)
    require(control["heap_lifetime"][0] == diagnostic["heap_lifetime"][0],
            "initial heap differs from the passive control")


def backing(start, end):
    """Normalize only the two ranges backed by the opt-in 512 MiB model."""
    require(type(start) is int and type(end) is int and start < end, "invalid range")
    for base in (0, 0x40000000):
        if base <= start < end <= base+0x20000000:
            return start-base, end-base
    raise ValueError("not wholly inside one experimental RAM mapping")


def conflicts(start, end, pools, tasks):
    """Conservative exclusions over all observed lifetimes. Never grant a region."""
    left, right = backing(start, end)
    found = set()

    def exclude(a, b, label):
        lo, hi = backing(a, b)
        if left < hi and lo < right:
            found.add(label)

    exclude(0, 0x84d24, "low startup region including vectors, stack, copy and BSS")
    exclude(0x100000, 0x102980, "relocated reset code")
    exclude(BASE, END, "Canon heap including free list")
    exclude(0x5ffe0000, 0x5fffff80, "LV_WORK range")
    for entries in pools.values():
        for addr, size, _ in entries:
            exclude(addr, addr+size, "Canon resource pool")
    for event in tasks:
        if event["operation"] == "created-tcb":
            t = event["created"]
            stack, tcb = int(t["stack_base"], 16), int(t["pointer"], 16)
            exclude(stack, stack+t["stack_size"], "observed task stack")
            exclude(tcb, tcb+0x54, "observed task record")
    return dict(conflicts=sorted(found), reserved_for_ml=False)


def main():
    import argparse
    import json
    from pathlib import Path
    from .qemu_reset_report import POOL_LISTS, check_pair
    from .qemu_task_report import parse_events

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pair", type=Path, help="private frame/ subdirectory from --trace")
    parser.add_argument("--digest", required=True, help="independently built frame image SHA-256")
    parser.add_argument("--start", type=lambda v: int(v, 0), required=True)
    parser.add_argument("--end", type=lambda v: int(v, 0), required=True, help="exclusive")
    args = parser.parse_args()
    backing(args.start, args.end)
    runs = check_pair(args.pair, lab_hash=args.digest, lab_case="frame")
    for i, run in enumerate(runs, 1):
        path = args.pair / f"reset-window-{i}" / "tasks.jsonl"
        run.update(conflicts(args.start, args.end, POOL_LISTS, parse_events(path.read_text())))
    print(json.dumps(runs, indent=2))


if __name__ == "__main__":
    main()
