import base64
import contextlib
import copy
import hashlib
import io
import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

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


class RiskFlagBoundaryTests(unittest.TestCase):
    def test_liquidity_exactly_two_percent_no_flag(self):
        data = {"symbol": "X", "liquidity_usd": 20000,
                "market_cap_usd": 1000000}
        self.assertEqual(o.risk_flags(data), [])
        self.assertEqual(o.risk_score(data), 0)

    def test_liquidity_just_below_two_percent_flags_30(self):
        data = {"symbol": "X", "liquidity_usd": 19999,
                "market_cap_usd": 1000000}
        self.assertEqual(len(o.risk_flags(data)), 1)
        self.assertEqual(o.risk_score(data), 30)

    def test_liquidity_without_market_cap_never_divides_or_flags(self):
        for data in ({"symbol": "X", "liquidity_usd": 1},
                     {"symbol": "X", "liquidity_usd": 1, "market_cap_usd": 0},
                     {"symbol": "X", "market_cap_usd": 1000000}):
            self.assertEqual(o.risk_flags(data), [], data)

    def test_top10_boundary_50_no_flag_above_flags_25(self):
        self.assertEqual(o.risk_flags({"symbol": "X", "top10_holder_pct": 50}), [])
        data = {"symbol": "X", "top10_holder_pct": 50.01}
        self.assertEqual(len(o.risk_flags(data)), 1)
        self.assertEqual(o.risk_score(data), 25)

    def test_holder_count_boundary_100_no_flag_99_flags_15(self):
        self.assertEqual(o.risk_flags({"symbol": "X", "holder_count": 100}), [])
        data = {"symbol": "X", "holder_count": 99}
        self.assertEqual(len(o.risk_flags(data)), 1)
        self.assertEqual(o.risk_score(data), 15)

    def test_mint_authority_only_scores_15(self):
        data = {"symbol": "X", "mint_authority_active": True}
        self.assertIn("mint authority", o.risk_flags(data)[0])
        self.assertEqual(o.risk_score(data), 15)

    def test_freeze_authority_only_scores_15(self):
        data = {"symbol": "X", "freeze_authority_active": True}
        self.assertIn("freeze authority", o.risk_flags(data)[0])
        self.assertEqual(o.risk_score(data), 15)

    def test_flag_weights_add_for_a_subset(self):
        data = {"symbol": "X", "liquidity_usd": 1, "market_cap_usd": 1000000,
                "top10_holder_pct": 99}
        self.assertEqual(o.risk_score(data), 55)  # 30 + 25

    def test_inactive_authorities_flag_nothing_and_stay_false(self):
        data = {"symbol": "X", "mint_authority_active": False,
                "freeze_authority_active": False}
        report = o.build_report(data)
        self.assertEqual(report["risk_flags"], [])
        self.assertIs(report["subject"]["mint_authority_active"], False)
        self.assertIs(report["subject"]["freeze_authority_active"], False)

    def test_all_flags_report_in_deterministic_order(self):
        data = {"symbol": "X", "liquidity_usd": 1, "market_cap_usd": 1000000,
                "top10_holder_pct": 99, "holder_count": 1,
                "mint_authority_active": True, "freeze_authority_active": True}
        prefixes = [f.split(":")[0] for f in o.risk_flags(data)]
        self.assertEqual(prefixes, ["thin liquidity", "holder concentration",
                                    "small holder base",
                                    "mint authority still active",
                                    "freeze authority still active"])
        self.assertEqual(o.risk_score(data), 100)


class BuildReportTests(unittest.TestCase):
    def test_extra_payload_fields_are_dropped(self):
        report = o.build_report({"symbol": "X", "internal_note": "drop me",
                                 "api_key_hint": "drop me too"})
        self.assertNotIn("internal_note", json.dumps(report))
        self.assertNotIn("api_key_hint", json.dumps(report))

    def test_every_absent_field_is_present_and_null(self):
        report = o.build_report({"symbol": "X"})
        expected = {"symbol", "asset_id", "price_usd", "change_24h_pct",
                    "market_cap_usd", "liquidity_usd", "holder_count",
                    "top10_holder_pct", "mint_authority_active",
                    "freeze_authority_active", "source"}
        self.assertEqual(set(report["subject"]), expected)
        for key in expected - {"symbol"}:
            self.assertIsNone(report["subject"][key], key)

    def test_blank_or_non_string_symbol_rejected(self):
        for payload in ({"symbol": ""}, {"symbol": "   "}, {"symbol": None},
                        {"symbol": 42}, "not a dict", None):
            with self.assertRaises(ValueError, msg=repr(payload)):
                o.build_report(payload)

    def test_zero_figures_are_copied_not_treated_as_missing(self):
        report = o.build_report({"symbol": "X", "price_usd": 0,
                                 "holder_count": 0, "top10_holder_pct": 0})
        self.assertEqual(report["subject"]["price_usd"], 0)
        self.assertEqual(report["subject"]["holder_count"], 0)
        self.assertEqual(report["subject"]["top10_holder_pct"], 0)
        self.assertEqual(len(report["risk_flags"]), 1)  # small holder base
        self.assertEqual(report["risk_score"], 15)

    def test_schema_note_and_top_level_shape(self):
        report = o.build_report(PAYLOAD)
        self.assertEqual(set(report), {"schema", "subject", "risk_flags",
                                       "risk_score", "note"})
        self.assertEqual(report["schema"], "orbit-receipts/report/v1")
        self.assertIn("never estimated", report["note"])
        self.assertIn("Not financial advice", report["note"])

    def test_build_is_deterministic_and_copies_figures(self):
        payload = copy.deepcopy(PAYLOAD)
        first, second = o.build_report(payload), o.build_report(payload)
        self.assertEqual(first, second)
        payload["price_usd"] = 999
        self.assertEqual(first["subject"]["price_usd"], PAYLOAD["price_usd"])


class CanonicalHashTests(unittest.TestCase):
    def test_canonical_bytes_sorted_compact_exact(self):
        self.assertEqual(o.canonical_bytes({"b": 1, "a": [2, 3]}),
                         b'{"a":[2,3],"b":1}')

    def test_canonical_bytes_keep_unicode_unescaped(self):
        raw = o.canonical_bytes({"name": "café ☕"})
        self.assertIn("café ☕".encode("utf-8"), raw)
        self.assertNotIn(b"\\u", raw)

    def test_nested_keys_sort_but_list_order_matters(self):
        a = {"x": {"b": 1, "a": 2}, "y": [1, 2]}
        b = {"y": [1, 2], "x": {"a": 2, "b": 1}}
        self.assertEqual(o.report_digest(a), o.report_digest(b))
        reordered = {"x": {"a": 2, "b": 1}, "y": [2, 1]}
        self.assertNotEqual(o.report_digest(a), o.report_digest(reordered))

    def test_digest_matches_independent_sha256(self):
        expected = hashlib.sha256(b'{"a":1}').digest()
        self.assertEqual(o.report_digest({"a": 1}), expected)

    def test_integer_and_float_figures_hash_differently(self):
        self.assertNotEqual(o.report_digest({"price": 1}),
                            o.report_digest({"price": 1.0}))

    def test_data_key_exact_truncation_and_length(self):
        digest = "0123456789abcdef" * 4
        self.assertEqual(o.data_key(digest), "orbit:0123456789abcdef")
        self.assertEqual(len(o.data_key(digest).encode()), 22)

    def test_data_key_rejects_short_or_non_hex_digest(self):
        for bad in ("abc", "z" * 64, "", None, 123):
            with self.assertRaises(ValueError, msg=repr(bad)):
                o.data_key(bad)


class VerifyEdgeTests(unittest.TestCase):
    def _fetch(self, tx):
        return lambda url: tx

    def test_wrong_memo_type_never_verifies(self):
        report = o.build_report(PAYLOAD)
        memo = base64.b64encode(o.report_digest(report)).decode()
        res = o.verify_receipt(report, "abc", fetch=self._fetch(
            {"memo_type": "text", "memo": memo, "successful": True}))
        self.assertFalse(res["verified"])
        self.assertIsNone(res["onchain_memo_sha256"])

    def test_missing_memo_never_verifies(self):
        report = o.build_report(PAYLOAD)
        res = o.verify_receipt(report, "abc", fetch=self._fetch(
            {"successful": True, "ledger": 7}))
        self.assertFalse(res["verified"])
        self.assertFalse(res["memo_matches"])

    def test_malformed_memo_fails_cleanly_instead_of_raising(self):
        report = o.build_report(PAYLOAD)
        res = o.verify_receipt(report, "abc", fetch=self._fetch(
            {"memo_type": "hash", "memo": "!!!not-base64!!!",
             "successful": True}))
        self.assertFalse(res["verified"])
        self.assertIsNone(res["onchain_memo_sha256"])

    def test_failed_tx_can_match_memo_but_not_verify(self):
        report = o.build_report(PAYLOAD)
        memo = base64.b64encode(o.report_digest(report)).decode()
        res = o.verify_receipt(report, "abc", fetch=self._fetch(
            {"memo_type": "hash", "memo": memo, "successful": False}))
        self.assertTrue(res["memo_matches"])
        self.assertFalse(res["verified"])

    def test_verify_passes_through_ledger_account_time_and_url(self):
        report = o.build_report(PAYLOAD)
        memo = base64.b64encode(o.report_digest(report)).decode()
        seen = []

        def fetch(url):
            seen.append(url)
            return {"memo_type": "hash", "memo": memo, "successful": True,
                    "ledger": 4242, "created_at": "2026-12-14T02:28:12Z",
                    "source_account": "GEXAMPLE"}

        res = o.verify_receipt(report, "deadbeef",
                               horizon="https://horizon.example", fetch=fetch)
        self.assertEqual(seen, ["https://horizon.example/transactions/deadbeef"])
        self.assertEqual(res["ledger"], 4242)
        self.assertEqual(res["source_account"], "GEXAMPLE")
        self.assertEqual(res["created_at"], "2026-12-14T02:28:12Z")
        self.assertEqual(res["tx_hash"], "deadbeef")

    def test_verify_fetch_failure_propagates(self):
        report = o.build_report(PAYLOAD)

        def fetch(url):
            raise OSError("horizon unreachable")

        with self.assertRaises(OSError):
            o.verify_receipt(report, "abc", fetch=fetch)


class CliAndNetworkTests(unittest.TestCase):
    def test_cli_report_writes_sorted_report_and_prints_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = os.path.join(tmp, "payload.json")
            out_path = os.path.join(tmp, "report.json")
            with open(payload_path, "w", encoding="utf-8") as fh:
                json.dump(PAYLOAD, fh)
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = o.main(["report", payload_path, "-o", out_path])
            self.assertEqual(code, 0)
            with open(out_path, encoding="utf-8") as fh:
                written = json.load(fh)
            self.assertEqual(written, o.build_report(PAYLOAD))
            self.assertIn(o.report_digest(written).hex(), stdout.getvalue())

    def test_cli_report_without_symbol_fails_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = os.path.join(tmp, "payload.json")
            out_path = os.path.join(tmp, "report.json")
            with open(payload_path, "w", encoding="utf-8") as fh:
                json.dump({"price_usd": 1}, fh)
            with self.assertRaises(ValueError):
                o.main(["report", payload_path, "-o", out_path])
            self.assertFalse(os.path.exists(out_path))

    def test_cli_verify_exit_code_follows_verification(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = os.path.join(tmp, "report.json")
            with open(report_path, "w", encoding="utf-8") as fh:
                json.dump(o.build_report(PAYLOAD), fh)
            for verified, expected in ((True, 0), (False, 1)):
                with mock.patch.object(
                        o, "verify_receipt",
                        return_value={"verified": verified}):
                    with contextlib.redirect_stdout(io.StringIO()):
                        code = o.main(["verify", report_path, "abc"])
                self.assertEqual(code, expected)

    def test_friendbot_url_carries_the_public_key(self):
        with mock.patch.object(o, "_get_json",
                               return_value={"ok": True}) as get:
            self.assertEqual(o.fund_with_friendbot("GEXAMPLE"), {"ok": True})
        get.assert_called_once_with(
            "https://friendbot.stellar.org/?addr=GEXAMPLE")

    def test_get_json_sends_user_agent_and_timeout(self):
        captured = {}

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b'{"ledger": 9}'

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.full_url
            captured["agent"] = request.get_header("User-agent")
            captured["timeout"] = timeout
            return Response()

        with mock.patch.object(o.urllib.request, "urlopen", fake_urlopen):
            self.assertEqual(o._get_json("https://horizon.example/tx/abc"),
                             {"ledger": 9})
        self.assertEqual(captured["agent"], "orbit-receipts")
        self.assertEqual(captured["timeout"], 30)

    def test_anchor_report_builds_memo_and_data_entry_with_fake_sdk(self):
        report = o.build_report(PAYLOAD)
        digest_hex = o.report_digest(report).hex()
        calls = {}

        class FakeKeypair:
            public_key = "GEXAMPLE"

            @classmethod
            def from_secret(cls, secret):
                calls["secret_used"] = bool(secret)
                return cls()

        class FakeTx:
            def sign(self, keypair):
                calls["signed_by"] = keypair.public_key

        class FakeBuilder:
            def __init__(self, account, passphrase, base_fee=None):
                calls["account"] = account
                calls["passphrase"] = passphrase
                calls["base_fee"] = base_fee

            def add_memo(self, memo):
                calls["memo_digest"] = memo.digest
                return self

            def append_operation(self, operation):
                calls["operation"] = operation
                return self

            def set_timeout(self, seconds):
                calls["timeout"] = seconds
                return self

            def build(self):
                return FakeTx()

        class FakeServer:
            def __init__(self, horizon):
                calls["horizon"] = horizon

            def load_account(self, public_key):
                return f"account:{public_key}"

            def submit_transaction(self, tx):
                calls["submitted"] = tx
                return {"hash": "ab" * 32, "ledger": 777}

        fake_sdk = types.SimpleNamespace(
            Keypair=FakeKeypair,
            ManageData=lambda data_name, data_value: (data_name, data_value),
            HashMemo=lambda digest: types.SimpleNamespace(digest=digest),
            Network=types.SimpleNamespace(
                TESTNET_NETWORK_PASSPHRASE="testnet-passphrase"),
            Server=FakeServer,
            TransactionBuilder=FakeBuilder)
        with mock.patch.dict(sys.modules, {"stellar_sdk": fake_sdk}):
            receipt = o.anchor_report(report, "not-a-real-secret",
                                      horizon="https://horizon.example")
        self.assertEqual(calls["memo_digest"], o.report_digest(report))
        self.assertEqual(len(calls["memo_digest"]), 32)
        self.assertEqual(calls["operation"],
                         (o.data_key(digest_hex), digest_hex.encode()))
        self.assertEqual(calls["signed_by"], "GEXAMPLE")
        self.assertEqual(calls["passphrase"], "testnet-passphrase")
        self.assertEqual(receipt["schema"], "orbit-receipts/receipt/v1")
        self.assertEqual(receipt["network"], "stellar-testnet")
        self.assertEqual(receipt["report_sha256"], digest_hex)
        self.assertEqual(receipt["data_key"], o.data_key(digest_hex))
        self.assertEqual(receipt["ledger"], 777)
        self.assertTrue(receipt["explorer"].endswith("ab" * 32))
        self.assertEqual(receipt["horizon_tx"],
                         "https://horizon.example/transactions/" + "ab" * 32)


class SampleEvidenceTests(unittest.TestCase):
    def _load(self, name):
        path = os.path.join(os.path.dirname(__file__), "..", name)
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_committed_report_digest_matches_committed_receipt(self):
        report, receipt = self._load("report.json"), self._load("receipt.json")
        self.assertEqual(o.report_digest(report).hex(),
                         receipt["report_sha256"])
        self.assertEqual(receipt["data_key"],
                         o.data_key(receipt["report_sha256"]))

    def test_committed_receipt_links_point_at_its_transaction(self):
        receipt = self._load("receipt.json")
        self.assertEqual(receipt["network"], "stellar-testnet")
        self.assertTrue(receipt["explorer"].endswith(receipt["tx_hash"]))
        self.assertTrue(receipt["horizon_tx"].endswith(receipt["tx_hash"]))
        self.assertIn("testnet", receipt["horizon_tx"])

    def test_full_validation_sweep_passes_on_sample(self):
        import validate
        result = validate.run_validation()
        self.assertTrue(result["all_passed"])
        self.assertEqual(result["sample_risk_score"], 85)
        self.assertEqual(result["tamper"]["edits"], 1000)
        self.assertEqual(result["canonical"]["shuffles"], 200)


if __name__ == "__main__":
    unittest.main()
