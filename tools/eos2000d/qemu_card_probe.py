"""Test Canon directory creation and remount on two disposable QEMU images.

Private 2000D.110 experiment only. No device, existing disk file, boot program,
payload or camera input is accepted. See docs/2000D-110/reset-window.md.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

from .qemu_flash_trace import check_mmio_coverage
from .qemu_reset_report import POOL_LISTS, check_stops, check_wire, require
from .qemu_task_report import parse_mmio
from .qemu_workdir import prepare, validate_roms

SECTOR = 512
SECTORS = 131072
START = 2048
FAT = START + 1
FAT_LEN = 126
ROOT = FAT + 2 * FAT_LEN
DATA = ROOT + 32
BLANK_HASH = "d1d920b8b7206e834ae9756a1e99ae3d83cf5af954159e47c03e3da72d8f57bd"
STOP = "0xFE0D3D98"
EXPECTED = ("0xFE2AA948", "0xFE2AA98C", "0xFE0CC4E8", "0xFE27D9B8", "0xFE0D3D84", STOP)


def headers():
    """Fixed inactive partition, 2 KiB clusters, two FATs and 512 root slots."""
    mbr, bpb = bytearray(SECTOR), bytearray(SECTOR)
    struct.pack_into("<B3sB3sII", mbr, 446, 0, bytes.fromhex("202100"), 6,
                     bytes.fromhex("282008"), START, SECTORS - START)
    bpb[:11] = bytes.fromhex("eb3c90") + b"MSDOS5.0"
    struct.pack_into("<HBHBHHBHHHII", bpb, 11, SECTOR, 4, 1, 2, 512, 0, 0xF8,
                     FAT_LEN, 63, 255, START, SECTORS - START)
    struct.pack_into("<BBBI11s8s", bpb, 36, 0x80, 0, 0x29, 0x110432, b"NO NAME    ", b"FAT16   ")
    mbr[510:] = bpb[510:] = bytes.fromhex("55aa")
    return mbr, bpb


def make_fixture(work):
    """Create only a new regular sd.img under our temporary directory."""
    mbr, bpb = headers()
    path = work / "sd.img"
    with path.open("xb") as disk:
        disk.truncate(SECTORS * SECTOR)
        for offset, block in ((0, mbr), (START, bpb), (FAT, bytes.fromhex("f8ffffff")),
                              (FAT + FAT_LEN, bytes.fromhex("f8ffffff"))):
            disk.seek(offset * SECTOR)
            disk.write(block)
    require(hashlib.sha256(path.read_bytes()).hexdigest() == BLANK_HASH, "wrong initial fixture")
    return path


def check_tree(image):
    """Check the entire expected FAT16 layout, excluding directory timestamps."""
    require(len(image) == SECTORS * SECTOR, "image size changed")
    mbr, bpb = headers()
    require(image[:SECTOR] == mbr and image[START*SECTOR:FAT*SECTOR] == bpb,
            "partition or volume header changed")
    require(image.count(0, SECTOR, START*SECTOR) == (START-1)*SECTOR,
            "unexpected data before partition")
    expected = struct.pack("<6H", 0xFFF8, *([0xFFFF]*5)).ljust(FAT_LEN * SECTOR, b"\0")
    for offset in (FAT, FAT + FAT_LEN):
        require(image[offset*SECTOR:(offset+FAT_LEN)*SECTOR] == expected, "unexpected FAT allocation")
    for cluster, entries in (
        (0, [("DCIM", 2), ("MISC", 3)]),
        (2, [(".", 2), ("..", 0), ("100CANON", 4), ("EOSMISC", 5)]),
        (3, [(".", 3), ("..", 0)]),
        (4, [(".", 4), ("..", 2)]),
        (5, [(".", 5), ("..", 2)]),
    ):
        start = (ROOT if not cluster else DATA + (cluster - 2)*4) * SECTOR
        end = start + (32 if not cluster else 4)*SECTOR
        for i, (name, target) in enumerate(entries):
            slot = image[start + 32*i:start + 32*(i+1)]
            require(slot[:11] == name.encode().ljust(11) and slot[11] == 16 and
                    slot[20:22] == b"\0\0" and struct.unpack_from("<HI", slot, 26) == (target, 0),
                    f"unexpected FAT directory entry for {name}")
        require(not any(image[start+32*len(entries):end]), "unexpected directory contents")
    empty = (DATA + 16)*SECTOR
    require(image.count(0, empty) == len(image)-empty, "unexpected user data on virtual disk")


def check_commands(rows, remount):
    """Decode SD request pairs as in pinned qemu-eos sdio_send_command."""
    pending = None
    reads, writes = [], []
    for row in rows:
        if row["module"] != "SDIO" or row["operation"] != "write":
            continue
        if row["address"] == "0xC0C00024":
            require(pending is None, "duplicate SD command high word")
            pending = row["value"]
        if row["address"] == "0xC0C00020":
            require(pending is not None, "missing SD command high word")
            command = (pending >> 8) & ~0x40
            byte_offset = ((pending & 255) << 24) | (row["value"] >> 8)
            pending = None
            if command not in (17, 18, 24, 25):
                continue
            require(command in (18, 25) and byte_offset % SECTOR == 0, "unexpected SD data request")
            (reads if command == 18 else writes).append(byte_offset // SECTOR)
    require(pending is None, "truncated SD command")
    expected = [0, START, START, FAT, FAT + 64, ROOT]
    if remount:
        expected += [DATA, DATA + 8, DATA + 4, DATA + 12]
    require(reads == expected, "different SD read sequence")
    created = [s for parent, child in ((ROOT, DATA), (ROOT, DATA+4), (DATA, DATA+8), (DATA, DATA+12))
               for s in (parent, child, FAT, FAT + FAT_LEN)]
    require(writes == ([] if remount else created), "different SD write sequence")
    return len(reads), len(writes)


def boot(binary, work, logs, remount):
    command = [sys.executable, "-m", "tools.eos2000d.qemu_probe", str(work),
               "--binary", str(binary), "--log-dir", str(logs), "--sd-only",
               "--reset-window", "--flashif-trace", "--flash-id", "c22539",
               "--ram-layout", "--jp51-init", "--display-control",
               "--watch-at", EXPECTED[2], "--watch-at", EXPECTED[3],
               "--watch-at", EXPECTED[4], "--stop-at", STOP, "--repeat", "1", "--timeout", "55"]
    subprocess.run(command, check=True, stdout=subprocess.DEVNULL)
    folder = logs / "reset-window-1"
    result = json.loads((folder/"result.json").read_text())
    regs = check_stops(result)
    require(result.get("stop_address") == STOP and result.get("pool_lists") == POOL_LISTS and
            not result.get("bounded_stop") and "assertion" not in result and
            tuple(s["pc"] for s in result["stages"][-len(EXPECTED):]) == EXPECTED and
            "R01=00000000" in regs[EXPECTED[0]], "missing ordered GUI, playback and Startup exit")
    native = (folder/"output.log").read_text(errors="replace")
    trace = [json.loads(line) for line in (folder/"flashif.jsonl").read_text().splitlines()]
    require(len(trace) == result["flashif_events"] and
            check_mmio_coverage(trace, native) == result["flashif_mmio_coverage"] == 377,
            "incomplete FlashIF evidence")
    rows = parse_mmio(native)
    check_wire(rows)
    return check_commands(rows, remount)


def run(archive, binary, output):
    errors = validate_roms(archive, "110")
    require(not errors, ", ".join(errors))
    require(binary.is_file(), "missing QEMU executable")
    require(not output.is_relative_to(Path(__file__).resolve().parents[2]),
            "private logs must stay outside the repository")
    output.mkdir(mode=0o700, parents=True, exist_ok=False)
    for i in (1, 2):
        with tempfile.TemporaryDirectory(dir=output) as folder:
            work = Path(folder)
            prepare(work, True, False, "110", sd_only=True)
            relative = Path("2000D/110/ROM1.BIN")
            (work/relative).symlink_to((archive/relative).resolve(strict=True))
            disk = make_fixture(work)
            first = boot(binary, work, output/f"create-{i}", False)
            before = disk.read_bytes()
            check_tree(before)
            second = boot(binary, work, output/f"remount-{i}", True)
            require(disk.read_bytes() == before, "virtual volume changed on remount")
            print(f"Trial {i} passed. SD read/write requests {first} then {second}. Image unchanged on remount.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="private root containing 2000D/110/ROM1.BIN only")
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path, help="new private log directory")
    parser.add_argument("--experimental-c22539", required=True, action="store_true",
                        help="enable all five reset-window experiments, including hypothetical C2/25/39")
    args = parser.parse_args()
    try:
        run(args.archive.resolve(), args.binary.resolve(), args.output.resolve())
    except (ValueError, KeyError, TypeError, OSError, IndexError, struct.error, subprocess.CalledProcessError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
