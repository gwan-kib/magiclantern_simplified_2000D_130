"""Private 2000D.110 ARM service test. Never boots a device or creates media."""
import argparse
import hashlib
import json
import struct
import zipfile
import zlib
from pathlib import Path
from subprocess import run
import tempfile
from elftools.elf.elffile import ELFFile
import unicorn as uc
from unicorn.arm_const import (UC_CPU_ARM_946, UC_ARM_REG_CPSR, UC_ARM_REG_LR,
                               UC_ARM_REG_PC, UC_ARM_REG_R0, UC_ARM_REG_SP)
from . import heap_lifetime as heap
from .qemu_lab import primitives
from .heap_lifetime import require

from .qemu_smoke import RAM_COPY_110, RAM_COPY_110_SHA256, ROM1_110_SHA256

ROM = 0xfe000000
CODE, INPUT, RETURN = 0x70000000, 0x7000e000, 0x7000fff0
DATA, STACK = 0x70010000, 0x70020000
SERVICES = {"try_alloc": 0xfe127a08, "alloc": 0xfe127b78,
            "zero": 0x29898, "release": 0xfe127f14}
BODY = 0x70040000
FREE = heap.LAST - heap.FIRST
CASES = {"full": 0, "short": 2, "corrupt": 2, "pressure": 1, "retry": 0}


def read_rom(path):
    with zipfile.ZipFile(path) as archive:
        files = [f for f in archive.infolist() if f.filename.split("/")[-1] == "ROM1.BIN"]
        require(len(files) == 1 and files[0].file_size == 1 << 25, "wrong ROM1 member")
        rom = archive.read(files[0])
    require(hashlib.sha256(rom).hexdigest() == ROM1_110_SHA256, "wrong ROM1 identity")
    return rom


STILLS_SHA = "4009e8eaa99ed6fabb54ac2da46d95a487128ad1066f819633169e76441bb94c"
STILLS_FILES = (
    "core/imaging.c", "core/sequence.c", "core/settings.c", "core/stills.h", "core/options.inc",
    "platform/2000D.110/frames.c", "platform/2000D.110/adapter.h",
    "vendor/ml/src/compiler.h", "vendor/ml/src/config.h", "vendor/ml/src/display.inc",
    "vendor/ml/src/menu.h", "vendor/ml/src/ml-cbr.h", "vendor/ml/src/module.h",
)


def export_sources(repo, work):
    digest = hashlib.sha256()
    for name in STILLS_FILES:
        data = (repo / name).read_bytes().replace(b"\r\n", b"\n")
        digest.update(name.encode() + b"\0" + data + b"\0")
        dest = work / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return digest.hexdigest()


def build(zig, ml, repo, out, short=False):
    out.mkdir()
    st = out / "stills"
    require(export_sources(repo, st) == STILLS_SHA, "different stills inputs")
    (out / "ml_primitives.h").write_text(primitives())
    (out / "crc32.h").write_bytes((ml / "src/crc32.h").read_bytes())
    lab = ml / 'tools/eos2000d/service_lab'
    plat = st / 'platform/2000D.110'
    core = st / 'core'
    includes = [core, plat, st / 'vendor/ml/src', out]
    objs = []
    for src in (lab / 'guest.c', lab / 'runtime.c', ml / 'src/crc32.c',
                lab.parent / 'lab/diagnostic.c', core / 'imaging.c',
                core / 'settings.c', core / 'sequence.c', plat / 'frames.c'):
        obj = out / (src.stem + '.o')
        run([zig, '-cc1', '-triple', 'armv5te-none-eabi', '-target-cpu', 'arm946e-s',
             '-DCONFIG_QEMU', *(['-DSHORT_COPY'] if short else []),
             '-emit-obj', '-ffreestanding', '-fno-builtin', '-ffunction-sections',
             '-fdata-sections', '-Oz', '-std=c11', '-isystem', zig.parent / 'lib/include',
             *['-I' + str(p) for p in includes], '-o', obj, src], check=True)
        objs.append(obj)
    elf = out / 'guest.elf'
    run([zig, 'ld.lld', '-T', lab / 'guest.ld', '--gc-sections', '-o', elf, *objs], check=True)
    return elf


def fixture(case):
    uyvy = b"".join(bytes([128, 240 if i == 10 else 32]) for i in range(32))
    raw = [0] + [8000] * 30 + [16383]
    packed = bytearray()
    for i in range(0, 32, 8):
        bits = sum(x << (14 * (7 - j)) for j, x in enumerate(raw[i:i+8]))
        for shift in range(96, -1, -16):
            packed.extend(struct.pack("<H", (bits >> shift) & 65535))
    sample = uyvy + packed
    header = struct.pack("<9I", heap.BASE, *SERVICES.values(),
                         FREE - 4096 if case == "pressure" else 0,
                         len(sample) - int(case == "short"), zlib.crc32(sample), case == "retry")
    if case in ("corrupt", "retry"):
        sample = sample[:-1] + bytes([sample[-1] ^ 1])
    return header + sample + (fixture('full') if case == 'retry' else b'')


def load_guest(cpu, path, case):
    cpu.mem_map(CODE, DATA - CODE, uc.UC_PROT_READ | uc.UC_PROT_EXEC)
    cpu.mem_map(DATA, STACK - DATA, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
    cpu.mem_map(BODY, 0x10000, uc.UC_PROT_ALL)  # virtual relocation device only
    with path.open("rb") as stream:
        elf = ELFFile(stream)
        require(elf["e_machine"] == "EM_ARM" and elf.little_endian, "wrong guest")
        symbols = {s.name: s["st_value"] for s in elf.get_section_by_name(".symtab").iter_symbols()}
        require(elf["e_entry"] == symbols["service_start"] == CODE, "wrong guest entry")
        loader = elf.get_section_by_name(".loader").data()
        body = elf.get_section_by_name(".body").data()
        require(len(loader) <= 0x2000 and symbols["_source"] == CODE + 0x2000
                and symbols["_source_end"] == CODE + 0x2000 + len(body) <= INPUT
                and symbols["_body"] == BODY and symbols["_body_end"] == BODY + len(body)
                and symbols["_bss_start"] == DATA and symbols["_bss_end"] == DATA + 1024,
                "guest section outside lab")
        cpu.mem_write(CODE, loader)
        cpu.mem_write(symbols["_source"], body)
        cpu.mem_write(BODY, b"\xa5" * len(body))
        cpu.mem_write(DATA, b"\xa5" * 1024)
    cpu.mem_write(INPUT, fixture(case))
    return symbols


def execute(cpu, start, end):
    cpu.emu_start(start, end, timeout=5000000, count=6000000)
    require(cpu.reg_read(UC_ARM_REG_PC) == end, "execution limit or unexpected stop")


def exercise(rom, elf, case):
    cpu = uc.Uc(uc.UC_ARCH_ARM, uc.UC_MODE_ARM)
    cpu.ctl_set_cpu_model(UC_CPU_ARM_946)
    cpu.mem_map(ROM, len(rom), uc.UC_PROT_READ | uc.UC_PROT_EXEC)
    cpu.mem_write(ROM, rom)
    cpu.mem_map(0, 0x85000)
    cpu.mem_map(heap.BASE, heap.END - heap.BASE, uc.UC_PROT_READ | uc.UC_PROT_WRITE)
    start, end = RAM_COPY_110["destination"], RAM_COPY_110["end"]
    source, bss = RAM_COPY_110["source"] - ROM, RAM_COPY_110["bss_end"]
    cpu.mem_write(start, b"\xa5" * (bss - start))
    cpu.mem_write(heap.FIRST + 12, b"\xa5" * 4096)
    cpu.reg_write(UC_ARM_REG_CPSR, 0xd3)
    cpu.reg_write(UC_ARM_REG_SP, 0x1000)
    # Separate host-selected stock slices. Neither one is a reset experiment.
    execute(cpu, 0xfe0c0090, 0xfe0c00c0)
    copy = cpu.mem_read(start, end - start)
    require(len(copy) == 315804 and copy == rom[source:source+len(copy)]
            and hashlib.sha256(copy).hexdigest() == RAM_COPY_110_SHA256,
            "startup copy mismatch")
    require(not any(cpu.mem_read(end, bss - end)), "BSS not cleared")
    execute(cpu, 0xfe0c1b74, heap.STOPS[0])
    initial = heap.capture(cpu.mem_read, cpu.reg_read(UC_ARM_REG_PC))
    require(initial["remaining"] == FREE, "unexpected initial heap")
    struct.pack_into("<I", copy, 0x35858 - start, heap.BASE)
    require(cpu.mem_read(start, len(copy)) == copy, "unexpected copy change during heap init")
    symbols = load_guest(cpu, elf, case)
    trace = []
    owned = {}

    def check_write(machine, access, address, size, value, unused):
        pc = machine.reg_read(UC_ARM_REG_PC)
        if BODY <= pc < symbols["_body_end"] or CODE <= pc < INPUT:
            if not owned:
                ring = heap.read_rings(machine.mem_read)["rings"][0]
                owned.update((a+12, a+(size_word & ~1)) for a, _, _, size_word in ring[1:])
            require(any(lo <= address and address + size <= hi for lo, hi in owned.items()),
                    "guest heap write outside a live payload")

    points = dict(SERVICES)
    points.update({k: symbols[k] for k in ("ml_loader", "diagnostic_entry", "diagnostic_done",
                                          "exercise", "crc32", "t7_uyvy", "preview",
                                          "t7_raw14", "review", "restore")})

    def observe(machine, address, size, name):
        snap = heap.read_rings(machine.mem_read)
        state = heap.verify_rings(snap)
        trace.append((name, state["allocated"], state["free_bytes"], state["candidate"]))
        if name == "diagnostic_entry":
            length = symbols["_body_end"] - BODY
            require(machine.mem_read(BODY, length) == machine.mem_read(symbols["_source"], length)
                    and not any(machine.mem_read(DATA, 1024)), "bad ML relocation or BSS")
        if name in ("zero", "release"):
            ptr = machine.reg_read(UC_ARM_REG_R0)
            require(any(node[0]+12 == ptr for node in snap["rings"][0][1:]),
                    "service argument outside owned block")
        if name == "release":
            owned.pop(ptr, None)
        if name == "zero":
            blocks = sorted((node[0]+12, (node[3] & ~1)-12)
                            for node in snap["rings"][0][1:])
            require(len(blocks) == 2 and blocks[0] == (ptr, 524288) and blocks[1][1] == 900,
                    "unexpected scratch and guard blocks")
            require(owned == {p: p+n for p, n in blocks}, "unexpected guard write")
            length = machine.reg_read(UC_ARM_REG_R0 + 1)
            require(0 < length <= 4096, "unexpected clear size")
            if sum(t[0] == "zero" for t in trace) == 1:
                require(machine.mem_read(ptr, length) == b"\xa5"*length, "scratch not poisoned")
        if name == "exercise":
            require(state["free_bytes"] == FREE and state["allocated"] == 0,
                    "prior allocation still live")

    cpu.hook_add(uc.UC_HOOK_MEM_WRITE, check_write, begin=heap.BASE, end=heap.END-1)
    for name, addr in points.items():
        cpu.hook_add(uc.UC_HOOK_CODE, observe, name, begin=addr, end=addr)
    cpu.reg_write(UC_ARM_REG_SP, STACK)
    cpu.reg_write(UC_ARM_REG_LR, RETURN)
    cpu.reg_write(UC_ARM_REG_R0, INPUT)
    if case == "loader_short":
        execute(cpu, CODE, symbols["lab_rejected"])
        size = symbols["_body_end"] - BODY
        require([t[0] for t in trace] == ["ml_loader"] and
                cpu.mem_read(BODY, size-4) == cpu.mem_read(symbols["_source"], size-4) and
                cpu.mem_read(BODY+size-4, 4) == b"\xa5"*4 and
                cpu.mem_read(DATA, 1024) == b"\xa5"*1024 and
                heap.read_rings(cpu.mem_read)["rings"] == initial["rings"],
                "loader negative control failed")
        return dict(case=case, observed=["ml_loader", "lab_rejected"], hardware_ready=False)
    execute(cpu, CODE, RETURN)
    prefix = ["ml_loader", "diagnostic_entry", "crc32", "diagnostic_done"]
    require([t[0] for t in trace[:4]] == prefix and
            struct.unpack("<4I", cpu.mem_read(symbols["mailbox"], 16)) ==
            (2, zlib.crc32(copy), 0, 0), "diagnostic sequence or copy mismatch")
    trace = trace[4:]
    require(cpu.reg_read(UC_ARM_REG_R0) == CASES[case] and cpu.reg_read(UC_ARM_REG_SP) == STACK,
            f"{case} failed, status {cpu.reg_read(UC_ARM_REG_R0)}")
    final = heap.read_rings(cpu.mem_read)
    require(not owned and heap.verify_rings(final) == heap.verify_rings(initial), "heap not restored")
    require(cpu.mem_read(start, len(copy)) == copy, "copied code or data changed")
    if case == "retry":
        failed = ["exercise", "try_alloc", "alloc", "try_alloc", "zero", "crc32",
                  "release", "release"]
        require([t[0] for t in trace[:len(failed)]] == failed, "corrupt sample escaped")
        prefix.extend(failed)
        trace = trace[len(failed):]
    names = ["exercise", "try_alloc"]
    require(len(trace) >= 3, "missing service calls")
    if case == "pressure":
        names += ["try_alloc", "release"]
        require(trace[2][1:] == (1, 4084, "allocated list"), "tail conflict not reproduced")
    else:
        names += ["alloc", "try_alloc", "zero"]
        if case != "short":
            names.append("crc32")
        if case in ("full", "retry"):
            names += ["t7_uyvy", "preview", "t7_raw14", "review", "restore", "restore"]
        names += ["release", "release"]
        require(trace[2][1:3] == (1, FREE-524300) and trace[-1][1:3] == (1, FREE-912)
                and all(t[1:3] == (2, FREE-525212) for t in trace[4:-1]), "bad live accounting")
    require([t[0] for t in trace] == names, "unexpected service sequence")
    return dict(case=case, observed=prefix + names, final_free=final["remaining"],
                min_free=min(t[2] for t in trace), hardware_ready=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("archive", "zig", "stills"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    rom = read_rom(args.archive)
    with tempfile.TemporaryDirectory() as tmp:
        for short, cases in ((True, ("loader_short",)), (False, CASES)):
            elf = build(args.zig.resolve(), Path(__file__).resolve().parents[2],
                        args.stills.resolve(), Path(tmp) / ("short" if short else "full"), short)
            for case in cases:
                first = exercise(rom, elf, case)
                require(first == exercise(rom, elf, case), "different observed runs")
                print(json.dumps(dict(first, runs=2)))


if __name__ == "__main__":
    main()
