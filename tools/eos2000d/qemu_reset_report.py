"""Check paired private 2000D.110 reset-window observations.

The default path rejects instrumented runs. The separate lab runner binds
an exact test-image digest and requires additional dispatch evidence.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import struct

from .qemu_flash_trace import check_mmio_coverage
from .qemu_probe import RESET_STOPS
from .qemu_smoke import STARTUP_110_PCS, check_startup_report
from .qemu_task_report import extract_assertion, parse_events, parse_mmio


# All 110 addresses and hashes below are scoped to the canonical image in
# docs/2000D-110/rom-manifest.json. See reset-window.md for derivation.
RESET_COPY = dict(address=0xFFFF0000, offset=0x10000, size=0x10000,
                  sha256="fe1d9979770a500604ad71b60cf8190adb8364be339b743657f5ddad5694d433")
GPIO_COPY = dict(address=0x100000, offset=0x110CC, size=0x2980,
                 sha256="1f7a1e43f0dc5e24f9d5dfd61aa6328f3c3fdf14fa629b6934c3a7c970776898")
HEAP = (0x2D0000, 0xD00000)
POOL_LISTS = {
    "0x18": [[0x48200000 + i * 0x2A00000, 0x2A00000, 0] for i in range(5)],
    "0x20": [[0x5E9E3600, 0x7A8A00, 3], [0x42100000, 0x2F00000, 3]],
    "0x28": [[0x41110000, 0x200000, 5]],
    "0x30": [[0x5891CA00, 0x2DC6C00, 7]],
    "0x38": [[0x5B6E3600, 0x3300000, 9]],
    "0x40": [[0x55400000, 0x2A00000, 11], [0x45800000, 0x2A00000, 11]],
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


# R0 at the instruction boundary, in execution order. The last value
# survives the write, it is not an independent readback. See startup-frame.md.
CONTROL_STOPS = (
    (0xFFFF0B30, 0x00002078), (0xFFFF0B50, 0xC000307D),
    (0xFFFF00D0, 0xC000307C), (0xFFFF00D4, 0xC004307C),
    (0xFFFF00E4, 0xC004307C), (0xFFFF00E8, 0xC005307C),
    (0xFFFF0114, 0xC005307C), (0xFFFF0118, 0xC005107C),
    (0xFFFF011C, 0xC005107C),
)


def check_controls(stages):
    pcs = [f"0x{pc:08X}" for pc, _ in CONTROL_STOPS]
    require([s["pc"] for s in stages if s["pc"] in pcs] == pcs,
            "missing, repeated or reordered control stop")
    for s, (pc, value) in zip(stages[2:], CONTROL_STOPS):
        regs = s.get("registers")
        require(s["pc"] == f"0x{pc:08X}" and isinstance(regs, str) and
                re.findall(r"\bR00=(\S+)", regs.upper()) == [f"{value:08X}"] and
                (pc != 0xFFFF0114 or re.findall(r"\bR01=(\S+)", regs.upper()) == ["FFFFDFFF"]),
                "unexpected system control transition")
    return pcs


def check_stops(result, *, control_registers=False):
    ok, reason = check_startup_report(result)
    require(ok, reason)
    require(result.get("firmware") == "110" and result.get("mode") == "reset-window" and
            result.get("experimental_reset_window") == "rom1", "wrong firmware or reset mode")
    require(result.get("reset_copy") == RESET_COPY and result.get("gpio_copy") == GPIO_COPY,
            "unverified reset mapping or copied GPIO code")
    expected = [f"0x{x:08X}" for x in RESET_STOPS] + list(STARTUP_110_PCS)
    stages = result["stages"]
    if control_registers:
        expected[2:2] = check_controls(stages)
    require([s["pc"] for s in stages[:len(expected)]] == expected,
            "missing or reordered reset / main entry stops")
    for s in stages:
        require(isinstance(s.get("stop"), str) and s["stop"].startswith(("T05", "S05")),
                "missing breakpoint trap")
        require(isinstance(s.get("registers"), str) and
                re.search(r"\bR15=" + s["pc"][2:] + r"\b", s["registers"], re.I),
                "stage PC differs from monitor registers")
    by_pc = {s["pc"]: s["registers"].upper() for s in stages}
    def pair(pc, a, b):
        regs = by_pc.get(pc, "")
        require(f"R00={a:08X}" in regs and f"R01={b:08X}" in regs,
                f"unexpected allocator arguments at {pc}")
    pair("0xFE127444", *HEAP)
    start, end = HEAP
    pair("0xFE127384", start, end - start)
    require("R00=00000000" in by_pc.get("0xFE0C1B80", ""), "allocator did not return success")
    # Pointer, pool size, first free block, end sentinel, free size,
    # and the sentinel's backward link and allocation flag.
    header = [start, end - start, start + 0x58, end - 12, end - start - 0x64, start + 0x58, 1]
    require(result.get("pool_header") == header and
            all(type(v) is int for v in result["pool_header"]), "invalid Canon heap header")
    if result.get("stop_address"):
        require(stages[-1]["pc"] == result["stop_address"], "missing final stop")
    return by_pc


def check_wire(mmio):
    """Observe the native device log independently from debugger events."""
    requests = [(row["pc"], row["value"]) for row in mmio
                if row["address"] == "0xC022D0C4" and row["operation"] == "write"]
    require(requests[:2] == [("0x0010297C", 0x93D800), ("0xFE121EC8", 0x83DC00)],
            "missing guest idle / request edge")
    transfers = [(m["operation"], m["address"], m["value"]) for m in mmio
                 if m["module"] == "SIO3" and m["address"] in ("0xC0820318", "0xC082031C")]
    tx = [value for op, reg, value in transfers if op == "write" and reg == "0xC0820318"]
    rx = [value for op, reg, value in transfers if op == "read" and reg == "0xC082031C" and value]
    require(tx[:3] == [0x604, 0x200, 0] and rx[:4] == [0x2C2A, 0x2C2A, 0x200, 0x200],
            "missing initial SIO3 request / generic emulator reply")
    require(transfers.index(("write", "0xC0820318", 0)) <
            transfers.index(("read", "0xC082031C", 0x2C2A)), "reply preceded request")


def check_handshake(events):
    """Require a real completion transition and a later, distinct dispatch."""
    it = iter(events)

    def find(label, predicate):
        hit = next((event for event in it if predicate(event)), None)
        require(hit is not None, f"missing ordered event: {label}")
        return hit

    def sequence(e, kind, index, mask):
        return (e["operation"] == kind and len(e.get("sequencer", "")) == 72 and
                bytes.fromhex(e["sequencer"])[28:] == struct.pack("<II", index, mask))

    def dispatch(e, address):
        return (e["pc"] == "0xFE0D3D1C" and e["current"].get("name") == "Startup" and
                e["registers"][0] == address)

    find("initial dispatch", lambda e: dispatch(e, "0x0003110C"))
    find("callback setup", lambda e: e["operation"] == "intercom-configured" and
         e["pc"] == "0xFE10C1DC" and bytes.fromhex(e["callback_state"])[8:] ==
         struct.pack("<II", 0xFE0C3A10, 2))
    find("first send", lambda e: e["operation"] == "intercom-send" and
         e["pc"] == "0xFE298564" and e["lr"] == "0xFE10FC80" and e["payload"] == "04020000")
    for irq, handler in ((0x50, "0xFE298370"), (0x36, "0xFE2983F4")):
        find("IRQ reason", lambda e: e["operation"] == "irq-reason" and e["irq"] == irq)
        find("IRQ handler", lambda e: e["operation"] == "irq-handler" and
             e["irq"] == irq and e["handler"] == handler)
    find("completion callback", lambda e: e["pc"] == "0xFE0C3A10" and
         e["lr"] == "0xFE10BFD8" and e["registers"][0] == "0x00000002")
    find("notification", lambda e: sequence(e, "sequence-notify", 1, 0x20000002)
         and e["registers"][1] == "0x00000002")
    find("Intercom bit cleared", lambda e: sequence(e, "sequence-mask-updated", 1, 0x20000000))
    find("sequence ready", lambda e: sequence(e, "sequence-mask-updated", 1, 0))
    find("next dispatch", lambda e: dispatch(e, "0x00031118"))
    find("FileMgr entry", lambda e: e["operation"] == "entry" and e["current"]["name"] == "FileMgr")
    find("resource dispatch", lambda e: dispatch(e, "0x00031124"))
    find("resource manager", lambda e: e["operation"] == "entry" and e["current"]["name"] == "RscMgr")


def check_stacks(events):
    """Cross-check descriptors, saved SP, task entry SP, and argument passing."""
    allocated, returning, retired = {}, set(), set()
    created = 0
    for event in events:
        current = event["current"]["pointer"]
        require(current not in retired, "retired task resumed")
        if event["operation"] == "context" and event["pc"] == "0x00004200":
            returning.add(current)
        if (event["operation"] == "switch" and event["pc"] == "0x00001D28"
                and current in returning and current in allocated):
            # Some short-lived tasks give back their stack before DisplayMgr.
            # Require both the return trampoline and the switch away from it.
            retired.add(current)
            del allocated[current]
        if event["operation"] == "created-tcb":
            created += 1
            task = event["created"]
            base = int(task["stack_base"], 16)
            size = task["stack_size"]
            require(type(size) is int and size >= 64 and base % 8 == 0 and
                    0x84D24 <= base < base + size <= HEAP[0], "invalid early stack range")
            top = base + size
            require(int(task["saved_sp"], 16) == top - 64, "unexpected initial SP")
            desc = struct.unpack("<6I", bytes.fromhex(event["creation_descriptor"]))
            require(desc[1:3] == (int(task["entry"], 16), int(task["argument"], 16)) and
                    desc[4:] == (size, int(task["name_pointer"], 16)), "descriptor mismatch")
            require(all(top <= lo or base >= hi for lo, hi, _ in allocated.values()),
                    "overlapping early task stacks")
            allocated[task["pointer"]] = (base, top, task["argument"])
        if event["operation"] == "entry":
            task = event["current"]
            base, top, arg = allocated[task["pointer"]]
            require(int(event["sp"], 16) == top - 16 and event["lr"] == "0x00004200" and
                    event["registers"][0] == arg, "entry SP / argument mismatch")
    require(created, "missing created tasks")
    return created


def check_initial_contexts(events):
    """Offline observations only. No selected task ABI, ID API or writable address."""
    stride = 0x54
    # See task-structure.md. This is an observed array relation for this
    # exact 110 FAT16 experiment, not an address used to read guest memory.
    observed_base = 0x141DA8
    tasks, dispatched, loaded = {}, set(), set()
    for event in events:
        if event["operation"] == "created-tcb":
            task = event["created"]
            ptr = int(task["pointer"], 16)
            raw = bytes.fromhex(task["raw_tcb"])
            require(len(raw) == stride, "truncated creation record")
            words = struct.unpack("<21I", raw)
            slot = words[16] & 0xffff
            require(slot and ptr == observed_base + slot * stride and words[12] == ptr
                    and ptr not in tasks, "task ID, self or stride differs")
            for key, offset in (("entry", 12), ("argument", 16), ("object", 20), ("stack_base", 28),
                                ("name_pointer", 36), ("id", 64), ("saved_sp", 80)):
                require(int(task[key], 16) == words[offset // 4], "TCB word mismatch: " + key)
            require(task["stack_size"] == words[8] and task["state_byte"] == raw[73] and
                    task["wait_kind_byte"] == raw[77], "TCB size or state mismatch")
            frame = bytes.fromhex(event["initial_frame"])
            require(len(frame) == 64 and hashlib.sha256(frame).hexdigest() ==
                    "5eb221d6cc75e6ec365ca37164bc70248efb5299654ca1216dc7f58649f92c70",
                    "unexpected initial task context")
            tasks[ptr] = task
        elif event["operation"] in ("context", "entry"):
            pointer = int(event["current"]["pointer"], 16)
            if event["operation"] == "entry":
                require(pointer in loaded, "task entered before dispatch loaded entry")
            if event["pc"] not in ("0x000041DC", "0x000041F8"):
                continue
            require(pointer in tasks, "dispatcher lacks a creation record")
            task = tasks[pointer]
            top = int(task["stack_base"], 16) + task["stack_size"]
            sp = int(event["sp"], 16)
            if event["pc"] == "0x000041DC":
                require(pointer not in dispatched and sp == top, "wrong dispatch SP or repeated dispatch")
                dispatched.add(pointer)
            else:
                require(pointer in dispatched and pointer not in loaded and sp == top-16 and
                        event["registers"][1] == task["entry"], "incorrect dispatcher entry load")
                loaded.add(pointer)
    require(loaded and dispatched == loaded, "missing dispatch or incomplete entry load")
    # The occupied task records must stay clear of every observed stack,
    # including stacks whose storage was subsequently reused.
    for t in tasks.values():
        lo = int(t["stack_base"], 16)
        hi = lo + t["stack_size"]
        require(all(ptr + stride <= lo or ptr >= hi for ptr in tasks), "TCB overlaps task stack")
    return len(loaded)


def check_assertion(result, filename, line):
    record = extract_assertion(result)
    require(record and record["filename"] == filename and record["line"] == line and
            int(record["arguments"][2], 16) == line, "different or missing Canon assertion")


def check_jpeg(result, events, mmio, by_pc):
    regs = [(row["address"], row["operation"], row["value"]) for row in mmio
            if row["module"] == "JP51"]
    require(len(regs) >= 5 and regs[0][:2] == ("0xC0E00928", "write") and
            regs[1][:2] == ("0xC0E0092C", "write") and
            all(0 < row[2] < 0x20000000 for row in regs[:2]) and
            regs[2:4] == [("0xC0E00004", "write", 7), ("0xC0E00000", "write", 0x80000000)],
            "missing JP51 programming sequence")
    if not result.get("experimental_jp51"):
        require(regs[4] == ("0xC0E00000", "read", 0) and "0xFE29F280" in by_pc,
                "missing baseline JP51 error path")
        require(result.get("jpeg_semaphore") == 0 and "0xFE423ED0" not in by_pc and
                "R00=00000000" in by_pc.get("0xFE423E00", "") and
                any(e["operation"] == "semaphore-wait" and e["lr"] == "0xFE423E04" and
                    e["registers"][0] == "0x00000000" for e in events),
                "missing zero-handle wait")
        check_assertion(result, "SystemIF::KerSem.c", 314)
        return "JP51 baseline reached KerSem.c line 314"
    require(regs[4:9] == [("0xC0E00000", "read", 0x1000000), ("0xC0E00030", "read", 0x1FF),
                          ("0xC0E00040", "write", 0x600), ("0xC0E00000", "write", 1),
                          ("0xC0E00044", "read", 0x400)], "unexpected mode 7 transaction")
    require("0xFE29F290" in by_pc and "0xFE29F27C" in by_pc and "0xFE29F280" not in by_pc,
            "missing JP51 guest handler or initialization flag")
    display = result.get("experimental_display", False)
    if display or result.get("stop_address") == "0xFE2AA948":
        check_display(result, events, mmio, by_pc, display)
        if not display:
            return "DisplayMgr mode 5 stalled at BASIC status"
    check_progress(result, events)
    if display:
        check_startup_return(events)
        return "Display, GUI and playback queue waits observed before Startup returned"
    return "JP51 experimental initialization, MainCtrl entry and continued scheduling"


def check_startup_return(events):
    """Observe queue consumers and task return, without asserting GUI usability."""
    expected = [f"0x{x:08X}" for x in range(0x3110C, 0x31149, 12)]
    dispatches = []
    waits = {"GuiMainTask": "0xFE0CC520", "ImgPlayDrv": "0xFE27D9DC",
             "DisplayMgr": "0xFE2C13F0"}
    final_call = returned = switched = False
    ticks = 0
    for e in events:
        name, op = e["current"].get("name"), e["operation"]
        if name in waits and op == "message-receive" and e["pc"] == "0x000075D0":
            if e["lr"] == waits[name]:
                del waits[name]
        if name == "Startup":
            require(not switched, "Startup resumed after its return")
            if e["pc"] == "0xFE0D3D1C":
                dispatches.append(e["registers"][0])
            if (op == "debug-call" and e["pc"] == "0xFE11F3C8" and e["lr"] == "0xFE0D3D88"):
                require(dispatches == expected and
                        e["registers"][:3] == ["0x00000000", "0x00000005", "0xFE0D3EFC"],
                        "inconsistent final Startup debug call")
                final_call = True
            if op == "context" and e["pc"] == "0x00004200":
                require(final_call and not waits and dispatches == expected and e["lr"] == "0xFE0D3D98",
                        "early or inconsistent Startup return")
                returned = True
            if returned and op == "switch" and e["pc"] == "0x00001D28":
                switched = True
        elif switched and op == "irq-reason" and e["irq"] == 9:
            ticks += 1
    require(ticks, "missing Startup return, switch or subsequent timer")
    return ticks


def check_display(result, events, mmio, by_pc, enabled):
    require(any(e["operation"] == "entry" and e["current"]["name"] == "DisplayMgr"
                for e in events), "DisplayMgr did not enter")
    states = [(m["pc"], m["address"], m["operation"], m["value"]) for m in mmio
              if m["module"] == "BASIC" and m["address"] in (
                  "0xC04000B4", "0xC04000A4", "0xC04000C0", "0xC04000C4")]
    control, status = "0xC04000B4", "0xC04000A4"
    initial = 3 if enabled else 0
    require(states[:9] == [
        ("0xFFFF0210", control, "write", 0), ("0xFFFF0234", control, "write", 3),
        ("0xFFFF02D0", status, "read", 3),
        ("0xFE2AA918", control, "read", initial), ("0xFE2AA920", control, "write", initial),
        ("0xFE2AA928", "0xC04000C0", "write", 0x801471D8),
        ("0xFE2AA930", "0xC04000C4", "write", 0x1013F2),
        ("0xFE2AA938", control, "write", initial | 12),
        ("0xFE2AA940", status, "read", 15 if enabled else 3)
    ], "unexpected display control transaction")
    regs = by_pc.get("0xFE2AA948", "")
    require("R05=00000005" in regs and "R02=0000000C" in regs and
            ("R01=00000000" if enabled else "R01=0000000C") in regs,
            "wrong display poll predicate")
    if enabled:
        require("0xFE2AA98C" in by_pc, "missing display poll exit")
    else:
        require(result.get("stop_address") == "0xFE2AA948" and "0xFE2AA98C" not in by_pc,
                "missing stop at display poll")


def check_progress(result, events):
    require(result.get("bounded_stop") is True and not result.get("error") and
            "assertion" not in result and "stop_address" not in result,
            "expected a bounded run without a fault or assertion")
    pending = iter(events)
    for label, predicate in (
        ("capture", lambda e: e["operation"] == "entry" and e["current"]["name"] == "ShootCapture"),
        ("JP51 IRQ", lambda e: e["operation"] == "irq-handler" and e["irq"] == 0x64 and
         e["handler"] == "0xFE29F18C"),
        ("controller", lambda e: e["operation"] == "entry" and e["current"]["name"] == "MainCtrl"),
        ("timer", lambda e: e["operation"] == "irq-reason" and e["irq"] == 9),
    ):
        require(any(predicate(e) for e in pending), f"missing later progress: {label}")


LAB_STOPS = ("lab_start", "ml_loader", "diagnostic_entry", "diagnostic_done", "lab_return")
COPY_CRC = 0x6B98C421  # Independently checked over the exact 315804-byte copy.


def check_diagnostic(result, expected_digest, lab_case="minimal"):
    """Bind the full scheduler report to an executed, successful minimal image."""
    record = result.get("lab")
    require(lab_case in ("minimal", "frame") and isinstance(record, dict) and
            isinstance(expected_digest, str) and
            re.fullmatch(r"[0-9a-f]{64}", expected_digest) and
            record.get("sha256") == expected_digest and record.get("case") == lab_case and
            record.get("rejected") is False and record.get("stages") == [*LAB_STOPS, "cstart"] and
            record.get("crc32") == COPY_CRC and type(record.get("checks")) is int and
            record["checks"] == 0, "missing or inconsistent diagnostic evidence")
    if lab_case == "frame":
        from . import startup_frame
        startup_frame.check(record.get("frame"))
    else:
        require("frame" not in record, "unexpected startup frame")
    command = result["command"]
    require(command.count("-device") == 1 and command[-2] == "-device" and
            re.fullmatch(r"loader,file=(?:[^,]|,,)+/lab[.]img,addr=0x70001000,force-raw=on", command[-1]),
            "wrong or ambiguous test device")


FLASH_PROFILES = {
    # Initializer, observed transfer count, transactions after the two RDID rounds.
    "c22539": ("0x00002938", 377, [("write", 0xe9)]),
    "20bb19": ("0x00002B0C", 425, [("write", 0xe9), ("read", 2)]),
    "010219": ("0x00002CE4", 329, []),
}


def check_identity(events, profile):
    init, _, tail = FLASH_PROFILES[profile]
    initializers = {spec[0] for spec in FLASH_PROFILES.values()}
    require([e["pc"] for e in events if e["pc"] in initializers] == [init],
            "missing or unexpected chip initializer")
    require([e["received_bytes"][:6] for e in events if e["pc"] == "0x0000B444"] ==
            [profile, profile], "guest received a different flash identity")
    bank = [(e["operation"], e["value"]) for e in events
            if e["pc"] in ("0x0001D554", "0x0001D4E4") and e["operation"] != "skipped"]
    one = [("write", 6)] + [("read", x) for x in bytes.fromhex(profile)] + [("read", 2)]
    require(bank == one * 2 + tail, "unexpected bank command, identity or status")


def check_poweron(result, expected):
    record, command = result.get("poweron"), result["command"]
    require(isinstance(record, dict) and record.get("case") == "minimal" and
            record.get("rejected") is False and record.get("resident") is False and
            type(record.get("stack_span")) is int and 64 <= record["stack_span"] < 65536 and
            {k: v for k, v in record.items() if k != "stack_span"} == expected and
            "lab" not in result and "R15=00C80000" in result["initial_registers"].upper() and
            command.count("-device") == 1 and command[-2] == "-device" and
            re.fullmatch(r"loader,file=(?:[^,]|,,)+/lab[.]img,addr=0xc80000,force-raw=on,cpu-num=0",
                         command[-1]), "invalid QEMU preflight evidence")
    regs = result["stages"][0]["registers"].upper()
    require("PSR=400001D3" in regs and all(f"R{i:02}=00000000" in regs for i in range(15)),
            "unexpected CPU state at virtual reset")


def check_run(directory, repeat, *, lab_hash=None, lab_case="minimal", control_registers=False,
              poweron=None):
    result = json.loads((directory / "result.json").read_text())
    by_pc = check_stops(result, control_registers=control_registers)
    require(type(result.get("repeat")) is int and result["repeat"] == repeat,
            "unexpected repeat index")
    require(result.get("sd_only") is True, "expected SD-only run")
    ram = result.get("experimental_ram_layout", False)
    jpeg = result.get("experimental_jp51", False)
    display = result.get("experimental_display", False)
    require(type(display) is bool and (not display or jpeg), "invalid display flag")
    flash = result.get("experimental_flash_id")
    if control_registers:
        require(flash is None and lab_hash is None and result.get("stop_address") == "0x00003CBC",
                "system control observations require the unmodified reset-window baseline")
    require(type(ram) is bool and type(jpeg) is bool and (not jpeg or ram) and
            (flash is None or flash in FLASH_PROFILES) and (not ram or flash == "c22539"), "invalid experiment flags")
    selector = "2000D,firmware=110;reset-window=rom1"
    if flash:
        selector += ";flash-id=" + flash
    if ram:
        selector += ";ram-layout=512m"
    if jpeg:
        selector += ";jp51=init"
    if display:
        selector += ";display=control"
    if poweron is not None:
        require(display and lab_hash is None, "mixed preflight profiles")
        check_poweron(result, poweron)
    else:
        require("poweron" not in result, "unexpected preflight")
    if lab_hash is not None:
        require(display, "lab without display experiment")
        check_diagnostic(result, lab_hash, lab_case)
        selector += ";ml-lab=1"
    elif poweron is None:
        require("lab" not in result and "-device" not in result["command"],
                "unexpected debugger-assisted diagnostic")
    argv = result["command"]
    require(isinstance(argv, list) and argv.count("-M") == 1 and
            argv[argv.index("-M") + 1] == selector and
            not any("if=ide" in arg for arg in argv), "inconsistent machine flags")
    log = (directory / "output.log").read_text(errors="replace")
    flash_events = [json.loads(line) for line in (directory / "flashif.jsonl").read_text().splitlines()]
    require(len(flash_events) == result["flashif_events"] and all(
            event["step"] == i for i, event in enumerate(flash_events, 1)), "incomplete FlashIF log")
    coverage = check_mmio_coverage(flash_events, log)
    require(coverage == result["flashif_mmio_coverage"] == (FLASH_PROFILES[flash][1] if flash else 177),
            "unexpected FlashIF transaction count")
    if flash:
        check_identity(flash_events, flash)
    mmio = parse_mmio(log)
    require(any(m["module"] == "MPU" and m["pc"] == "0x0010297C" and
                m["address"] == "0xC022D0C4" and m["operation"] == "write" and
                m["value"] == 0x93D800 for m in mmio), "missing boot firmware idle write")
    summary = dict(machine=selector, flash_transfers=coverage, classification="QEMU + Experiment")
    if control_registers:
        summary["system_control"] = dict(requested="0xC000307D", readback="0xC000307C",
                                        stops=len(CONTROL_STOPS))
    if not flash:
        check_assertion(result, "./Startup/Startup.c", 220)
        return dict(summary, outcome="unidentified flash reached Startup.c line 220")
    require(result.get("pool_lists") == POOL_LISTS, "unexpected resource allocation lists")
    events = parse_events((directory / "tasks.jsonl").read_text())
    require(len(events) == result["task_events"], "incomplete scheduler log")
    check_wire(mmio)
    check_handshake(events)
    summary["created"] = check_stacks(events)
    if lab_hash is not None or poweron is not None:
        if lab_case == "frame":
            from .heap_lifetime import check_lifetime
            summary["heap"] = check_lifetime(result)
        summary["dispatches"] = check_initial_contexts(events)
        summary["post_startup_ticks"] = check_startup_return(events)
        require(summary["post_startup_ticks"] == result.get("post_startup_ticks") == 32,
                "post-return timer count differs from bounded capture")
    summary["entry_hits"] = sum(e["operation"] == "entry" for e in events)
    reasons = Counter(e["irq"] for e in events if e["operation"] == "irq-reason")
    summary.update(mreq=reasons[0x50], sio3=reasons[0x36], ticks=reasons[9])
    if not ram:
        regs = by_pc.get("0xFE2B9CF8", "")
        require(result.get("stop_address") == "0xFE2B9CF8" and
                "R00=55400000" in regs and "R01=02A00000" in regs,
                "expected the stop before high pool allocation")
        return dict(summary, outcome="Intercom advanced to the first high pool request")
    outcome = check_jpeg(result, events, mmio, by_pc)
    return dict(summary, outcome=outcome)


def check_pair(root, *, lab_hash=None, lab_case="minimal", control_registers=False, poweron=None):
    paths = [root / f"reset-window-{i}" for i in (1, 2)]
    require(not (paths[0] / "result.json").samefile(paths[1] / "result.json"),
            "same capture supplied twice")
    # Copying a run and editing its repeat number is not a second capture.
    stamps = []
    for path in paths:
        with (path / "flashif.jsonl").open() as source:
            stamp = json.loads(source.readline())["time_monotonic_ns"]
            require(type(stamp) is int and stamp > 0, "invalid first timestamp")
            stamps.append(stamp)
    require(stamps[0] != stamps[1], "same flash trace supplied twice")
    runs = [check_run(directory, n, lab_hash=lab_hash, lab_case=lab_case,
                      control_registers=control_registers, poweron=poweron) for n, directory in enumerate(paths, 1)]
    for key in ("machine", "outcome"):
        require(runs[0][key] == runs[1][key], "paired experiments disagree")
    return runs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="private parent of reset-window-1 and reset-window-2")
    parser.add_argument("--control-registers", action="store_true",
                        help="require all nine extra reset-window CPU control observations")
    args = parser.parse_args()
    try:
        print(json.dumps(check_pair(args.root, control_registers=args.control_registers), indent=2))
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError, struct.error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
