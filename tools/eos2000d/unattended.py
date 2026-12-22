"""Run the QEMU preflight without a debugger, breakpoints or a paused start.

The only QMP command after negotiation is quit. A separate observed pair
checks the detailed register and task evidence. No physical media.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import tempfile
import time

from . import qemu_lab as lab
from .qemu_probe import Qmp
from .qemu_reset_report import require

MODEL = ("2000D,firmware=110;reset-window=rom1;flash-id=c22539;"
         "ram-layout=512m;jp51=init;display=control")


def milestones(fixture):
    """Translation order corroborates the disk result. It is not an execution trace."""
    s = fixture.symbols
    if fixture.case == "short":
        return [s[k] for k in ("poweron", "ml_loader", "lab_rejected")]
    return [s[k] for k in ("poweron", "ml_loader", "diagnostic_entry", "diagnostic_done",
                           "handoff")] + [0xffff0000, 0xfe0c0000, 0xfe0c3a38, 0xfe0d3d98]


def check_counts(log, fixture):
    lines = [x for x in log.splitlines() if "[T7-CPU]" in x]
    require(len(lines) == 1, "missing or repeated CPU milestones")
    values = re.fullmatch(r"\[T7-CPU\] steps=(\d+) before=(\d+) heap=(\d+) tail=(\d+) sentinel=(\d+) high=(\d+)", lines[0])
    require(values, "invalid CPU observations")
    n, before, total, tail, sentinel, high = map(int, values.groups())
    require(n == len(milestones(fixture)) and before > 0, "missing preflight stores")
    if fixture.case == "short":
        require(total == tail == sentinel == high == 0, "unexpected activity after rejection")
    else:
        require(total > 0 and sentinel > 0 and max(tail, sentinel) <= total and
                0x2d0000 < high <= 0xd00000, "missing Canon heap controls")
    return dict(steps=n, before=before, heap=total, tail=tail, sentinel=sentinel, high=hex(high))


def run_one(binary, work, folder, disk, fixture, plugin=None):
    folder.mkdir(mode=0o700)
    trace = folder/"translation.log"
    log = folder/"native.log"
    client, server = socket.socketpair()
    with client, server, log.open("wb") as stream:
        command = [str(binary), "-M", MODEL, "-drive", f"file={disk},if=sd,format=raw",
                   "-display", "none", "-monitor", "none", "-serial", f"file:{folder}/serial.log",
                   "-chardev", f"socket,id=done,fd={server.fileno()}",
                   "-mon", "chardev=done,mode=control", "-d", "in_asm,io,int,guest_errors,mpu",
                   "-D", str(trace), *fixture.device()]
        if plugin:
            command.extend(["-plugin", str(plugin)+ "".join(f",arg={pc:x}" for pc in milestones(fixture))])
        (folder/"command.json").write_text(json.dumps(command)+"\n")
        proc = subprocess.Popen(command, cwd=binary.parent, stdout=stream, stderr=subprocess.STDOUT,
                                env=dict(os.environ, QEMU_EOS_WORKDIR=str(work)), pass_fds=(server.fileno(),))
        server.close()
        deadline = time.monotonic()+35
        qmp = None
        try:
            qmp = Qmp(client)
            with trace.open("rb") as source:
                seen, partial = [], b""
                needed = milestones(fixture)
                while len(seen) < len(needed):
                    require(proc.poll() is None and time.monotonic() < deadline and
                            trace.stat().st_size < 96 << 20 and log.stat().st_size < 64 << 20,
                            f"unattended run exited {proc.poll()} or hit limit after {len(seen)} milestones")
                    chunk = source.read(256*1024)
                    if not chunk:
                        time.sleep(0.015)
                        continue
                    *lines, partial = (partial+chunk).split(b"\n")
                    for line in lines:
                        if not line.startswith(b"0x"):
                            continue
                        match = re.match(rb"0x([0-9A-Fa-f]{8}):", line)
                        if not match:
                            continue
                        pc = int(match[1], 16)
                        require(pc not in (0x3cbc, 0xffff06d0), "assertion or reset error")
                        if fixture.case == "short":
                            require(pc not in (0xffff0000, fixture.symbols["diagnostic_entry"]),
                                    "short copy continued")
                        if pc == needed[len(seen)]:
                            seen.append(pc)
                            if seen == needed:
                                break
            if plugin:
                while b"[T7-CPU] steps=" not in log.read_bytes():
                    require(proc.poll() is None and time.monotonic() < deadline and
                            log.stat().st_size < 64 << 20, "missing CPU execution")
                    time.sleep(0.03)
            qmp.command("quit")
            require(proc.wait(timeout=5) == 0, "abnormal QEMU exit")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            if qmp is not None:
                qmp.close()
    if plugin:
        counts = check_counts(log.read_text(errors="replace"), fixture)
        (folder/"stores.json").write_text(json.dumps(counts, indent=2)+"\n")
    if fixture.case == "short":
        require(hashlib.sha256(disk.read_bytes()).hexdigest() == lab.card.BLANK_HASH,
                "rejected image changed the virtual disk")
        return dict(translations=list(map(hex, seen)), rejected=True,
                    image=hashlib.sha256(fixture.image).hexdigest(), case=fixture.case)
    lab.card.check_tree(disk.read_bytes())
    rows = lab.card.parse_mmio(log.read_text(errors="replace"))
    lab.card.check_wire(rows)
    reads, writes = lab.card.check_commands(rows, False)
    return dict(translations=list(map(hex, seen)), reads=reads, writes=writes,
                image=hashlib.sha256(fixture.image).hexdigest(), case=fixture.case)


def run(archive, binary, output, stills=None, source=None):
    require(not output.resolve().is_relative_to(lab.ROOT), "private logs must stay outside Git")
    require(binary.is_file() and not lab.card.validate_roms(archive, "110"), "invalid emulator or archive")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    tree = lab.stills_tree(stills) if stills else None
    for case in ["short", "minimal"] + (["target", "contracts"] if tree else []):
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            plugin = None
            if source:
                plugin = Path(tmp)/"observe.so"
                require("," not in str(plugin), "comma in plugin directory")
                subprocess.run(["cc", "-Wall", "-Werror", "-fPIC", "-shared",
                                "-I", str(source/"include/qemu"), str(lab.LAB/"observe.c"),
                                "-o", str(plugin)], check=True)
            fixture = lab.build(Path(tmp)/"fixture", case, stills, poweron=True)
            require(case in ("short", "minimal") or fixture.tree == tree, "different stills tree")
            results = []
            for repeat in (1, 2):
                with tempfile.TemporaryDirectory(dir=output) as temp:
                    work = Path(temp)
                    lab.card.prepare(work, True, False, "110", sd_only=True)
                    rel = Path("2000D/110/ROM1.BIN")
                    (work/rel).symlink_to((archive/rel).resolve(strict=True))
                    disk = lab.card.make_fixture(work)
                    require(not lab.card.validate_roms(work, "110"), "wrong private archive")
                    folder = output/f"{case}-{repeat}"
                    record = run_one(binary, work, folder, disk, fixture, plugin)
                    results.append(record)
                    (folder/"report.json").write_text(json.dumps(record, indent=2)+"\n")
            require(results[0] == results[1], "different preflight results")
            print(case, "two rejections" if case == "short" else "two unattended runs passed", flush=True)
    require(not lab.card.validate_roms(archive, "110"), "archive changed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--experimental-c22539", action="store_true", required=True)
    parser.add_argument("--stills", type=Path)
    parser.add_argument("--qemu-source", type=Path, help="pinned source for CPU store observations")
    args = parser.parse_args()
    run(args.archive.resolve(), args.binary.resolve(), args.output.resolve(), args.stills, args.qemu_source)
