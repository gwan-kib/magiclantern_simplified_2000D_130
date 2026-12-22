"""Synthetic controls for the private directory and remount experiment."""
from pathlib import Path
import struct
import tempfile
import unittest

from .qemu_card_probe import check_commands, check_tree, make_fixture


class CardTests(unittest.TestCase):
    def test_never_replaces_existing_file_or_follows_link(self):
        with tempfile.TemporaryDirectory() as name:
            root = Path(name)
            target = root/"untouched"
            target.write_bytes(b"unchanged")
            (root/"sd.img").symlink_to(target)
            with self.assertRaises(FileExistsError):
                make_fixture(root)
            self.assertEqual(target.read_bytes(), b"unchanged")

    def test_volume_checks_reject_wrong_directory_and_fat(self):
        with tempfile.TemporaryDirectory() as name:
            disk = make_fixture(Path(name))
            image = bytearray(disk.read_bytes())
            self.assertEqual(len(image), 64*1024*1024)
            with self.assertRaises(ValueError):
                check_tree(image)
            for sector in (2049, 2175):
                image[sector*512+4:sector*512+12] = b"\xff"*8
            def entry(sector, index, name, cluster):
                start = sector*512 + index*32
                image[start:start+11] = name.encode().ljust(11)
                image[start+11] = 16
                struct.pack_into("<H", image, start+26, cluster)
            entry(2301, 0, "DCIM", 2)
            entry(2301, 1, "MISC", 3)
            entry(2333, 2, "100CANON", 4)
            entry(2333, 3, "EOSMISC", 5)
            for cluster, sector, parent in ((2, 2333, 0), (3, 2337, 0), (4, 2341, 2), (5, 2345, 2)):
                entry(sector, 0, ".", cluster)
                entry(sector, 1, "..", parent)
            check_tree(image)
            for addr in (510, 2048*512, 2175*512+4, 2301*512, 2341*512+58, len(image)-1):
                with self.subTest(byte=addr), self.assertRaises(ValueError):
                    image[addr] ^= 1
                    try:
                        check_tree(image)
                    finally:
                        image[addr] ^= 1

    def test_reject_write_on_remount_or_incomplete_command(self):
        def command(cmd, sector):
            arg = sector*512
            return [dict(module="SDIO", operation="write", address="0xC0C00024",
                         value=((cmd | 0x40) << 8) | (arg >> 24)),
                    dict(module="SDIO", operation="write", address="0xC0C00020",
                         value=((arg & 0xffffff) << 8) | 1)]
        reads = [0, 2048, 2048, 2049, 2113, 2301, 2333, 2341, 2337, 2345]
        rows = [word for n in reads for word in command(18, n)]
        self.assertEqual(check_commands(rows, True), (10, 0))
        for bad in (rows[:-1], rows[1:], rows + command(25, 2049), rows[:2] + rows,
                    rows + command(17, 0)):
            with self.assertRaises(ValueError):
                check_commands(bad, True)
