import json
import unittest

from tools.eos2000d.feature_matrix import validate as validate_features
from tools.eos2000d.memory_report import analyze as analyze_memory
from tools.eos2000d.stub_evidence import active_stubs, validate as validate_stubs


class StubEvidenceTests(unittest.TestCase):
    def test_empty_stub_file_is_valid_with_empty_evidence(self):
        self.assertEqual(validate_stubs("/* none */", {"stubs": []}), [])

    def test_active_stub_requires_hash_and_evidence(self):
        text = "NSTUB(0x1234, msleep)\n"
        errors = validate_stubs(text, {"stubs": [{"symbol": "msleep", "address": "0x1234", "status": "rom-verified", "evidence": []}]})
        self.assertTrue(any("ROM SHA-256" in error for error in errors))
        self.assertTrue(any("evidence list" in error for error in errors))

    def test_comment_stub_is_not_active(self):
        self.assertEqual(active_stubs("// NSTUB(0x1234, msleep)"), {})


class FeatureMatrixTests(unittest.TestCase):
    def test_disabled_port_with_matrix_passes(self):
        matrix = {"features": [{"name": "FEATURE_HISTOGRAM", "status": "Disabled", "evidence": []}], "modules": []}
        self.assertEqual(validate_features("#ifndef X\n#endif\n", "", matrix), [])

    def test_enabled_feature_requires_evidence(self):
        matrix = {"features": [{"name": "FEATURE_HISTOGRAM", "status": "Compiles", "evidence": []}], "modules": []}
        errors = validate_features("#define FEATURE_HISTOGRAM\n", "", matrix)
        self.assertTrue(any("without supporting evidence" in error for error in errors))

    def test_all_features_bundle_is_rejected(self):
        errors = validate_features('#include "all_features.h"\n', "", {"features": [], "modules": []})
        self.assertTrue(any("all_features.h" in error for error in errors))


class MemoryReportTests(unittest.TestCase):
    def test_overlap_and_canary_are_detected(self):
        records = [{
            "ml_region": {"start": 100, "end": 200},
            "canon_regions": [{"name": "heap", "start": 150, "end": 250}],
            "canary_ok": False,
            "free_memory": 1000
        }]
        errors = analyze_memory(records)
        self.assertTrue(any("overlaps" in error for error in errors))
        self.assertTrue(any("canary" in error for error in errors))

    def test_memory_evidence_must_be_well_formed(self):
        for record in [None, [], {}, {"free_memory": True}, {"free_memory": -1},
                       {"canary_ok": 1}, {"canary_ok": None}, {"ml_region": {}},
                       {"ml_region": {"start": 0, "end": 1}, "canon_regions": []},
                       {"canon_regions": [], "canary_ok": True}]:
            with self.subTest(record=record):
                self.assertTrue(analyze_memory([record]))
        self.assertTrue(analyze_memory({"canary_ok": True}))
        self.assertTrue(analyze_memory([{"canary_ok": True}], -1))

    def test_adjacent_ranges_wrap_and_historical_candidate(self):
        # Canonical 110 pool, in docs/2000D-110/reset-window.md.
        canon = {"start": 0x002D0000, "end": 0x00D00000}
        def check(start, end):
            return analyze_memory([{"ml_region": {"start": start, "end": end},
                                    "canon_regions": [canon]}])
        self.assertTrue(check(0xC80000, 0xC80001))
        self.assertTrue(check(0x2CFFFF, 0x2D0001))
        self.assertFalse(check(0x2CFFFF, 0x2D0000))
        self.assertFalse(check(0xD00000, 1 << 32))
        for start, end in ((0, 0), (-1, 0), (False, 1), (1, 0), (1, (1 << 32) + 1)):
            self.assertTrue(check(start, end))

    def test_stable_records_pass_with_tolerance(self):
        records = [
            {"free_memory": 1000, "canary_ok": True},
            {"free_memory": 995, "canary_ok": True}
        ]
        self.assertEqual(analyze_memory(records, drift_limit=5), [])


if __name__ == "__main__":
    unittest.main()
