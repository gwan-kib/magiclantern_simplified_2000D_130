"""Private debugger-assisted 2000D.110 experiment in a synthetic QEMU device.

No camera build or input payload. See docs/2000D-110/diagnostic.md.
"""
import argparse
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zlib

from . import qemu_card_probe as card, startup_frame as frame, heap_lifetime as heap
from .qemu_probe import RESET_STOPS, arm_register, probe
from .qemu_reset_report import COPY_CRC, GPIO_COPY, LAB_STOPS as STOPS, RESET_COPY, check_pair, require
from .qemu_smoke import RAM_COPY_110, RAM_COPY_110_SHA256, ROM1_110_SHA256, STARTUP_110_PCS

ROOT = Path(__file__).resolve().parents[2]
LAB = Path(__file__).resolve().with_name("lab")
DEVICE = 0x70000000
IMAGE = DEVICE + 0x1000
BODY = DEVICE + 0x40000
RESUME = 0xFE0C3A38
POISON = b"\xa5"
STILLS_TREES = {
    "66cda17ec52a5d44db35865c3ad429366cc26ed1": 224,
    "3c080acc6d5be6cc09c3ca130337ecacd0890b33": 232,
}
COUNTS = {"frame": 0, "minimal": 0, "short": 0, "target": 68, "contracts": None}
EXTRA = (0x504, 0x548, 0x75D0, 0xFE0D3D1C, 0xFE0C3A10)


def primitives():
    """Take just the two freestanding ML functions, verbatim, without a platform."""
    parts = []
    for file, name in (("arm-mcr.h", "blob_memcpy"), ("boot.h", "zero_bss")):
        source = (ROOT/"src"/file).read_text()
        marker = "static inline void\n" + name + "("
        require(source.count(marker) == 1, "missing or ambiguous ML primitive")
        start = source.index(marker)
        parts.append(source[start:source.index("\n}", start) + 2])
    return "\n".join(parts) + "\n"


def stills_tree(repo):
    tree = subprocess.check_output(["git", "-C", repo, "rev-parse", "HEAD^{tree}"]).decode().strip()
    require(tree in STILLS_TREES, "different stills source tree")
    return tree


def export_tests(repo, folder, case):
    """Only exact companion tree objects. Ignore working copies and build scripts."""
    def git(*args):
        return subprocess.check_output(["git", "-C", repo, *args])
    tree = stills_tree(repo)
    paths = git("ls-tree", "-r", "--name-only", tree, "--", "core",
                "platform/2000D.110", "vendor/ml/src", "tests").decode().splitlines()
    sources = []
    for item in paths:
        if not re.fullmatch(r"[a-zA-Z0-9_./-]+\.(c|h|inc)", item) or ".." in item:
            continue
        if item.startswith("tests/") and item.endswith(".c") and item != f"tests/{case}.c":
            continue
        output = folder/item
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(git("cat-file", "blob", tree + ":" + item))
        if item.endswith(".c"):
            sources.append(item)
    return sources, tree


def build(folder, case="minimal", stills=None, *, poweron=False):
    require(case in COUNTS, "unknown diagnostic case")
    folder.mkdir(mode=0o700)
    (folder/"ml_primitives.h").write_text(primitives())
    command = ["arm-none-eabi-gcc", "-mcpu=arm946e-s", "-marm", "-Os", "-ffreestanding",
               "-fno-builtin", "-fno-common", "-fno-stack-protector", "-ffunction-sections",
               "-fdata-sections", "-nostdlib", "-DCONFIG_QEMU", "-iquote", str(ROOT/"src"),
               "-iquote", ".", str(LAB/"entry.S"), str(LAB/"diagnostic.c"), str(ROOT/"src/crc32.c")]
    link = "layout.ld"
    if poweron:
        require(case in ("minimal", "short", "target", "contracts"), "invalid reset test")
        command[command.index(str(LAB/"entry.S"))] = str(LAB/"poweron.S")
        link = "poweron.ld"
        command.append("-DPOWERON_TEST")
    defines = ["-DSTARTUP_FRAME"] if case == "frame" else []
    command.extend(defines)
    if case == "frame":
        # Observe the live loader frame at both diagnostic stops.
        command.append("-fno-optimize-sibling-calls")
    subprocess.run(["arm-none-eabi-gcc", "-E", "-P", "-x", "c", *defines,
                    str(LAB/link), "-o", "test.ld"], cwd=folder, check=True)
    if case == "short":
        command.append("-DSHORT_COPY")
    tree = None
    if case in ("target", "contracts"):
        require(stills is not None, "requires the pinned stills source tree")
        command.extend(["-DSTILLS_CHECKS", "-Icore", "-Iplatform/2000D.110", "-Ivendor/ml/src"])
        if case == "contracts":
            command.extend(["-DT7_LAB", "-DARM_LAB"])
        sources, tree = export_tests(stills, folder, case)
        command.extend(sources)
        command.append("-lc")  # freestanding aggregate initialization: memcpy and memset
    if poweron:
        count = STILLS_TREES[tree] if case == "contracts" else COUNTS[case]
        command.append(f"-DTEST_COUNT={count}")
    command.extend(["-Wl,--gc-sections", "-T", "test.ld", "-lgcc", "-o", "test.elf"])
    subprocess.run(command, cwd=folder, check=True)
    subprocess.run(["arm-none-eabi-objcopy", "-O", "binary", "test.elf", "lab.img"],
                   cwd=folder, check=True)
    lines = subprocess.check_output(["arm-none-eabi-nm", "-n", "test.elf"], cwd=folder, text=True)
    syms = {name: int(addr, 16) for addr, name in re.findall(r"^([0-9a-f]+) \w (\w+)$", lines, re.M)}
    path = folder/"lab.img"
    image = path.read_bytes()
    if poweron:
        from .poweron import Fixture
        return Fixture(case, path, image, syms, command, tree)
    require(syms["saved_sp"] == IMAGE and syms["resume_pc"] == IMAGE+4 and
            image[:8] == struct.pack("<II", 0, RESUME) and syms["lab_start"] == IMAGE+8 and
            syms["mailbox"] == DEVICE+0x100 and syms["_stack_top"] == DEVICE+0xff000 and
            syms["_source"] == IMAGE+4096 and syms["_source_end"] == IMAGE+len(image) and
            syms["_body"] == BODY and syms["_body_end"] == BODY+len(image)-4096 and
            syms["_body_end"] <= DEVICE+0xbf000 and
            syms["_source_end"] <= BODY-4096 and image[-4:] == b"END1", "bad test layout")
    if case == "frame":
        require(syms["_bss_start"] == syms["crc32table"] == frame.TABLE and
                syms["_bss_end"] == frame.TABLE_END, "bad frame layout")
    else:
        require(syms["_body_end"] <= syms["_bss_start"] < syms["_bss_end"] <= DEVICE+0xbf000,
                "bad isolated BSS layout")
    for name in STOPS + ("lab_rejected",):
        a, b = (BODY, syms["_body_end"]) if name.startswith("diagnostic") else (IMAGE, IMAGE+4096)
        require(a <= syms[name] < b and syms[name] % 4 == 0, "test symbol outside its region")
    return Lab(case, path, image, syms, command, tree)


@dataclass
class Lab:
    case: str
    path: Path
    image: bytes
    symbols: dict
    command: list
    tree: str | None = None

    @property
    def count(self):
        return STILLS_TREES[self.tree] if self.case == "contracts" else COUNTS[self.case]

    def device(self):
        # Do not specify cpu-num. QEMU must start through its original reset path.
        path = str(self.path.resolve(strict=True)).replace(",", ",,")
        return ["-device", f"loader,file={path},addr={IMAGE:#x},force-raw=on"]

    def run(self, debugger, monitor, result, packet):
        check_input(result, packet, monitor.registers())
        tree = monitor.command("human-monitor-command", {"command-line": "info mtree -f"})
        check_region(tree)
        sym = self.symbols

        def read(a, size):
            return read_range(debugger, a, size)

        before = read(0, RAM_COPY_110["bss_end"])
        copied = before[RAM_COPY_110["destination"]:RAM_COPY_110["end"]]
        require(hashlib.sha256(copied).hexdigest() == RAM_COPY_110_SHA256,
                "changed Canon startup copy")
        require(read(IMAGE, len(self.image)) == self.image, "fixture load differs from local build")
        borrowed = self.case == "frame"
        size = sym["_body_end" if borrowed else "_bss_end"] - BODY
        require(read(BODY, size) == POISON * size,
                "destination not pristine")
        require(read(sym["mailbox"], 16) == POISON*16, "stale mailbox")
        check_guards(read)
        evidence = dict(case=self.case, sha256=hashlib.sha256(self.image).hexdigest(),
                        command=self.command, symbols=sym, stages=[], rejected=False)
        if borrowed:
            initial = before[frame.START:frame.TOP]
            require(initial == frame.PAINT, "unexpected cstart stack contents")
            evidence["frame"] = dict(before=frame.digest(initial))
        for name in STOPS + ("lab_rejected",):
            require(debugger.command(f"Z1,{sym[name]:x},4") == "OK", "cannot arm lab trap")
        # The outer probe's cstart breakpoint remains armed. Only dispatch
        # changes PC. The ARM shim must return through its own instruction.
        expected = (STOPS[:2] + ("lab_rejected",) if self.case == "short" else STOPS + ("cstart",))
        for index, name in enumerate(expected):
            trap = debugger.command(f"c{sym['lab_start']:x}" if index == 0 else "c")
            live = debugger.command("g")
            pc = arm_register(live, 15)
            require(trap.startswith(("S05", "T05")) and pc == sym.get(name, RESUME) and
                    f"R15={pc:08X}" in monitor.registers().upper(), f"expected {name}, saw {pc:#x}")
            evidence["stages"].append(name)
            if borrowed and name in ("diagnostic_entry", "diagnostic_done"):
                filled = name == "diagnostic_done"
                evidence["frame"]["populated" if filled else "cleared"] = frame.observe(
                    read(frame.START, len(frame.PAINT)), arm_register(live, 13), filled=filled)
            if name == "lab_start":
                require(live[:120] == packet[:120] and live[128:] == packet[128:],
                        "dispatch changed context")
            elif name in ("diagnostic_entry", "lab_rejected"):
                body = read(BODY, sym["_body_end"]-BODY)
                bss = read(sym["_bss_start"], sym["_bss_end"]-sym["_bss_start"])
                require(read(sym["mailbox"], 16) == struct.pack("<I", 1) + POISON*12,
                        "unexpected diagnostic state")
                check_copy(self.image[4096:], body, bss, name == "lab_rejected")
                if name == "lab_rejected":
                    evidence["rejected"] = True
            elif name == "diagnostic_done":
                words = struct.unpack("<4I", read(sym["mailbox"], 16))
                require(words == (2, zlib.crc32(copied), 0, self.count),
                        f"diagnostic failed: {words}")
                evidence.update(crc32=words[1], checks=words[3])
            elif name == "lab_return":
                require(live[:120] == packet[:120] and live[128:] == packet[128:],
                        "did not restore interrupted state")
            elif name == "cstart":
                require(live == packet, "did not return with identical registers")
                break
            require(debugger.command(f"z1,{pc:x},4") == "OK", "cannot remove lab trap")
        after = read(0, len(before))
        require(after == before, "changed low Canon memory")
        if borrowed:
            evidence["frame"]["after"] = frame.digest(after[frame.START:frame.TOP])
        require(read(IMAGE, len(self.image)) ==
                struct.pack("<I", arm_register(packet, 13)) + self.image[4:], "loader changed")
        check_guards(read)
        if not evidence["rejected"]:
            require(debugger.command(f"z1,{sym['lab_rejected']:x},4") == "OK",
                    "cannot remove rejection trap")
        return evidence


def check_input(result, packet, registers):
    copy = result["ram_copy"]
    require(result["rom1_sha256"] == ROM1_110_SHA256 and result["firmware"] == "110" and
            result["mode"] == "reset-window" and result["sd_only"] is True and
            result["reset_copy"] == RESET_COPY and result["gpio_copy"] == GPIO_COPY and
            copy["matches_rom_source"] is True and copy["ram_sha256"] == RAM_COPY_110_SHA256 and
            copy["size"] == 315804 and all(copy[k] == hex(v) for k, v in RAM_COPY_110.items()),
            "wrong Canon identity, mapping or startup copy")
    require(arm_register(packet, 15) == RESUME and arm_register(packet, 13) == 0x1000 and
            "R15=FE0C3A38" in registers.upper() and re.search(r"PSR=[0-9A-F]{6}D3\b", registers.upper()),
            "wrong cstart stop, stack or CPU mode")


def check_region(tree):
    matches = re.findall(r"^  ([0-9a-f]+)-([0-9a-f]+) (.+)$", tree.replace("\r", ""), re.M)
    ranges = [(int(a, 16), int(b, 16), desc) for a, b, desc in matches]
    require(tree.count("eos.110.lab") == 1 and
            [r for r in ranges if r[0] < DEVICE+0x100000 and r[1] >= DEVICE] ==
            [(DEVICE, DEVICE+0xfffff, "(prio 0, ram): eos.110.lab")],
            "missing or overlapping test device")


def read_range(debugger, address, size):
    return b"".join(debugger.memory(address+i, min(1024, size-i)) for i in range(0, size, 1024))


def check_guards(read):
    for a, size in ((DEVICE, 256), (DEVICE+272, 4096-272), (BODY-4096, 4096),
                    (DEVICE+0xbf000, 4096), (DEVICE+0xff000, 4096)):
        require(read(a, size) == POISON*size, "test guard damaged")


def check_copy(source, body, bss, short):
    expected = source[:-4] + POISON*4 if short else source
    require(source[-4:] == b"END1" and body == expected, "unexpected relocated code")
    require(len(bss) >= 1024 and bss == (POISON if short else b"\0") * len(bss),
            "unexpected BSS state")


class TraceLimit:
    """Bound disk use on fast hosts. The independent report still validates the trace."""
    def __init__(self):
        self.switched = False
        self.ticks = 0

    def __call__(self, event):
        if (event["operation"] == "switch" and event["pc"] == "0x00001D28"
                and event["current"].get("name") == "Startup"):
            self.switched = True
        if self.switched and event["operation"] == "irq-reason" and event["irq"] == 9:
            self.ticks += 1
        return self.ticks >= 32


def observe_memory(debugger, pc, packet, result):
    """Use the same stops with and without the synthetic device."""
    if pc == RESUME and "lab" not in result:
        data = read_range(debugger, frame.START, len(frame.PAINT))
        require(data == frame.PAINT and arm_register(packet, 13) == frame.TOP,
                "unexpected control stack")
        result["control_frame"] = dict(before=frame.digest(data))
    if pc == 0xFE0C3A6C:
        record = result["lab"]["frame"] if "lab" in result else result["control_frame"]
        record["reuse"] = frame.reuse(read_range(debugger, frame.START, len(frame.PAINT)),
                                      *(arm_register(packet, i) for i in (13, 0, 1, 14)))
    if pc in heap.STOPS:
        result.setdefault("heap_lifetime", []).append(heap.capture(debugger.memory, pc))


def trial(archive, binary, logs, lab, repeat=1, full=False, observe_control=False, poweron=None):
    with tempfile.TemporaryDirectory(dir=logs.parent) as temp:
        work = Path(temp)
        card.prepare(work, True, False, "110", sd_only=True)
        rel = Path("2000D/110/ROM1.BIN")
        (work/rel).symlink_to((archive/rel).resolve(strict=True))
        disk = card.make_fixture(work)
        args = argparse.Namespace(root=work, binary=binary, log_dir=logs, mode="reset-window",
                                  sd_only=True, reset_window=True, start_main=False, low_vectors=False,
                                  ram_layout=True, jp51_init=True, display_control=True, flash_id="c22539",
                                  flashif_trace=True, task_trace=False, timeout=65, lab=lab,
                                  watch_at=[*EXTRA, *(int(p, 16) for p in card.EXPECTED[:-1])],
                                  stop_at=[0x3cbc, 0xffff06d0, int(card.STOP, 16)])
        if poweron is not None:
            args.poweron = poweron
            args.memory_observer = poweron.observe
            if poweron.case == "short":
                args.stop_at = [poweron.symbols["lab_rejected"], 0xffff0000]
                args.flashif_trace = False
        if observe_control or (lab and lab.case == "frame"):
            args.memory_observer = observe_memory
        if full:
            args.timeout, args.task_trace, args.sample_interval = 360, True, 5
            args.trace_limit = TraceLimit()
            args.watch_at = [int(pc, 16) for pc in card.EXPECTED[:2]]
            args.stop_at = [0x3cbc, 0xffff06d0]
            if lab and lab.case == "frame":
                args.watch_at.append(heap.STOPS[-1])
        require(not card.validate_roms(work, "110"), "invalid private ROM1")
        result = probe(args, repeat)
        require("error" not in result, result.get("error"))
        if poweron is not None:
            require(result.get("poweron", {}).get("sha256") == hashlib.sha256(poweron.image).hexdigest()
                    and result["command"][-2:] == poweron.device() and result["returncode"] == 0,
                    "different preflight program or abnormal exit")
            if poweron.case == "short":
                require(not full and result["poweron"]["rejected"] is True and
                        [s["pc"] for s in result["stages"]] == [f"0x{poweron.symbols['lab_rejected']:08X}"] and
                        hashlib.sha256(disk.read_bytes()).hexdigest() == card.BLANK_HASH,
                        "preflight negative control did not stop before reset")
                return None
        check_result(result, lab, full, poweron=poweron)
        if observe_control:
            require(lab is None and "reuse" in result["control_frame"], "invalid passive control")
            heap.check_lifetime(result)
        if lab is not None and lab.case == "short":
            require(hashlib.sha256(disk.read_bytes()).hexdigest() == card.BLANK_HASH,
                    "negative control changed its virtual card")
            return None
        card.check_tree(disk.read_bytes())
        folder = logs / f"reset-window-{repeat}"
        rows = card.parse_mmio((folder/"output.log").read_text(errors="replace"))
        card.check_wire(rows)
        card.check_commands(rows, False)
        stamp = json.loads((folder/"flashif.jsonl").read_text().splitlines()[0])["time_monotonic_ns"]
        require(type(stamp) is int and stamp > 0, "missing trace timestamp")
        return stamp


def check_result(result, lab, full, *, poweron=None):
    """A short copy is an expected rejection, never an alternative success."""
    selector = ("2000D,firmware=110;reset-window=rom1;flash-id=c22539;"
                "ram-layout=512m;jp51=init;display=control")
    command = result["command"]
    if lab is not None:
        selector += ";ml-lab=1"
        record = result["lab"]
        require(record["case"] == lab.case and record["sha256"] == hashlib.sha256(lab.image).hexdigest()
                and record["symbols"] == lab.symbols and command.count("-device") == 1 and
                command[-2:] == lab.device(), "wrong diagnostic build")
    elif poweron is not None:
        require("lab" not in result and command.count("-device") == 1 and
                result["poweron"]["rejected"] is False, "invalid preflight result")
    else:
        require("lab" not in result and "-device" not in command, "contaminated control")
    require(command.count("-M") == 1 and command[command.index("-M")+1] == selector and
            result["sd_only"] is True and result["returncode"] == 0 and not result.get("error")
            and "assertion" not in result and result["rom1_sha256"] == ROM1_110_SHA256 and
            result["reset_copy"] == RESET_COPY and result["gpio_copy"] == GPIO_COPY,
            "wrong machine, ROM or termination")
    pcs = [s["pc"] for s in result["stages"]]
    if lab is not None:
        if lab.case == "short":
            require(not full and record["rejected"] is True and "crc32" not in record and
                    "checks" not in record and "bounded_stop" not in result and
                    record["stages"] == ["lab_start", "ml_loader", "lab_rejected"] and
                    pcs == [f"0x{x:08X}" for x in RESET_STOPS] + list(STARTUP_110_PCS[:4]) and
                    result["flashif_mmio_coverage"] == 25, "negative control did not fail closed")
            return
        if lab.case == "frame":
            frame.check(record["frame"])
            heap.check_lifetime(result)
        require(record["rejected"] is False and record["stages"] == [*STOPS, "cstart"] and
                record["crc32"] == COPY_CRC and type(record["checks"]) is int and
                record["checks"] == lab.count, "incomplete diagnostic")
    regs = card.check_stops(result)
    require(result.get("pool_lists") == card.POOL_LISTS and
            result["flashif_events"] == 497 and
            result["flashif_mmio_coverage"] == 377, "missing pool or FlashIF evidence")
    if full:
        require(result.get("bounded_stop") is True and "stop_address" not in result and
                result.get("task_events", 0) > 0 and result.get("post_startup_ticks") == 32,
                "missing scheduler trace or post-return timers")
        return
    require(result.get("stop_address") == card.STOP and not result.get("bounded_stop") and
            tuple(pcs[-len(card.EXPECTED):]) == card.EXPECTED and
            "R01=00000000" in regs[card.EXPECTED[0]], "missing display or Startup exit")
    sequence = [STARTUP_110_PCS[-1], *(f"0x{x:08X}" for x in EXTRA), card.EXPECTED[0]]
    require([pc for pc in pcs if pc in sequence] == sequence and
            "R14=FE0D3CB0" in regs["0x000075D0"] and "R00=0003110C" in regs["0xFE0D3D1C"] and
            "R00=00000002" in regs["0xFE0C3A10"], "missing IRQ, queue, dispatch or callback")


def run(archive, binary, output, stills=None, trace=False, startup_frame=False):
    errors = card.validate_roms(archive, "110")
    require(not errors, ", ".join(errors))
    require(binary.is_file(), "missing emulator")
    require(not output.resolve().is_relative_to(ROOT), "private logs must be outside Git")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    version = subprocess.check_output(["arm-none-eabi-gcc", "--version"], text=True).splitlines()[0]
    inputs = [LAB/"entry.S", LAB/"layout.ld", LAB/"diagnostic.c", ROOT/"src/boot.h",
              ROOT/"src/arm-mcr.h", ROOT/"src/crc32.c", ROOT/"src/crc32.h",
              *sorted(LAB.parent.glob("eos2000d_*.h")), *sorted(LAB.parent.glob("qemu_*.py"))]
    inputs.extend((LAB.parent/"startup_frame.py", LAB.parent/"heap_lifetime.py"))
    hashes = {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    provenance = dict(files=hashes, compiler=version, emulator=hashlib.sha256(binary.read_bytes()).hexdigest(),
                      source=subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"],
                                                     text=True).strip(),
                      stills_tree=stills_tree(stills) if stills else None)
    (output/"tools.json").write_text(json.dumps(provenance, indent=2) + "\n")
    stamps = set()
    diagnostic = "frame" if startup_frame else "minimal"
    for name in ["control", "short", diagnostic] + (["target", "contracts"] if stills else []):
        with tempfile.TemporaryDirectory(dir=output) as temp:
            lab = None if name == "control" else build(Path(temp)/"build", name, stills)
            if lab and lab.tree:
                require(lab.tree == provenance["stills_tree"], "stills checkout changed mid-run")
            logs = output/name
            full = trace and name == diagnostic
            passive = startup_frame and name == "control"
            for i in ([1] if name == "short" or (name == "control" and not passive) else [1, 2]):
                stamp = trial(archive, binary, logs, lab, i, full, observe_control=passive)
                if stamp is not None:
                    require(stamp not in stamps, "duplicate trace")
                    stamps.add(stamp)
                if name == "frame":
                    leaf = Path(f"reset-window-{i}") / "result.json"
                    heap.compare_control(json.loads((output/"control"/leaf).read_text()),
                                         json.loads((logs/leaf).read_text()))
            if full:
                print(check_pair(logs, lab_hash=hashlib.sha256(lab.image).hexdigest(), lab_case=name))
            print(name, "rejected as intended" if name == "short" else "passed", flush=True)
    require(not card.validate_roms(archive, "110"), "ROM changed during experiment")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="new private output directory")
    parser.add_argument("--experimental-c22539", action="store_true", required=True)
    parser.add_argument("--trace", action="store_true", help="two full scheduler runs, up to 360 seconds each")
    parser.add_argument("--stills", type=Path, help="optional pinned companion source checkout")
    parser.add_argument("--startup-frame", action="store_true",
                        help="use transient data scratch in the emulated cstart stack")
    opts = parser.parse_args()
    run(opts.archive.resolve(), opts.binary.resolve(), opts.output.resolve(), opts.stills, opts.trace, opts.startup_frame)
