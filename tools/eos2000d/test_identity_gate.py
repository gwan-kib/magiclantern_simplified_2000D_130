import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.eos2000d import identity_gate
from tools.eos2000d.port_policy import validate_110

ROOT = Path(__file__).resolve().parents[2]


class ManifestIdentityTests(unittest.TestCase):
    def test_repository_manifest_is_exact_110_identity(self):
        self.assertEqual(identity_gate.validate_manifest(identity_gate.DEFAULT_MANIFEST), [])
        manifest = json.loads(identity_gate.DEFAULT_MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(manifest["target"]["model_id"], "0x432")
        self.assertEqual(manifest["target"]["firmware"], "1.1.0")
        rom = manifest["images"]["ROM1.BIN"]
        self.assertEqual(rom["actual_sha256"], identity_gate.ROM_SHA256)
        self.assertEqual(rom["size_bytes"], identity_gate.ROM_SIZE)

    def test_wrong_manifest_is_rejected(self):
        manifest = json.loads(identity_gate.DEFAULT_MANIFEST.read_text(encoding="utf-8"))
        manifest["target"]["model_id"] = "0x800d"
        manifest["target"]["firmware"] = "1.3.0"
        manifest["images"]["ROM1.BIN"]["actual_sha256"] = "0" * 64
        manifest["images"]["ROM1.BIN"]["size_bytes"] = 1024
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            errors = identity_gate.validate_manifest(path)
        self.assertEqual(len(errors), 4, errors)

    def test_synthetic_exact_identity_passes_only_with_exact_values(self):
        data = b"exact synthetic ROM bytes"
        digest = __import__("hashlib").sha256(data).hexdigest()
        manifest = {
            "target": {"model_id": "0x432", "firmware": "1.1.0"},
            "images": {"ROM1.BIN": {"size_bytes": len(data), "actual_sha256": digest}},
        }
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            mp, rp = folder / "manifest.json", folder / "ROM1.BIN"
            mp.write_text(json.dumps(manifest), encoding="utf-8")
            rp.write_bytes(data)
            with mock.patch.multiple(identity_gate, ROM_SHA256=digest, ROM_SIZE=len(data)):
                self.assertEqual(identity_gate.validate_identity(
                    mp, "0x432", "1.1.0", rp), [])
                self.assertTrue(identity_gate.validate_identity(mp, "0x800d", "1.1.0", rp))
                self.assertTrue(identity_gate.validate_identity(mp, "0x432", "1.3.0", rp))
                rp.write_bytes(data + b"x")
                self.assertTrue(identity_gate.validate_identity(mp, "0x432", "1.1.0", rp))
                self.assertTrue(identity_gate.validate_identity(mp, "0x432", "1.1.0", None))


class IdentityGateCliTests(unittest.TestCase):
    def run_gate(self, *args):
        return subprocess.run(
            [sys.executable, "-m", "tools.eos2000d.identity_gate", *args],
            cwd=ROOT, capture_output=True, text=True)

    def test_cli_refuses_other_identity_and_wrong_rom(self):
        with tempfile.TemporaryDirectory() as temp:
            rom = Path(temp) / "ROM1.BIN"
            rom.write_bytes(b"wrong")
            bad_model = self.run_gate("--model", "0x800d", "--firmware", "1.1.0", "--rom", str(rom))
            bad_fw = self.run_gate("--model", "0x432", "--firmware", "1.3.0", "--rom", str(rom))
            bad_rom = self.run_gate("--model", "0x432", "--firmware", "1.1.0", "--rom", str(rom))
        self.assertNotEqual(bad_model.returncode, 0)
        self.assertIn("refused model", bad_model.stdout)
        self.assertNotEqual(bad_fw.returncode, 0)
        self.assertIn("refused firmware", bad_fw.stdout)
        self.assertNotEqual(bad_rom.returncode, 0)
        self.assertIn("ROM1 SHA-256", bad_rom.stdout)


@unittest.skipUnless(shutil.which("make"), "make is not installed")
class PlatformSkeletonTests(unittest.TestCase):
    def run_make(self, *args):
        return subprocess.run(
            ["make", "-C", "platform/2000D.110", f"PYTHON={sys.executable}", *args],
            cwd=ROOT, capture_output=True, text=True)

    def test_preflight_and_policy_pass(self):
        result = self.run_make("preflight")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("accepted identity", result.stdout)
        self.assertEqual(validate_110(ROOT), [])

    def test_normal_build_refuses_missing_or_other_identity(self):
        missing = self.run_make()
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("ROM1 path is required", missing.stdout + missing.stderr)
        wrong_model = self.run_make("MODEL=1300D")
        self.assertNotEqual(wrong_model.returncode, 0)
        self.assertIn("refused MODEL=1300D", wrong_model.stderr)
        wrong_fw = self.run_make("FW_VERSION=130")
        self.assertNotEqual(wrong_fw.returncode, 0)
        self.assertIn("refused FW_VERSION=130", wrong_fw.stderr)
        with tempfile.TemporaryDirectory() as temp:
            rom = Path(temp) / "ROM1.BIN"
            rom.write_bytes(b"wrong")
            wrong_rom = self.run_make(f"PORT_IDENTITY_ROM={rom}")
        self.assertNotEqual(wrong_rom.returncode, 0)
        self.assertIn("REFUSED", wrong_rom.stdout + wrong_rom.stderr)


if __name__ == "__main__":
    unittest.main()
