"""Offline generic-loader preflight in ordinary QEMU RAM, before Canon reset.

No on-camera executable or user-supplied program is accepted. See
docs/2000D-110/software-models.md for the distinct evidence boundaries.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import zlib

from . import qemu_lab as lab
from .qemu_reset_report import require, check_pair

BASE, END = 0xc80000, 0xd00000
SIZE = END - BASE
RESET = 0xffff0000
GUARD = b"\xa5"
STACK = END - 4096 - 65536


class Fixture(lab.Lab):
    def __init__(self, *args):
        super().__init__(*args)
        s = self.symbols
        require(s["poweron"] == BASE and s["mailbox"] == BASE+0x800 and
                s["_source"] == BASE+4096 and s["_source_end"] == BASE+len(self.image)
                and s["_source_end"] <= s["_body"]-4096 and s["_body"] == BASE+SIZE//2
                and s["_body_end"] == s["_body"] + len(self.image) - 4096
                and s["_body_end"] <= s["_bss_start"] < s["_bss_end"] <= STACK-4096
                and s["_stack_top"] == END-4096 and self.image[-4:] == b"END1",
                "invalid preflight layout")
        self.body = self.image[4096:]
        self.image = self.image.ljust(SIZE, GUARD)
        self.path.write_bytes(self.image)

    def device(self):
        path = str(self.path.resolve(strict=True)).replace(",", ",,")
        return ["-device", f"loader,file={path},addr={BASE:#x},force-raw=on,cpu-num=0"]

    def inspect(self, data, pc):
        s = self.symbols
        rejected = self.case == "short"
        require(len(data) == SIZE and pc == (s["lab_rejected"] if rejected else RESET),
                "unexpected preflight stop")
        mailbox = data[0x800:0x810]
        body = data[s["_body"]-BASE:s["_body_end"]-BASE]
        bss = data[s["_bss_start"]-BASE:s["_bss_end"]-BASE]
        expected = self.body[:-4]+GUARD*4 if rejected else self.body
        require(body == expected and data[4096:SIZE//2] == self.image[4096:SIZE//2] and
                data[:0x800] == self.image[:0x800] and data[0x810:4096] == self.image[0x810:4096]
                and data[s["_bss_end"]-BASE:STACK-BASE] == self.image[s["_bss_end"]-BASE:STACK-BASE]
                and data[-4096:] == GUARD*4096, "damaged preflight copy or guard")
        if rejected:
            require(mailbox == struct.pack("<I", 1)+bytes(12) and bss == GUARD*len(bss),
                    "short copy advanced")
        else:
            require(mailbox == struct.pack("<4I", 2, zlib.crc32(body), 0, self.count),
                    "bad preflight results")
        stack = data[STACK-BASE:-4096]
        first = next((i for i, byte in enumerate(stack) if byte != 0xa5), None)
        require(first is not None and first >= 4, "missing or exhausted test stack")
        return dict(case=self.case, sha256=hashlib.sha256(self.image).hexdigest(),
                    rejected=rejected, checks=0 if rejected else self.count,
                    body_bytes=len(body), bss_bytes=len(bss), stack_span=len(stack)-first,
                    crc32=None if rejected else zlib.crc32(body), resident=False)

    def observe(self, debugger, pc, packet, result):
        if pc in (RESET, self.symbols["lab_rejected"]):
            require("poweron" not in result, "repeated reset")
            result["poweron"] = self.inspect(lab.read_range(debugger, BASE, SIZE), pc)
            if pc == RESET:
                require(all(lab.arm_register(packet, i) == 0 for i in range(15))
                        and "PSR=400001D3" in result["stages"][0]["registers"].upper(),
                        "changed reset context")


def run(archive, binary, output, stills=None):
    require(not output.resolve().is_relative_to(lab.ROOT), "use a private directory outside Git")
    require(binary.is_file() and not lab.card.validate_roms(archive, "110"), "invalid emulator or archive")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    tree = lab.stills_tree(stills) if stills else None
    inputs = [*lab.LAB.glob("*.*"), *lab.LAB.parent.glob("*.py"),
              *lab.LAB.parent.glob("eos2000d_*"), *(lab.ROOT/"src"/s for s in
              ("arm-mcr.h", "boot.h", "crc32.c", "crc32.h"))]
    meta = dict(source=subprocess.check_output(["git", "-C", lab.ROOT, "rev-parse", "HEAD"],
                                               text=True).strip(), stills=tree,
                files={str(p.relative_to(lab.ROOT)): hashlib.sha256(p.read_bytes()).hexdigest()
                       for p in inputs if p.is_file()},
                emulator=hashlib.sha256(binary.read_bytes()).hexdigest(),
                compiler=subprocess.check_output(["arm-none-eabi-gcc", "--version"],
                                                 text=True).splitlines()[0], builds={})
    stamps = set()
    for case in ["short", "minimal"] + (["target", "contracts"] if stills else []):
        with tempfile.TemporaryDirectory(dir=output) as work:
            f = lab.build(Path(work)/"build", case, stills, poweron=True)
            if case in ("target", "contracts"):
                require(f.tree == tree, "stills tree changed")
            digest = hashlib.sha256(f.image).hexdigest()
            meta["builds"][case] = dict(sha256=digest, symbols=f.symbols, command=f.command)
            (output/"builds.json").write_text(json.dumps(meta, indent=2)+"\n")
            for i in ([1] if case == "short" else [1, 2]):
                stamp = lab.trial(archive, binary, output/case, None, i, case == "minimal", poweron=f)
                if stamp is not None:
                    require(stamp not in stamps, "duplicate trial")
                    stamps.add(stamp)
            if case == "minimal":
                expected = dict(case=case, sha256=digest, rejected=False, checks=0,
                                body_bytes=len(f.body), bss_bytes=f.symbols["_bss_end"]-f.symbols["_bss_start"],
                                crc32=zlib.crc32(f.body), resident=False)
                print(check_pair(output/case, poweron=expected))
            print(case, "rejected before reset" if case == "short" else "passed", flush=True)
    require(not lab.card.validate_roms(archive, "110"), "archive changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--experimental-c22539", action="store_true", required=True)
    parser.add_argument("--stills", type=Path)
    args = parser.parse_args()
    run(args.archive.resolve(), args.binary.resolve(), args.output.resolve(), args.stills)
