"""Private QEMU loader experiment for the exact 2000D 1.1.0 ROM1.

The pre-reset fixture mirrors the two writes in src/boot-d45-ch.c: it changes
the init-task literal at FE0C3B34 to the resident ML init task, and that task
changes the allocator-end instruction at FE0C1B74 from 0x00D00000 to the
0x00C80000 reservation before Canon's init task runs. The diagnostic uses the
existing minimal copy/CRC test. Then Canon's own init task continues.

No debugger call supplies the entry: QEMU's generic loader starts the fixture
before reset. Opt-in C2/25/39, 512 MiB backing, JP51 and display models stay
experimental. Private logs must stay outside Git. No camera install.
"""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zlib

from . import qemu_lab as lab
from .qemu_reset_report import (COPY_CRC, GPIO_COPY, POOL_LISTS, RESET_COPY, require,
                                check_initial_contexts, check_stacks, check_startup_return)
from .qemu_probe import arm_register, probe
from .qemu_smoke import RAM_COPY_110, RAM_COPY_110_SHA256, ROM1_110_SHA256
from .qemu_task_report import parse_events
from .qemu_task_trace import u32

ROOT = lab.ROOT
LAB = lab.LAB
RESTART = 0xC80000
END = 0xD00000
HOLD = END - RESTART
RESET = 0xFFFF0000
HEAP_START = 0x2D0000
BSS_END_ADDR = 0xFE0C1B74
INIT_PTR_ADDR = 0xFE0C3B34
ORIG_BSS_INSTR = 0xE3A0160D
NEW_BSS_INSTR = 0xE3A018C8
ORIG_INIT_TASK = 0xFE129718
ROM1_SHA256 = ROM1_110_SHA256
STOP = 0xFE0D3D98
EXPECTED = (0xFE2AA948, 0xFE2AA98C, 0xFE0CC4E8, 0xFE27D9B8, 0xFE0D3D84, STOP)
EXTRA = (0x504, 0x548, 0x75D0, 0xFE0D3D1C, 0xFE0C3A10)


def build(folder: Path, broken=False):
    require(not broken or broken is True, "invalid negative control flag")
    folder.mkdir(mode=0o700)
    (folder / "ml_primitives.h").write_text(lab.primitives())
    command = ["arm-none-eabi-gcc", "-mcpu=arm946e-s", "-marm", "-Os", "-ffreestanding",
               "-fno-builtin", "-fno-common", "-fno-stack-protector", "-ffunction-sections",
               "-fdata-sections", "-nostdlib", "-DCONFIG_QEMU", "-DLOADER_LAB",
               "-DML_RESTARTSTART=0x00C80000", "-DML_RESERVED_BYTES=0x80000",
               "-DORIGINAL_INIT_TASK=0xFE129718",
               "-iquote", str(ROOT / "src"), "-iquote", ".",
               str(LAB / "loader.S"), str(LAB / "loader.c"), str(LAB / "diagnostic.c"),
               str(ROOT / "src/crc32.c")]
    if broken:
        command.append("-DBROKEN_LOADER")
    command.extend(["-Wl,--gc-sections", "-T", str(LAB / "loader.ld"), "-lgcc", "-o", "loader.elf"])
    subprocess.run(command, cwd=folder, check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "loader.elf", "loader.img"],
                   cwd=folder, check=True)
    lines = subprocess.check_output(["arm-none-eabi-nm", "-n", "loader.elf"], cwd=folder, text=True)
    syms = {name: int(addr, 16) for addr, name in re.findall(r"^([0-9a-f]+) \w (\w+)$", lines, re.M)}
    path = folder / "loader.img"
    image = path.read_bytes()
    require(syms["loader_entry"] == RESTART and syms["ml_loader"] >= RESTART and
            syms["my_init_task"] >= RESTART and syms["diagnostic_entry"] >= RESTART and
            syms["diagnostic_done"] >= RESTART and syms["_stack_top"] == END - 0x1000 and
            syms["_bss_start"] == RESTART + len(image) and
            syms["_bss_start"] < syms["_bss_end"] <= RESTART + 0x40000 and
            len(image) < 0x10000, "bad loader layout")
    return Fixture(broken, path, image, syms, command)


class Fixture:
    def __init__(self, broken, path, image, symbols, command):
        self.broken = broken
        self.path = path
        self.image = image
        self.symbols = symbols
        self.command = command
        self.expected_copy = None

    @property
    def code_len(self):
        return len(self.image)

    def device(self):
        path = str(self.path.resolve(strict=True)).replace(",", ",,")
        return ["-device", f"loader,file={path},addr={RESTART:#x},force-raw=on,cpu-num=0"]

    def observe(self, debugger, pc, packet, result):
        s = self.symbols
        record = result.setdefault("loader_lab", {})
        if pc in (s["ml_loader"], s["my_init_task"], s["diagnostic_entry"],
                  s["diagnostic_done"], RESET, BSS_END_ADDR, INIT_PTR_ADDR,
                  0xFE129718, 0xFE127444, 0xFE127384, 0xFE0C1B80, STOP,
                  *EXPECTED, *EXTRA, s["loader_rejected"]):
            record.setdefault("order", []).append(f"0x{pc:08X}")
        if pc == s["loader_rejected"]:
            lr = struct.unpack("<4I", debugger.memory(s["loader_result"], 16))
            record["rejected"] = True
            record["stage"] = lr[0]
            record["progress"] = lr[3]
            require(self.broken and lr[0] == 1 and lr[1] == 0 and lr[2] == 0 and
                    u32(debugger.memory(INIT_PTR_ADDR, 4)) == ORIG_INIT_TASK and
                    u32(debugger.memory(BSS_END_ADDR, 4)) == ORIG_BSS_INSTR,
                    "unexpected loader rejection state")
        elif pc == RESET:
            require(not self.broken, "broken loader reached reset")
            data = lab.read_range(debugger, RESTART, HOLD)
            body = data[:self.code_len]
            require(body == self.image, "loader image changed before reset")
            lr = struct.unpack("<4I", debugger.memory(s["loader_result"], 16))
            require(lr == (2, s["my_init_task"], ORIG_INIT_TASK, 4), "bad loader result")
            require(u32(debugger.memory(INIT_PTR_ADDR, 4)) == s["my_init_task"] and
                    u32(debugger.memory(BSS_END_ADDR, 4)) == ORIG_BSS_INSTR,
                    "init-task patch or unpatched allocator word differs")
            require(debugger.memory(s["mailbox"], 16) == bytes(16), "stale diagnostic mailbox")
            require(debugger.memory(s["pre_init_result"], 16) == bytes(16), "stale pre-init data")
            seen = [stage for stage in result["stages"] if stage["pc"] == f"0x{RESET:08X}"]
            require(seen and all(arm_register(packet, i) == 0 for i in range(15)) and
                    "PSR=400001D3" in seen[-1]["registers"].upper(),
                    "loader did not restore reset context")
            record.update(rejected=False, init_task=hex(s["my_init_task"]),
                          original_init_task=hex(ORIG_INIT_TASK),
                          original_bss_end_instr=f"0x{ORIG_BSS_INSTR:08X}",
                          loader_sha256=hashlib.sha256(self.image).hexdigest())
        elif pc == s["my_init_task"]:
            require(not self.broken, "broken loader entered init task")
            require(u32(debugger.memory(BSS_END_ADDR, 4)) == ORIG_BSS_INSTR and
                    struct.unpack("<4I", debugger.memory(s["loader_result"], 16))[0] == 2,
                    "pre-init ran out of order")
            record["my_init_task"] = hex(pc)
        elif pc == s["diagnostic_entry"]:
            pre = struct.unpack("<4I", debugger.memory(s["pre_init_result"], 16))
            require(pre == (2, ORIG_BSS_INSTR, NEW_BSS_INSTR, HOLD) and
                    u32(debugger.memory(BSS_END_ADDR, 4)) == NEW_BSS_INSTR,
                    "heap reservation patch missing or wrong")
            record["pre_init"] = dict(original=f"0x{pre[1]:08X}", patched=f"0x{pre[2]:08X}",
                                      reserved_bytes=pre[3])
            record["diagnostic_entry"] = hex(pc)
        elif pc == s["diagnostic_done"]:
            words = struct.unpack("<4I", debugger.memory(s["mailbox"], 16))
            live = lab.read_range(debugger, 0x1900, 315804)
            live_crc = zlib.crc32(live)
            # The canonical copy is checked at cstart. By the time Canon's init
            # task runs, startup has already updated scheduler data inside the
            # copied range. The diagnostic must still agree with live memory.
            require(words == (2, live_crc, 0, 0),
                    f"diagnostic failed: {words} vs live {live_crc:#x}")
            require(struct.unpack("<4I", debugger.memory(s["task_state"], 16))[:2] == (1, 1),
                    "diagnostic state marker missing")
            changed = [] if self.expected_copy is None else [
                i for i in range(len(live)) if live[i] != self.expected_copy[i]]
            require(len(changed) < 256, "startup copy differs too widely from canonical ROM")
            record["crc32"] = words[1]
            record["changed_copy_offsets"] = [hex(0x1900 + i) for i in changed[:32]]
            record["changed_copy_bytes"] = len(changed)
            record["checks"] = 0
            record["diagnostic_done"] = hex(pc)
        elif pc == 0xFE129718:
            require(u32(debugger.memory(BSS_END_ADDR, 4)) == NEW_BSS_INSTR,
                    "Canon init task started before reservation")
            require(struct.unpack("<4I", debugger.memory(s["task_state"], 16))[:3] == (1, 1, 1),
                    "diagnostic did not complete before Canon init task")
            record["canon_init_task_entry"] = hex(pc)
        elif pc == BSS_END_ADDR:
            require(u32(debugger.memory(BSS_END_ADDR, 4)) == NEW_BSS_INSTR,
                    "allocator instruction was not patched")
            record["bss_end_executed"] = f"0x{NEW_BSS_INSTR:08X}"
        elif pc == 0xFE127444:
            require(arm_register(packet, 0) == HEAP_START and
                    arm_register(packet, 1) == RESTART,
                    "allocator received unexpected heap bounds")
            record["allocator_args"] = [hex(arm_register(packet, 0)), hex(arm_register(packet, 1))]
        elif pc == 0xFE127384:
            require(arm_register(packet, 0) == HEAP_START and
                    arm_register(packet, 1) == RESTART - HEAP_START,
                    "allocator init received unexpected bounds")
            record["allocator_init_args"] = [hex(arm_register(packet, 0)),
                                             hex(arm_register(packet, 1))]
        elif pc == 0xFE0C1B80:
            require(arm_register(packet, 0) == 0, "allocator initialization failed")
            header = [u32(debugger.memory(addr, 4)) for addr in
                      (0x35858, 0x2D001C, 0x2D0010, 0x2D000C, 0x2D0060,
                       RESTART - 12, RESTART - 4)]
            expected = [HEAP_START, RESTART - HEAP_START, HEAP_START + 0x58,
                        RESTART - 12, RESTART - HEAP_START - 0x64, HEAP_START + 0x58, 1]
            require(header == expected, f"unexpected reserved heap header: {header}")
            record["heap_header"] = [hex(v) for v in header]
        elif pc == STOP:
            record["stop"] = hex(pc)
            record["task_state"] = list(struct.unpack(
                "<4I", debugger.memory(s["task_state"], 16)))


def watch_addresses(fixture):
    s = fixture.symbols
    return [s["ml_loader"], s["my_init_task"], s["diagnostic_entry"], s["diagnostic_done"],
            BSS_END_ADDR, *EXTRA, *EXPECTED[:-1]]


def check_loader_record(result, fixture, trace):
    record = result.get("loader_lab")
    require(isinstance(record, dict) and record.get("rejected") is False and
            record.get("loader_sha256") == hashlib.sha256(fixture.image).hexdigest() and
            record.get("init_task") == hex(fixture.symbols["my_init_task"]) and
            record.get("pre_init") == dict(original=f"0x{ORIG_BSS_INSTR:08X}",
                                           patched=f"0x{NEW_BSS_INSTR:08X}",
                                           reserved_bytes=HOLD) and
            isinstance(record.get("crc32"), int) and record.get("checks") == 0 and
            record.get("allocator_args") == [hex(HEAP_START), hex(RESTART)] and
            record.get("allocator_init_args") == [hex(HEAP_START), hex(RESTART - HEAP_START)] and
            isinstance(record.get("heap_header"), list) and len(record["heap_header"]) == 7,
            "missing or inconsistent loader evidence")
    if not trace:
        require(record.get("stop") == hex(STOP) and record.get("task_state", [0])[0] == 1,
                "missing loader stop state")
    return record


def check_common(result, fixture, output, repeat, trace):
    check_loader_record(result, fixture, trace)
    require(result.get("error") is None and result.get("returncode") == 0 and
            result.get("sd_only") is True and "assertion" not in result and
            result.get("rom1_sha256") == ROM1_SHA256 and
            result.get("reset_copy") == RESET_COPY and result.get("gpio_copy") == GPIO_COPY,
            "wrong machine, ROM or termination")
    copy = result.get("ram_copy", {})
    require(copy.get("size") == 315804 and copy.get("matches_rom_source") is True and
            copy.get("ram_sha256") == RAM_COPY_110_SHA256 and
            all(copy.get(k) == hex(v) for k, v in RAM_COPY_110.items()),
            "startup RAM copy was not intact")
    command = result["command"]
    selector = ("2000D,firmware=110;reset-window=rom1;flash-id=c22539;"
                "ram-layout=512m;jp51=init;display=control;ml-loader=1")
    require(command.count("-M") == 1 and command[command.index("-M") + 1] == selector and
            command.count("-device") == 1 and command[-2:] == fixture.device() and
            "R15=00C80000" in result["initial_registers"].upper(),
            "wrong selector or loader device")
    pcs = [stage["pc"] for stage in result["stages"]]
    s = fixture.symbols
    wanted = ["0xFFFF0000", "0xFE0C0000", "0xFE0C000C", "0xFE0C0638", "0xFE0C3A38",
              "0xFE0C3A6C", "0x00029898", "0xFE0C3B0C", "0x00005254",
              f"0x{s['my_init_task']:08X}", f"0x{s['diagnostic_entry']:08X}",
              f"0x{s['diagnostic_done']:08X}", "0xFE129718", "0xFE0C1B74",
              "0xFE127444", "0xFE127384", "0xFE0C1B80",
              *(f"0x{x:08X}" for x in (EXPECTED if trace else EXPECTED))]
    if trace:
        wanted.remove(f"0x{STOP:08X}")
    cursor = 0
    for pc in pcs:
        if cursor < len(wanted) and pc == wanted[cursor]:
            cursor += 1
    require(cursor == len(wanted),
            "missing ordered loader/Canon milestone " +
            (wanted[cursor] if cursor < len(wanted) else "?"))
    if not trace:
        require(result.get("stop_address") == f"0x{STOP:08X}" and not result.get("bounded_stop"),
                "Startup exit not reached")
    require(result.get("pool_lists") == POOL_LISTS, "resource pool lists changed")
    require(result.get("flashif_events") == 497 and result.get("flashif_mmio_coverage") == 377,
            "missing FlashIF evidence")
    def has(pc, text):
        return any(stage["pc"] == pc and text in stage["registers"].upper()
                   for stage in result["stages"])
    require(has("0x000075D0", "R14=FE0D3CB0") and
            has("0xFE0D3D1C", "R00=0003110C") and
            has("0xFE0C3A10", "R00=00000002") and
            has("0xFE2AA948", "R01=00000000"),
            "missing dispatch, callback or display evidence")
    rows = lab.card.parse_mmio((output / f"reset-window-{repeat}" / "output.log").read_text(
        errors="replace"))
    lab.card.check_wire(rows)
    lab.card.check_commands(rows, False)
    return True


def check_positive(result, fixture, output, repeat):
    check_common(result, fixture, output, repeat, trace=False)
    return True


def check_traced(result, fixture, output, repeat):
    check_common(result, fixture, output, repeat, trace=True)
    record = result["loader_lab"]
    require(record.get("bss_end_executed") == f"0x{NEW_BSS_INSTR:08X}" and
            record.get("canon_init_task_entry") == hex(0xFE129718),
            "missing loader or Canon init-task markers")
    require(result.get("bounded_stop") is True and "stop_address" not in result and
            type(result.get("task_events")) is int and result["task_events"] > 0 and
            result.get("post_startup_ticks") == 32,
            "missing bounded scheduler trace")
    folder = output / f"reset-window-{repeat}"
    events = parse_events((folder / "tasks.jsonl").read_text())
    require(len(events) == result["task_events"], "task event count differs")
    created = check_stacks(events)
    entered = check_initial_contexts(events)
    ticks = check_startup_return(events)
    require(created >= 60 and entered >= 50 and ticks >= 32,
            "insufficient scheduler, task or timer evidence")
    record = dict(record, created_tasks=created, dispatched_tasks=entered,
                  post_startup_ticks=ticks, task_events=len(events))
    result["loader_lab"] = record
    return True


def check_negative(result, fixture, disk):
    record = result.get("loader_lab")
    require(isinstance(record, dict) and record.get("rejected") is True and
            record.get("stage") == 1, "broken loader was not rejected")
    require(result.get("error") is None and result.get("returncode") == 0 and
            result.get("stop_address") == f"0x{fixture.symbols['loader_rejected']:08X}" and
            "poweron" not in result and "ram_copy" not in result,
            "broken loader did not stop before Canon reset")
    pcs = [stage["pc"] for stage in result["stages"]]
    require(f"0x{fixture.symbols['ml_loader']:08X}" in pcs and
            not any(pc in ("0xFFFF0000", "0xFE0C0000", "0xFE0C3A38") for pc in pcs),
            "broken loader reached Canon startup")
    require(hashlib.sha256(disk.read_bytes()).hexdigest() == lab.card.BLANK_HASH,
            "rejected loader changed the virtual disk")


def run_one(archive, binary, logs, fixture, repeat, trace=False):
    with tempfile.TemporaryDirectory(dir=logs.parent) as temp:
        work = Path(temp)
        lab.card.prepare(work, True, False, "110", sd_only=True)
        rel = Path("2000D/110/ROM1.BIN")
        (work / rel).symlink_to((archive / rel).resolve(strict=True))
        disk = lab.card.make_fixture(work)
        require(not lab.card.validate_roms(work, "110"), "invalid private ROM1")
        rom = (archive / rel).read_bytes()
        fixture.expected_copy = rom[0x9E9C48:0x9E9C48 + 315804]
        args = argparse.Namespace(
            root=work, binary=binary, log_dir=logs, mode="reset-window", sd_only=True,
            reset_window=True, start_main=False, low_vectors=False, ram_layout=True,
            jp51_init=True, display_control=True, ml_loader=not fixture.broken,
            flash_id="c22539", flashif_trace=not fixture.broken, task_trace=trace,
            sample_interval=5 if trace else 0,
            trace_limit=lab.TraceLimit() if trace else None,
            timeout=360 if trace else 70, lab=None, poweron=fixture,
            memory_observer=fixture.observe,
            watch_at=watch_addresses(fixture) + list(EXTRA) + list(EXPECTED[:-1]),
            stop_at=([fixture.symbols["loader_rejected"], RESET] if fixture.broken
                     else [0x3CBC, 0xFFFF06D0, fixture.symbols["loader_rejected"]] +
                          ([] if trace else [STOP])))
        result = probe(args, repeat)
        if fixture.broken:
            check_negative(result, fixture, disk)
        else:
            (check_traced if trace else check_positive)(result, fixture, logs, repeat)
            lab.card.check_tree(disk.read_bytes())
        return result


def run(archive, binary, output, broken_only=False, trace=False):
    errors = lab.card.validate_roms(archive, "110")
    require(not errors, ", ".join(errors))
    require(binary.is_file(), "missing emulator")
    require(not output.resolve().is_relative_to(ROOT), "private logs must stay outside Git")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    version = subprocess.check_output(["arm-none-eabi-gcc", "--version"], text=True).splitlines()[0]
    inputs = [LAB / "loader.S", LAB / "loader.c", LAB / "loader.ld", LAB / "diagnostic.c",
              ROOT / "src/boot.h", ROOT / "src/arm-mcr.h", ROOT / "src/crc32.c",
              ROOT / "src/crc32.h", *sorted(LAB.parent.glob("eos2000d_*.h")),
              *sorted(LAB.parent.glob("qemu_*.py")), LAB.parent / "loader_lab.py"]
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in inputs}
    provenance = dict(files=hashes, compiler=version,
                      emulator=hashlib.sha256(binary.read_bytes()).hexdigest(),
                      source=subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"],
                                                     text=True).strip())
    (output / "tools.json").write_text(json.dumps(provenance, indent=2) + "\n")
    cases = [("broken", True)] if broken_only else [("positive", False), ("broken", True)]
    if trace:
        cases.insert(0, ("traced", False))
    stamps = set()
    for name, broken in cases:
        with tempfile.TemporaryDirectory(dir=output) as temp:
            fixture = build(Path(temp) / "build", broken=broken)
            logs = output / name
            repeats = [1] if broken else [1, 2]
            for i in repeats:
                folder = logs / f"reset-window-{i}"
                result = run_one(archive, binary, logs, fixture, i, trace=name == "traced")
                if not broken:
                    stamp = json.loads((folder / "flashif.jsonl").read_text().splitlines()[0])[
                        "time_monotonic_ns"]
                    require(type(stamp) is int and stamp > 0 and stamp not in stamps,
                            "missing or duplicate trace timestamp")
                    stamps.add(stamp)
                    record = dict(case=name, image=hashlib.sha256(fixture.image).hexdigest(),
                                  symbols=fixture.symbols, repeat=i,
                                  loader=result["loader_lab"])
                    (folder / "loader.json").write_text(json.dumps(record, indent=2) + "\n")
                else:
                    record = dict(case="broken", image=hashlib.sha256(fixture.image).hexdigest(),
                                  symbols=fixture.symbols, loader=result["loader_lab"])
                    (folder / "loader.json").write_text(json.dumps(record, indent=2) + "\n")
        print(name, "two traced loader runs passed" if name == "traced" else
              ("broken loader rejected" if broken else "two loader runs passed"), flush=True)
    require(not lab.card.validate_roms(archive, "110"), "ROM changed during experiment")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--broken-only", action="store_true")
    parser.add_argument("--task-trace", action="store_true",
                        help="also run two bounded full scheduler traces through the loader path")
    opts = parser.parse_args()
    run(opts.archive.resolve(), opts.binary.resolve(), opts.output.resolve(),
        opts.broken_only, opts.task_trace)
