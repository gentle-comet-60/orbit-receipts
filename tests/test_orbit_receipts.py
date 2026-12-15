import base64
import copy
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import orbit_receipts as o

PAYLOAD = json.load(open(os.path.join(os.path.dirname(__file__), "..",
                                      "fixtures", "sample-payload.json")))


class ReportTests(unittest.TestCase):
    def test_flags_and_score(self):
        r = o.build_report(PAYLOAD)
        self.assertEqual(r["risk_score"], 85)  # 30+25+15+15, freeze off
        self.assertEqual(len(r["risk_flags"]), 4)

    def test_missing_fields_are_null_not_invented(self):
        r = o.build_report({"symbol": "X"})
        self.assertIsNone(r["subject"]["price_usd"])
        self.assertEqual(r["risk_score"], 0)
        self.assertEqual(r["risk_flags"], [])

    def test_symbol_required(self):
        with self.assertRaises(ValueError):
            o.build_report({})

    def test_canonical_hash_stable_under_key_order(self):
        r = o.build_report(PAYLOAD)
        shuffled = dict(reversed(list(r.items())))
        self.assertEqual(o.report_digest(r), o.report_digest(shuffled))
        self.assertEqual(len(o.report_digest(r)), 32)  # fits a hash memo

    def test_tamper_changes_hash(self):
        r = o.build_report(PAYLOAD)
        t = copy.deepcopy(r)
        t["subject"]["price_usd"] = 2.0
        self.assertNotEqual(o.report_digest(r), o.report_digest(t))

    def test_data_key_shape(self):
        k = o.data_key(o.report_digest(o.build_report(PAYLOAD)).hex())
        self.assertTrue(k.startswith("orbit:"))
        self.assertLessEqual(len(k.encode()), 64)  # ManageData name limit


class VerifyTests(unittest.TestCase):
    def _fake_horizon(self, report, successful=True):
        memo = base64.b64encode(o.report_digest(report)).decode()
        return lambda url: {"memo_type": "hash", "memo": memo,
                            "successful": successful, "ledger": 123,
                            "created_at": "2026-12-12T00:00:00Z",
                            "source_account": "GTEST"}

    def test_verify_match(self):
        r = o.build_report(PAYLOAD)
        res = o.verify_receipt(r, "abc", fetch=self._fake_horizon(r))
        self.assertTrue(res["verified"])
        self.assertTrue(res["memo_matches"])

    def test_verify_tampered_report_fails(self):
        r = o.build_report(PAYLOAD)
        t = copy.deepcopy(r); t["risk_score"] = 0
        res = o.verify_receipt(t, "abc", fetch=self._fake_horizon(r))
        self.assertFalse(res["verified"])

    def test_verify_failed_tx_fails(self):
        r = o.build_report(PAYLOAD)
        res = o.verify_receipt(r, "abc",
                               fetch=self._fake_horizon(r, successful=False))
        self.assertFalse(res["verified"])


class ValidationSweepTests(unittest.TestCase):
    def test_tamper_sweep_all_fail(self):
        import validate
        result = validate.tamper_sweep(o.build_report(PAYLOAD), count=120)
        self.assertEqual(result["digest_changed"], 120)
        self.assertEqual(result["verification_failed"], 120)

    def test_shuffle_sweep_all_identical(self):
        import validate
        result = validate.shuffle_sweep(o.build_report(PAYLOAD), count=50)
        self.assertEqual(result["identical_digest"], 50)

    def test_scoring_boundaries(self):
        import validate
        result = validate.boundary_checks()
        self.assertEqual(result["boundary_passed"], result["boundary_cases"])
        self.assertEqual(result["all_flags_score"], 100)
        self.assertEqual(result["all_flags_count"], 5)


if __name__ == "__main__":
    unittest.main()
