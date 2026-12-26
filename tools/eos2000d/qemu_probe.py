#!/usr/bin/env python3
"""Bounded private 2000D.110 QEMU probes using hardware debugger breakpoints.

Results contain private firmware disassembly/memory. Keep --log-dir outside Git.
A successful probe/smoke result proves init-task entry, not a complete boot.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
from pathlib import Path
import socket
import struct
import subprocess
from contextlib import ExitStack, contextmanager
import time

try:
    from . import qemu_flash_trace, qemu_task_trace
    from .qemu_smoke import STARTUP_110_PCS
    from .qemu_workdir import validate_roms
except ImportError:
    import qemu_flash_trace
    import qemu_task_trace
    from qemu_smoke import STARTUP_110_PCS
    from qemu_workdir import validate_roms


@contextmanager
def debugger_channels():
    """Private, connected QMP and RSP endpoints. No listener or pathname."""
    with ExitStack() as stack:
        monitor, remote_monitor = socket.socketpair()
        stack.enter_context(monitor)
        stack.enter_context(remote_monitor)
        debugger, remote_debugger = socket.socketpair()
        stack.enter_context(debugger)
        stack.enter_context(remote_debugger)
        options = [
            "-chardev", f"socket,id=obsqmp,fd={remote_monitor.fileno()}",
            "-mon", "chardev=obsqmp,mode=control",
            "-chardev", f"socket,id=obsrsp,fd={remote_debugger.fileno()}",
            "-gdb", "chardev:obsrsp",
        ]
        yield options, (remote_monitor, remote_debugger), monitor, debugger


def connect(endpoint):
    if isinstance(endpoint, socket.socket):
        endpoint.settimeout(4)
        return endpoint
    sock = socket.socket(socket.AF_UNIX)
    try:
        sock.settimeout(4)
        sock.connect(str(endpoint))
        return sock
    except BaseException:
        sock.close()
        raise


class Qmp:
    def __init__(self, path: Path | socket.socket):
        self.sock = connect(path)
        self.stream = self.sock.makefile("rwb")
        try:
            if "QMP" not in json.loads(self.stream.readline()):
                raise ValueError("invalid QMP greeting")
            self.command("qmp_capabilities")
        except BaseException:
            self.close()
            raise

    def command(self, name: str, arguments=None):
        request = {"execute": name}
        if arguments:
            request["arguments"] = arguments
        self.stream.write(json.dumps(request).encode() + b"\n")
        self.stream.flush()
        while True:
            line = self.stream.readline()
            if not line:
                raise EOFError("QMP connection closed")
            reply = json.loads(line)
            if "return" in reply:
                return reply["return"]
            if "error" in reply:
                raise RuntimeError(reply["error"])

    def registers(self):
        return self.command("human-monitor-command", {"command-line": "info registers"})

    def close(self):
        self.stream.close()
        self.sock.close()


class Gdb:
    """Small RSP client for stops/registers/memory; never writes firmware bytes."""
    # Immutable initial state also works for socket-pair test fixtures.
    _buffer = b""
    _cursor = 0

    def __init__(self, path: Path | socket.socket):
        self.sock = connect(path)

    def receive(self, deadline=None, *, wait_for_stop=False):
        deadline = time.monotonic() + 4 if deadline is None else deadline

        def read_byte():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise socket.timeout("GDB receive deadline exceeded")
            # Bulk reads avoid one syscall per byte in long scheduler traces.
            # Keep bytes beyond this reply for the next packet. Deadlines,
            # size bounds and checksum checks still apply to every packet.
            if self._cursor == len(self._buffer):
                self.sock.settimeout(remaining)
                self._buffer = self.sock.recv(4096)
                self._cursor = 0
                if not self._buffer:
                    raise EOFError("GDB packet truncated or connection closed")
            self._cursor += 1
            return self._buffer[self._cursor-1:self._cursor]

        try:
            while read_byte() != b"$":
                pass
        except socket.timeout:
            if wait_for_stop:
                return None
            raise
        if wait_for_stop:
            # A sample boundary only limits waiting for the first byte. Once
            # started, finish this packet under a separate, absolute deadline.
            # Interrupting midway desynchronizes the next reply.
            deadline = time.monotonic() + 4
        data = bytearray()
        while True:
            char = read_byte()
            if char == b"#":
                break
            # Pinned qemu-eos gdbstub.c advertises PacketSize=1000 (hex).
            if len(data) >= 4096:
                raise ValueError("GDB packet exceeds supported 4096-byte limit")
            data.extend(char)
        checksum = read_byte() + read_byte()
        if checksum != f"{sum(data) % 256:02x}".encode():
            raise ValueError("GDB checksum mismatch")
        self.sock.settimeout(4)
        try:
            self.sock.sendall(b"+")
        except BrokenPipeError as exc:
            raise EOFError("GDB peer closed before reply acknowledgement") from exc
        return data.decode("ascii")

    def command(self, text):
        data = text.encode("ascii")
        self.sock.sendall(b"$" + data + b"#" + f"{sum(data) % 256:02x}".encode())
        return self.receive()

    def resume(self):
        self.sock.sendall(b"$c#63")

    def interrupt(self):
        self.sock.settimeout(4)
        self.sock.sendall(b"\x03")
        return self.receive()

    def memory(self, address, size):
        data = bytes.fromhex(self.command(f"m{address:x},{size:x}"))
        if len(data) != size:
            raise ValueError("short GDB memory reply")
        return data


def arm_register(packet: str, index: int) -> int:
    if len(packet) < 16 * 8:
        raise ValueError("incomplete ARM core register packet")
    return int.from_bytes(bytes.fromhex(packet[index * 8:(index + 1) * 8]), "little")


def verify_ram_copy(debugger: Gdb, rom: bytes) -> dict:
    # Canonical ROM1 startup literals at FE0C00DC..FE0C00E8; end is exclusive.
    source, destination, end, bss_end = struct.unpack_from("<4I", rom, 0xC00DC)
    offset = source & 0x1FFFFFF
    if end <= destination or offset + end - destination > len(rom):
        raise ValueError("invalid ROM-to-RAM copy bounds")
    chunks = []
    for address in range(destination, end, 1024):
        size = min(1024, end - address)
        chunk = debugger.memory(address, size)
        if len(chunk) != size:
            raise ValueError(f"incomplete RAM read at {address:#x}: expected {size}, got {len(chunk)}")
        chunks.append(chunk)
    data = b"".join(chunks)
    return {
        "source": hex(source), "destination": hex(destination), "end": hex(end),
        "bss_end": hex(bss_end), "size": len(data),
        "ram_sha256": hashlib.sha256(data).hexdigest(),
        "matches_rom_source": data == rom[offset:offset + end - destination],
    }


# Read-only observations. Ordinal progress is validated independently.
RESET_STOPS = (0xFFFF0000, 0xFFFF0040, 0xFFFF017C, 0x00100000, 0x00100028,
               0x001028DC, 0x0010297C, 0x00102980, 0x0010002C)


# JP51 reset request, status checks, error path, and semaphore constructor.
JPEG_STOPS = (0xFE29F248, 0xFE29F254, 0xFE29F26C, 0xFE29F1A8, 0xFE29F1B4,
              0xFE29F278, 0xFE29F27C, 0xFE29F280, 0xFE423DF8, 0xFE423E00,
              0xFE423EB8, 0xFE423ED0, 0xFE2A08A0, 0xFE2A08DC, 0xFE29F150,
              0xFE29F290, 0xFE29F298, 0xFE29F428, 0xFE29F43C, 0xFE29F448)


def compare_window(debugger, rom, address, offset, size):
    """Bind the guest reset and copied GPIO code to the original ROM bytes."""
    if not (0 <= offset < offset + size <= len(rom) and
            0 <= address < address + size <= 1 << 32):
        raise ValueError("invalid ROM1 comparison range")
    data = b"".join(debugger.memory(address + i, min(1024, size - i))
                    for i in range(0, size, 1024))
    if data != rom[offset:offset + size]:
        raise ValueError(f"ROM1 comparison failed at {address:#x}")
    return dict(address=address, offset=offset, size=size,
                sha256=hashlib.sha256(data).hexdigest())


def resource_list(debugger, queue):
    """Bounded, read-only traversal of Canon's resource descriptors."""
    item = qemu_task_trace.u32(debugger.memory(queue + 4, 4))
    pools, seen = [], set()
    while item != queue:
        if (item & 3 or not 0x1900 <= item <= 0x1000000 - 28 or
                item in seen or len(pools) >= 32):
            raise ValueError("unexpected resource list")
        node = debugger.memory(item, 28)
        seen.add(item)
        pools.append([qemu_task_trace.u32(node, off) for off in (12, 16, 24)])
        item = qemu_task_trace.u32(node, 4)
    return pools


def probe(args, repeat: int) -> dict:
    root = args.root.resolve()
    directory = args.log_dir.resolve() / f"{args.mode}-{repeat}"
    directory.mkdir(parents=True, exist_ok=False)
    rom = (root / "2000D/110/ROM1.BIN").read_bytes()
    result = {
        "schema_version": 1, "firmware": "110", "mode": args.mode,
        "repeat": repeat, "rom1_sha256": hashlib.sha256(rom).hexdigest(),
        "timeout_seconds": args.timeout, "stages": [],
    }
    task_trace = getattr(args, "task_trace", False)
    trace_limit = getattr(args, "trace_limit", None)
    memory_observer = getattr(args, "memory_observer", None)
    sample_interval = getattr(args, "sample_interval", 0)
    debugger = monitor = process = None
    with debugger_channels() as (options, peers, qmp, rsp):
        selector = "110" + (";start=main" if args.start_main else "")
        if args.reset_window:
            selector += ";reset-window=rom1"
            result["experimental_reset_window"] = "rom1"
        if args.low_vectors:
            selector += ";vectors=low"
        if args.flash_id:
            selector += ";flash-id=" + args.flash_id
            result["experimental_flash_id"] = args.flash_id
        if args.ram_layout:
            selector += ";ram-layout=512m"
            result["experimental_ram_layout"] = True
        if args.jp51_init:
            selector += ";jp51=init"
            result["experimental_jp51"] = True
        if args.display_control:
            selector += ";display=control"
            result["experimental_display"] = True
        if getattr(args, "ml_loader", False):
            selector += ";ml-loader=1"
            result["experimental_ml_loader"] = True
        poweron = getattr(args, "poweron", None)
        lab = getattr(args, "lab", None)
        if poweron is not None and (lab is not None or not args.reset_window or not args.display_control):
            raise ValueError("invalid preflight profile")
        if lab is not None:
            selector += ";ml-lab=1"
        cf = [] if args.sd_only else ["-drive", f"file={root}/cf.img,if=ide,format=raw"]
        result["sd_only"] = args.sd_only
        command = [str(args.binary.resolve()), "-M", f"2000D,firmware={selector}",
                   *cf,
                   "-drive", f"file={root}/sd.img,if=sd,format=raw",
                   "-serial", f"file:{directory}/serial.log", "-display", "none",
                   "-monitor", "none", "-d", "in_asm,io,int,guest_errors",
                   "-D", str(directory / "trace.log"), "-S", *options]
        if args.reset_window and not task_trace:
            command[command.index("-d") + 1] += ",mpu"
        if task_trace:
            command[command.index("-d") + 1] += ",tasks,mpu"
            result["task_trace_classification"] = "QEMU + Experiment; observation fields only"
        if lab is not None:
            command.extend(lab.device())
        if poweron is not None:
            command.extend(poweron.device())
        result["command"] = command
        environment = os.environ.copy()
        environment["QEMU_EOS_WORKDIR"] = str(root)
        with (directory / "output.log").open("wb") as output:
            try:
                process = subprocess.Popen(command, env=environment, stdout=output,
                                           stderr=subprocess.STDOUT, cwd=args.binary.resolve().parent,
                                           pass_fds=tuple(s.fileno() for s in peers))
                for peer in peers:
                    peer.close()
                monitor, debugger = Qmp(qmp), Gdb(rsp)
                debugger.command("?")
                result["initial_registers"] = monitor.registers()
                if poweron is not None and "R15=00C80000" not in result["initial_registers"].upper():
                    raise ValueError("QEMU did not select preflight entry")
                addresses = set(int(pc, 16) for pc in STARTUP_110_PCS) | set(args.stop_at) | set(args.watch_at)
                flash_pcs = set(qemu_flash_trace.TRACE_PCS) if args.flashif_trace else set()
                if args.reset_window:
                    addresses.update(RESET_STOPS)
                    addresses.update((0xFE127444, 0xFE127384, 0xFE0C1B80, 0xFE174BC8, 0xFE174F30))
                    if args.flashif_trace:
                        flash_pcs.update(qemu_flash_trace.RESET_MMIO_PCS)
                if args.ram_layout:
                    addresses.update(JPEG_STOPS)
                    addresses.update((0xFE2B9CF8, 0xFE2B9CFC))
                addresses.update(flash_pcs)
                if task_trace:
                    addresses.update(qemu_task_trace.TRACE_PCS)
                    addresses.add(0x3CBC)
                addresses.add(0xFE0C3B34)  # Startup pointer literal, not an expected instruction.
                for address in addresses:
                    if debugger.command(f"Z1,{address:x},4") != "OK":
                        raise RuntimeError(f"Cannot set hardware breakpoint at {address:#x}")
                deadline = time.monotonic() + args.timeout
                debugger.resume()
                next_sample = time.monotonic() + sample_interval
                while True:
                    # Prefer the next natural stop. Only interrupt a quiet
                    # guest if a sample is overdue by at least 50 ms.
                    until = min(deadline, next_sample + .05) if sample_interval else deadline
                    stop = debugger.receive(until, wait_for_stop=True)
                    requested = stop is None
                    if requested:
                        stop = debugger.interrupt()
                        if time.monotonic() >= deadline:
                            result["bounded_stop"] = True
                            break
                    packet = debugger.command("g")
                    pc = arm_register(packet, 15)
                    if sample_interval and time.monotonic() >= next_sample:
                        sample = qemu_task_trace.capture(debugger, packet, arm_register, "sample")
                        sample["step"] = result.get("task_events", 0) + 1
                        result["task_events"] = sample["step"]
                        with (directory / "tasks.jsonl").open("a") as stream:
                            stream.write(json.dumps(sample) + "\n")
                        next_sample = time.monotonic() + sample_interval
                    if requested and stop.startswith(("S02", "T02")):
                        # SIGINT can land exactly at an armed breakpoint.
                        # Leave it armed and let the guest report SIGTRAP.
                        debugger.resume()
                        continue
                    if not stop.startswith(("S05", "T05")):
                        raise RuntimeError(f"Unexpected debugger stop: {stop}")
                    task_event = (qemu_task_trace.capture(debugger,packet,arm_register)
                                  if task_trace and pc in qemu_task_trace.TRACE_PCS else None)
                    if (lab is not None or poweron is not None) and task_event and task_event["operation"] == "created-tcb":
                        task_event["initial_frame"] = qemu_task_trace.initial_frame(debugger, task_event["created"])
                    trace_event = None
                    if pc == 0xFE0C0000 and args.reset_window:
                        for early in flash_pcs & qemu_flash_trace.RESET_MMIO_PCS:
                            if early not in args.watch_at and early not in args.stop_at:
                                if debugger.command(f"z1,{early:x},4") != "OK":
                                    raise RuntimeError("cannot remove early FlashIF breakpoint")
                                addresses.discard(early)
                        flash_pcs.difference_update(qemu_flash_trace.RESET_MMIO_PCS)
                    if pc in flash_pcs:
                        psr = re.search(r"PSR=([0-9a-fA-F]+)", monitor.registers())
                        if not psr:
                            raise RuntimeError("Cannot read ARM condition flags")
                        trace_event = qemu_flash_trace.capture(debugger, packet, arm_register,
                                                              int(psr.group(1), 16))
                    if (pc in [int(p, 16) for p in STARTUP_110_PCS] or pc in args.watch_at or pc in args.stop_at
                            or (pc not in qemu_task_trace.TRACE_PCS and
                                pc not in flash_pcs)):
                        result["stages"].append({"pc": f"0x{pc:08X}", "stop": stop,
                                                 "registers": monitor.registers()})
                    if args.reset_window and pc == 0xFFFF0000:
                        result["reset_copy"] = compare_window(debugger, rom, pc, 0x10000, 0x10000)
                    if args.reset_window and pc == 0x100000:
                        result["gpio_copy"] = compare_window(debugger, rom, pc, 0x110CC, 0x2980)
                    if args.ram_layout and pc == 0xFE423DF8:
                        result["jpeg_semaphore"] = qemu_task_trace.u32(debugger.memory(0x3F054, 4))
                    if args.reset_window and pc == 0xFE174BC8:
                        result["pool_lists"] = {
                            hex(offset): resource_list(debugger, 0x5C09C + offset)
                            for offset in range(0x18, 0x48, 8)
                        }
                    if args.reset_window and pc == 0xFE0C1B80:
                        result["pool_header"] = [
                            qemu_task_trace.u32(debugger.memory(addr, 4))
                            for addr in (0x35858, 0x2D001C, 0x2D0010, 0x2D000C,
                                         0x2D0060, 0xCFFFF4, 0xCFFFFC)]
                    if pc == 0xFE0C3A38:
                        result["ram_copy"] = verify_ram_copy(debugger, rom)
                        result["vectors_at_cstart"] = debugger.memory(0, 0x38).hex()
                        if lab is not None:
                            result["lab"] = lab.run(debugger, monitor, result, packet)
                            if result["lab"]["rejected"]:
                                break
                    if memory_observer is not None:
                        memory_observer(debugger, pc, packet, result)
                    if pc in args.stop_at or (task_trace and pc == 0x3CBC):
                        result["stop_address"] = f"0x{pc:08X}"
                        if pc == 0x3CBC:
                            result["assertion"] = qemu_task_trace.assertion_capture(debugger, packet, arm_register)
                        sp = arm_register(packet, 13)
                        result["stack_at_stop"] = debugger.memory(sp, 0x80).hex()
                        break
                    if pc not in addresses:
                        raise RuntimeError(f"Unexpected breakpoint PC: {pc:#x}")
                    debugger.command(f"z1,{pc:x},4")
                    if trace_event is not None or task_event is not None:
                        stepped = debugger.command("s")
                        if not stepped.startswith(("S05", "T05")):
                            raise RuntimeError(f"Unexpected single-step stop: {stepped}")
                        after = debugger.command("g")
                        after_pc = arm_register(after, 15)
                        if after_pc != (pc + 4) & 0xFFFFFFFF:
                            raise RuntimeError(f"Trace step interrupted at {after_pc:#x}")
                        if task_event is not None:
                            if task_event["operation"] == "switch":
                                pointer=qemu_task_trace.u32(debugger.memory(qemu_task_trace.CURRENT_SLOT,4))
                                if f"0x{pointer:08X}" != task_event["new"]["pointer"]:
                                    raise RuntimeError("scheduler pointer did not match stepped switch")
                                task_event["committed_pointer"]=f"0x{pointer:08X}"
                            if task_event["operation"] == "irq-reason":
                                reason = arm_register(after, 4)
                                task_event.update(reason=reason, irq=reason // 4)
                            if task_event["operation"] == "gpio-read":
                                task_event["value"] = arm_register(after, 2)
                            task_event["step"]=result.get("task_events",0)+1
                            result["task_events"]=task_event["step"]
                            with (directory/"tasks.jsonl").open("a") as stream:
                                stream.write(json.dumps(task_event)+"\n")
                        if trace_event is not None and trace_event["operation"] == "read":
                            trace_event["value"] = arm_register(after, trace_event["register"])
                        if trace_event is not None:
                            trace_event["step"] = result.get("flashif_events", 0) + 1
                            result["flashif_events"] = trace_event["step"]
                            with (directory / "flashif.jsonl").open("a") as stream:
                                stream.write(json.dumps(trace_event) + "\n")
                        if debugger.command(f"Z1,{pc:x},4") != "OK":
                            raise RuntimeError("Cannot restore trace breakpoint")
                    if task_event and trace_limit and trace_limit(task_event):
                        result["bounded_stop"] = True
                        result["post_startup_ticks"] = trace_limit.ticks
                        break
                    if time.monotonic() >= deadline:
                        result["bounded_stop"] = True
                        break
                    debugger.resume()
                result["final_registers"] = monitor.registers()
                for address in [0, 0x5254, 0x29898]:
                    result[f"memory_{address:08x}"] = debugger.memory(address, 0x80).hex()
                monitor.command("quit")
                result["returncode"] = process.wait(timeout=4)
            except Exception as error:
                result["error"] = str(error)
            finally:
                if process is not None and process.poll() is None:
                    process.kill()
                    result["returncode"] = process.wait(timeout=4)
                if debugger:
                    debugger.sock.close()
                if monitor:
                    monitor.close()
    if args.flashif_trace and not result.get("error"):
        try:
            events = [json.loads(line) for line in (directory / "flashif.jsonl").read_text().splitlines()]
            result["flashif_mmio_coverage"] = qemu_flash_trace.check_mmio_coverage(
                events, (directory / "output.log").read_text(errors="replace"))
        except (OSError, ValueError) as error:
            result["error"] = str(error)
    (directory / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({"result": str(directory / "result.json"),
                      "stages": [stage["pc"] for stage in result["stages"]],
                      "error": result.get("error")}), flush=True)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="private QEMU workdir")
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--log-dir", required=True, type=Path, help="private results directory outside Git")
    parser.add_argument("--display-control", action="store_true",
                        help="experimental BASIC control readback after display programming")
    parser.add_argument("--ml-loader", action="store_true",
                        help="opt-in two-address cache-hack ROM patch-write experiment")
    parser.add_argument("--jp51-init", action="store_true",
                        help="experimental JP51 mode-7 initialization after buffer programming")
    parser.add_argument("--ram-layout", action="store_true",
                        help="experimental RAM backing for the observed Canon pools and LV_WORK in the reset-window C2 experiment")
    parser.add_argument("--reset-window", action="store_true",
                        help="experimental 110 reset with the ROM1 +0x10000 vector block")
    parser.add_argument("--sd-only", action="store_true", help="omit dummy CF for the patched 110 model")
    parser.add_argument("--start-main", action="store_true")
    parser.add_argument("--flash-id", choices=["c22539", "20bb19", "010219"],
                        help="explicit hypothetical JEDEC identity; not a physical T7 fact")
    parser.add_argument("--watch-at", action="append", type=lambda value: int(value, 0), default=[],
                        help="record registers at an additional PC and continue")
    parser.add_argument("--task-trace", action="store_true", help="private read-only scheduler/task observations")
    parser.add_argument("--sample-interval", type=float, default=0, help="periodic debugger sampling in seconds; zero disables")
    parser.add_argument("--flashif-trace", action="store_true",
                        help="private register/width/command trace for the canonical flash path")
    parser.add_argument("--low-vectors", action="store_true")
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--timeout", type=float, default=3)
    parser.add_argument("--stop-at", action="append", type=lambda value: int(value, 0), default=[])
    args = parser.parse_args()
    if args.display_control and not args.jp51_init:
        parser.error("--display-control requires --jp51-init")
    if args.jp51_init and not args.ram_layout:
        parser.error("--jp51-init requires --ram-layout")
    if args.ram_layout and not (args.reset_window and args.flash_id == "c22539"):
        parser.error("--ram-layout requires --reset-window and --flash-id c22539")
    if args.reset_window and (args.start_main or args.low_vectors):
        parser.error("--reset-window is a separate reset-only experiment")
    if not math.isfinite(args.sample_interval) or args.sample_interval < 0 or (args.sample_interval and not args.task_trace):
        parser.error("sample interval must be nonnegative and requires --task-trace")
    extended = args.reset_window or (args.start_main and args.low_vectors)
    if args.flash_id in ("20bb19", "010219") and not args.reset_window:
        parser.error("alternate flash IDs require --reset-window")
    if args.task_trace and not (extended and args.flash_id):
        parser.error("--task-trace requires a reset-window ID or direct main and low vectors with C2")
    if args.flashif_trace and not extended:
        parser.error("--flashif-trace requires --reset-window or both --start-main and --low-vectors")
    if args.low_vectors and not args.start_main:
        parser.error("--low-vectors requires --start-main")
    if args.repeat < 1 or not math.isfinite(args.timeout) or args.timeout <= 0:
        parser.error("repeat and timeout must be positive")
    if args.log_dir.resolve().is_relative_to(Path(__file__).resolve().parents[2]):
        parser.error("private firmware traces must stay outside the repository")
    errors = validate_roms(args.root, "110")
    if errors:
        parser.error("; ".join(errors))
    args.mode = "low-vectors" if args.low_vectors else "main" if args.start_main else "reset"
    if args.reset_window:
        args.mode = "reset-window"
        # Stop on Canon assertions and reset errors. With the provisional
        # 256 MiB backing, never let the first unbacked pool write execute.
        args.stop_at.extend((0x3CBC, 0xFFFF06D0))
        if not args.ram_layout:
            args.stop_at.append(0xFE2B9CF8)
        if args.jp51_init:
            # Avoid an unbounded native log from the pinned BASIC poll.
            if args.display_control:
                args.watch_at.extend((0xFE2AA948, 0xFE2AA98C))
            else:
                args.stop_at.append(0xFE2AA948)
    results = [probe(args, repeat) for repeat in range(1, args.repeat + 1)]
    return 1 if any(result.get("error") for result in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())
