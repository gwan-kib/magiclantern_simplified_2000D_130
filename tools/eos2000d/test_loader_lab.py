import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from tools.eos2000d import loader_lab

ROOT = Path(__file__).resolve().parents[2]


class LoaderArtifactTests(unittest.TestCase):
    def test_loader_constants_match_manifest_identity(self):
        manifest = json.loads((ROOT / "docs/2000D-110/rom-manifest.json").read_text(
            encoding="utf-8"))
        self.assertEqual(manifest["images"]["ROM1.BIN"]["actual_sha256"],
                         loader_lab.ROM1_SHA256)
        self.assertEqual(loader_lab.HOLD, 0x80000)
        self.assertEqual(loader_lab.RESTART, 0xC80000)
        self.assertEqual(loader_lab.END, 0xD00000)
        self.assertEqual(loader_lab.HEAP_START, 0x2D0000)
        self.assertEqual(loader_lab.NEW_BSS_INSTR, 0xE3A018C8)
        self.assertEqual(loader_lab.ORIG_BSS_INSTR, 0xE3A0160D)
        self.assertEqual(loader_lab.ORIG_INIT_TASK, 0xFE129718)

    @unittest.skipUnless(shutil.which("arm-none-eabi-gcc"), "ARM compiler is not installed")
    def test_positive_and_broken_loader_images_build_in_reserved_tail(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            good = loader_lab.build(folder / "good", broken=False)
            broken = loader_lab.build(folder / "broken", broken=True)
        self.assertNotEqual(hashlib.sha256(good.image).hexdigest(),
                            hashlib.sha256(broken.image).hexdigest())
        for fixture in (good, broken):
            self.assertEqual(fixture.symbols["loader_entry"], loader_lab.RESTART)
            self.assertEqual(fixture.symbols["_stack_top"], loader_lab.END - 0x1000)
            self.assertGreaterEqual(fixture.symbols["_bss_start"],
                                    loader_lab.RESTART + len(fixture.image))
            self.assertLessEqual(fixture.symbols["_bss_end"],
                                 loader_lab.RESTART + 0x40000)
        self.assertLessEqual(len(good.image), 0x10000)
        self.assertIn("-DBROKEN_LOADER", broken.command)
        self.assertNotIn("-DBROKEN_LOADER", good.command)


if __name__ == "__main__":
    unittest.main()
