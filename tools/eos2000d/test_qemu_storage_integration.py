"""Exercise real EOS device code with qtest. The CPU never runs firmware."""
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import unittest

from tools.eos2000d.qemu_probe import Qmp


class StorageIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.binary = str(Path(os.environ["QEMU_DEBUGGER_TEST_BINARY"]).resolve())
        root = TemporaryDirectory(prefix="eos-storage-")
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        self.env = dict(os.environ, QEMU_EOS_WORKDIR=root.name, QEMU_AUDIO_DRV="none")
        for name in ("sd", "ide"):
            with (self.root / name).open("xb") as disk:
                disk.truncate(16 << 20)

    def command(self, model, ide):
        args = [self.binary, "-M", model + ",accel=qtest", "-nodefaults",
                "-display", "none", "-monitor", "none", "-serial", "none",
                "-drive", "file=sd,if=sd,format=raw", "-qtest", "stdio",
                "-qtest-log", os.devnull, "-d", "int"]
        if ide:
            args += ["-drive", "file=ide,if=ide,format=raw"]
        return args

    def start(self, model, ide):
        parent, child = socket.socketpair()
        self.addCleanup(parent.close)
        self.log = (self.root / "devices.log").open("w+b")
        self.addCleanup(self.log.close)
        self.io, remote = socket.socketpair()
        self.addCleanup(self.io.close)
        self.io.settimeout(5)
        with child, remote:
            self.process = subprocess.Popen(
                self.command(model, ide) + ["-chardev", f"socket,id=control,fd={child.fileno()}",
                                            "-mon", "chardev=control,mode=control"],
                stdin=remote, stdout=remote, stderr=self.log, cwd=self.root, env=self.env,
                pass_fds=(child.fileno(),))
        self.addCleanup(self.stop)
        self.monitor = Qmp(parent)
        self.addCleanup(self.monitor.close)
        self.stream = self.io.makefile("rb")
        self.addCleanup(self.stream.close)
        self.assertEqual(len(self.monitor.command("query-block")), 1 + int(ide))

    def stop(self):
        if self.process.poll() is None:
            self.process.kill()
            self.process.wait(timeout=5)

    def finish(self):
        self.monitor.command("quit")
        self.assertEqual(self.process.wait(timeout=5), 0)
        self.log.seek(0)
        return self.log.read()

    def step(self, command):
        self.io.sendall(command.encode() + b"\n")
        reply = self.stream.readline(128).split()
        self.assertEqual(reply[:1], [b"OK"], (command, reply))
        if len(reply) == 2:
            return int(reply[1], 0)

    def identify(self):
        for command in ("writeb 0xc0602006 0xe0", "writeb 0xc060200e 0",
                        "writel 0xc0608040 1", "writel 0xc0201010 0x82",
                        "writel 0xc0201010 0xe3", "writeb 0xc0602007 0xec",
                        "clock_step 1000000"):
            self.step(command)

    def dma(self, command):
        self.step("writel 0xc0608040 0x10000")
        self.step("writel 0xc0500000 0x110000")
        self.step("writel 0xc0500004 512")
        self.step(f"writel 0xc0500010 {command}")
        for _ in range(6):
            self.step("clock_step 1000000")

    def test_sd_only_no_transfer_or_irq_across_reset(self):
        self.start("2000D,firmware=110", False)
        for _ in range(2):
            self.step("writel 0x110000 0x12345678")
            self.identify()
            self.assertEqual(self.step("readl 0xc0201004"), 0)
            for command in ("0x39", "0x3d"):
                self.dma(command)
                for address in ("0xc0500000", "0xc0500004", "0xc0608040", "0xc0602007",
                                "0xc060200e", "0xc0602000", "0xc0201004"):
                    self.assertEqual(self.step(f"readl {address}"), 0, address)
                self.assertEqual(self.step("readl 0x110000"), 0x12345678)
            self.monitor.command("system_reset")
            self.monitor.command("query-status")
        self.assertNotIn(b"trigger int", self.finish())

    def test_110_explicit_cf_compatibility(self):
        self.start("2000D,firmware=110", True)
        self.step("writeb 0xc0602007 0xec")
        self.assertEqual(self.step("readb 0xc0602007") & 8, 8)
        self.assertEqual(self.step("readw 0xc0602000"), 0x848A)
        self.finish()

    def test_50d_identify_dma_and_both_interrupts(self):
        self.start("50D", True)
        self.identify()
        self.assertEqual(self.step("readb 0xc0602007") & 8, 8)
        self.assertEqual(self.step("readl 0xc0201004"), 0x82 << 2)
        self.dma("0x39")
        self.assertEqual(self.step("readl 0xc0500004"), 512)
        self.assertEqual(self.step("readl 0xc0608104"), 4)
        # CFA IDENTIFY DEVICE general configuration word in pinned IDE core.
        self.assertEqual(self.step("readw 0x110000"), 0x848A)
        self.assertEqual(self.step("readl 0xc0201004"), 0xE3 << 2)
        self.finish()

    def test_other_profiles_still_require_a_drive(self):
        for model in ("50D", "2000D,firmware=130"):
            with self.subTest(model=model):
                result = subprocess.run(self.command(model, False), cwd=self.root, env=self.env,
                                        capture_output=True, input=b"", timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"CF init failed", result.stderr)
