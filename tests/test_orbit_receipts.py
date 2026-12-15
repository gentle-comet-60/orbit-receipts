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


# --- Second expansion: scoring edges, canonical forms, CLI paths,
# --- anchoring parameters, validation sweep and the web verifier ---

import re
import shutil
import subprocess


def _fake_sdk(calls, resp):
    class FakeKeypair:
        public_key = "GEXAMPLE"

        @classmethod
        def from_secret(cls, secret):
            calls["secret"] = secret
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
            calls["tx"] = FakeTx()
            return calls["tx"]

    class FakeServer:
        def __init__(self, horizon):
            calls["horizon"] = horizon

        def load_account(self, public_key):
            calls["loaded"] = public_key
            return f"account:{public_key}"

        def submit_transaction(self, tx):
            calls["submitted"] = tx
            return resp

    return types.SimpleNamespace(
        Keypair=FakeKeypair,
        ManageData=lambda data_name, data_value: (data_name, data_value),
        HashMemo=lambda digest: types.SimpleNamespace(digest=digest),
        Network=types.SimpleNamespace(
            TESTNET_NETWORK_PASSPHRASE="testnet-passphrase"),
        Server=FakeServer,
        TransactionBuilder=FakeBuilder)


class MoreRiskTests(unittest.TestCase):
    def test_liquidity_just_above_two_percent_no_flag_at_any_scale(self):
        for liq, mcap in ((20001, 1000000), (3, 100), (2000000, 99999999)):
            data = {"symbol": "X", "liquidity_usd": liq, "market_cap_usd": mcap}
            self.assertEqual(o.risk_flags(data), [], data)

    def test_extreme_values_still_flag(self):
        data = {"symbol": "X", "liquidity_usd": -5, "market_cap_usd": 100,
                "top10_holder_pct": 140, "holder_count": -1}
        self.assertEqual(o.risk_score(data), 70)  # 30 + 25 + 15

    def test_flag_texts_are_exact(self):
        data = {"symbol": "X", "liquidity_usd": 1, "market_cap_usd": 1000000,
                "top10_holder_pct": 99, "holder_count": 1,
                "mint_authority_active": True, "freeze_authority_active": True}
        self.assertEqual(o.risk_flags(data), [
            "thin liquidity: liquidity is under 2% of market cap",
            "holder concentration: top 10 holders own over 50%",
            "small holder base: under 100 holders",
            "mint authority still active: supply can increase",
            "freeze authority still active: accounts can be frozen"])

    def test_score_subsets_add_up(self):
        cases = [
            ({"mint_authority_active": True, "freeze_authority_active": True}, 30),
            ({"top10_holder_pct": 90, "holder_count": 3}, 40),
            ({"liquidity_usd": 1, "market_cap_usd": 1000000,
              "holder_count": 3, "mint_authority_active": True}, 60),
            ({"top10_holder_pct": 90, "freeze_authority_active": True}, 40),
        ]
        for extra, expected in cases:
            data = {"symbol": "X", **extra}
            self.assertEqual(o.risk_score(data), expected, data)

    def test_authority_flags_follow_truthiness(self):
        self.assertEqual(len(o.risk_flags(
            {"symbol": "X", "mint_authority_active": 1})), 1)
        self.assertEqual(len(o.risk_flags(
            {"symbol": "X", "freeze_authority_active": "yes"})), 1)
        self.assertEqual(o.risk_flags(
            {"symbol": "X", "mint_authority_active": 0,
             "freeze_authority_active": ""}), [])

    def test_report_copies_every_field_exactly(self):
        payload = {"symbol": "ABC", "asset_id": "abc-1", "price_usd": 2.5,
                   "change_24h_pct": -3.25, "market_cap_usd": 123456,
                   "liquidity_usd": 654321, "holder_count": 789,
                   "top10_holder_pct": 12.5, "mint_authority_active": False,
                   "freeze_authority_active": True, "source": "unit test"}
        report = o.build_report(payload)
        self.assertEqual(report["subject"], payload)
        self.assertIs(report["subject"]["mint_authority_active"], False)
        self.assertIs(report["subject"]["freeze_authority_active"], True)

    def test_symbol_is_copied_verbatim(self):
        report = o.build_report({"symbol": "  café ☕  "})
        self.assertEqual(report["subject"]["symbol"], "  café ☕  ")


class MoreCanonicalTests(unittest.TestCase):
    def test_bool_int_and_string_hash_differently(self):
        digests = {o.report_digest({"a": v}) for v in (True, 1, "1", 1.0)}
        self.assertEqual(len(digests), 4)

    def test_null_missing_and_false_are_distinct(self):
        self.assertNotEqual(o.report_digest({"a": None}), o.report_digest({}))
        self.assertNotEqual(o.report_digest({"a": None}),
                            o.report_digest({"a": False}))
        self.assertEqual(o.canonical_bytes({"a": None}), b'{"a":null}')

    def test_empty_containers_canonical_form(self):
        self.assertEqual(o.canonical_bytes({}), b"{}")
        self.assertEqual(o.canonical_bytes({"a": [], "b": {}}),
                         b'{"a":[],"b":{}}')
        self.assertEqual(o.canonical_bytes({"a": [[]]}), b'{"a":[[]]}')

    def test_string_escapes_are_json_standard(self):
        self.assertEqual(o.canonical_bytes({"s": 'a"b\nc\td\\e'}),
                         b'{"s":"a\\"b\\nc\\td\\\\e"}')

    def test_unicode_keys_sort_by_code_point(self):
        self.assertEqual(o.canonical_bytes({"é": 3, "a": 2, "Z": 1}),
                         '{"Z":1,"a":2,"é":3}'.encode("utf-8"))

    def test_large_integers_and_float_exponents(self):
        self.assertEqual(o.canonical_bytes({"n": 2 ** 70}),
                         b'{"n":1180591620717411303424}')
        self.assertIn(b"1e+20", o.canonical_bytes({"n": 1e20}))

    def test_negative_zero_hashes_differently_from_zero(self):
        self.assertEqual(o.canonical_bytes({"a": -0.0}), b'{"a":-0.0}')
        self.assertNotEqual(o.report_digest({"a": -0.0}),
                            o.report_digest({"a": 0.0}))

    def test_digest_shape_and_data_key_case_normalisation(self):
        digest = o.report_digest(o.build_report(PAYLOAD))
        self.assertIsInstance(digest, bytes)
        self.assertRegex(digest.hex(), r"^[0-9a-f]{64}$")
        self.assertEqual(o.data_key(digest.hex().upper()),
                         o.data_key(digest.hex()))

    def test_data_key_only_depends_on_first_sixteen_hex_chars(self):
        base = "0123456789abcdef"
        self.assertEqual(o.data_key(base + "0" * 48),
                         o.data_key(base + "f" * 48))
        self.assertNotEqual(o.data_key(base + "0" * 48),
                            o.data_key("0123456789abcde0" + "0" * 48))


class MoreVerifyTests(unittest.TestCase):
    def _report_and_memo(self):
        report = o.build_report(PAYLOAD)
        return report, base64.b64encode(o.report_digest(report)).decode()

    def test_short_memo_fails_and_is_shown(self):
        report, _ = self._report_and_memo()
        short = base64.b64encode(b"\x00" * 16).decode()
        res = o.verify_receipt(report, "abc", fetch=lambda url: {
            "memo_type": "hash", "memo": short, "successful": True})
        self.assertFalse(res["verified"])
        self.assertFalse(res["memo_matches"])
        self.assertEqual(res["onchain_memo_sha256"], "00" * 16)

    def test_empty_memo_and_missing_memo_type_fail(self):
        report, memo = self._report_and_memo()
        for tx in ({"memo_type": "hash", "memo": "", "successful": True},
                   {"memo": memo, "successful": True}):
            res = o.verify_receipt(report, "abc", fetch=lambda url, tx=tx: tx)
            self.assertFalse(res["verified"], tx)
            self.assertIsNone(res["onchain_memo_sha256"], tx)

    def test_missing_successful_flag_matches_memo_but_never_verifies(self):
        report, memo = self._report_and_memo()
        res = o.verify_receipt(report, "abc", fetch=lambda url: {
            "memo_type": "hash", "memo": memo, "ledger": 5})
        self.assertTrue(res["memo_matches"])
        self.assertFalse(res["verified"])
        self.assertIsNone(res["successful"])

    def test_result_shape_is_exact(self):
        report, memo = self._report_and_memo()
        res = o.verify_receipt(report, "abc", fetch=lambda url: {
            "memo_type": "hash", "memo": memo, "successful": True,
            "ledger": 5, "created_at": "2026-12-14T02:28:12Z",
            "source_account": "GEXAMPLE", "fee_charged": "1000",
            "operation_count": 1})
        self.assertEqual(set(res), {
            "report_sha256", "onchain_memo_sha256", "memo_matches", "tx_hash",
            "source_account", "ledger", "created_at", "successful", "verified"})
        self.assertEqual(res["report_sha256"], res["onchain_memo_sha256"])
        self.assertRegex(res["report_sha256"], r"^[0-9a-f]{64}$")

    def test_custom_horizon_path_prefix_is_preserved(self):
        report, memo = self._report_and_memo()
        seen = []

        def fetch(url):
            seen.append(url)
            return {"memo_type": "hash", "memo": memo, "successful": True}

        o.verify_receipt(report, "deadbeef",
                         horizon="https://horizon.example/api", fetch=fetch)
        self.assertEqual(seen,
                         ["https://horizon.example/api/transactions/deadbeef"])


class MoreCliTests(unittest.TestCase):
    def test_cli_report_default_output_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = os.path.join(tmp, "payload.json")
            with open(payload_path, "w", encoding="utf-8") as fh:
                json.dump(PAYLOAD, fh)
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    code = o.main(["report", payload_path])
            finally:
                os.chdir(cwd)
            self.assertEqual(code, 0)
            with open(os.path.join(tmp, "report.json"), encoding="utf-8") as fh:
                self.assertEqual(json.load(fh), o.build_report(PAYLOAD))

    def test_cli_verify_prints_the_result_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = os.path.join(tmp, "report.json")
            with open(report_path, "w", encoding="utf-8") as fh:
                json.dump(o.build_report(PAYLOAD), fh)
            stdout = io.StringIO()
            with mock.patch.object(o, "verify_receipt",
                                   return_value={"verified": True,
                                                 "ledger": 42}):
                with contextlib.redirect_stdout(stdout):
                    code = o.main(["verify", report_path, "abc"])
            self.assertEqual(code, 0)
            self.assertEqual(json.loads(stdout.getvalue()),
                             {"verified": True, "ledger": 42})

    def test_cli_anchor_reads_secret_file_and_writes_receipt(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = o.build_report(PAYLOAD)
            report_path = os.path.join(tmp, "report.json")
            secret_path = os.path.join(tmp, "secret")
            out_path = os.path.join(tmp, "receipt.json")
            with open(report_path, "w", encoding="utf-8") as fh:
                json.dump(report, fh)
            with open(secret_path, "w", encoding="utf-8") as fh:
                fh.write("  fake-secret\n")
            receipt = {"schema": "orbit-receipts/receipt/v1", "ledger": 9}
            with mock.patch.dict(os.environ, {"ORBIT_KEY_FILE": secret_path}):
                with mock.patch.object(o, "anchor_report",
                                       return_value=receipt) as anchor:
                    with contextlib.redirect_stdout(io.StringIO()):
                        code = o.main(["anchor", report_path, "-o", out_path])
            self.assertEqual(code, 0)
            anchor.assert_called_once_with(report, "fake-secret")
            with open(out_path, encoding="utf-8") as fh:
                self.assertEqual(json.load(fh), receipt)

    def test_cli_anchor_without_secret_file_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            report_path = os.path.join(tmp, "report.json")
            out_path = os.path.join(tmp, "receipt.json")
            with open(report_path, "w", encoding="utf-8") as fh:
                json.dump(o.build_report(PAYLOAD), fh)
            env = {"ORBIT_KEY_FILE": os.path.join(tmp, "missing-secret")}
            with mock.patch.dict(os.environ, env):
                with self.assertRaises(FileNotFoundError):
                    o.main(["anchor", report_path, "-o", out_path])
            self.assertFalse(os.path.exists(out_path))

    def _fake_keypair_sdk(self):
        class FakeKeypair:
            public_key = "GEXAMPLE"
            secret = "fake-secret-value"

            @classmethod
            def random(cls):
                return cls()

        return types.SimpleNamespace(Keypair=FakeKeypair)

    def test_cli_init_funds_and_saves_secret_with_mode_600(self):
        with tempfile.TemporaryDirectory() as tmp:
            key_path = os.path.join(tmp, "key")
            stdout = io.StringIO()
            with mock.patch.dict(os.environ, {"ORBIT_KEY_FILE": key_path}):
                with mock.patch.dict(sys.modules,
                                     {"stellar_sdk": self._fake_keypair_sdk()}):
                    with mock.patch.object(o, "fund_with_friendbot",
                                           return_value={"ok": True}) as fund:
                        with contextlib.redirect_stdout(stdout):
                            code = o.main(["init"])
            self.assertEqual(code, 0)
            fund.assert_called_once_with("GEXAMPLE")
            with open(key_path, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "fake-secret-value\n")
            self.assertEqual(os.stat(key_path).st_mode & 0o777, 0o600)
            printed = json.loads(stdout.getvalue())
            self.assertEqual(printed["account"], "GEXAMPLE")
            self.assertNotIn("fake-secret-value", stdout.getvalue())

    def test_cli_init_default_key_path_is_dot_orbit_secret(self):
        with tempfile.TemporaryDirectory() as tmp:
            cwd = os.getcwd()
            os.chdir(tmp)
            try:
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("ORBIT_KEY_FILE", None)
                    with mock.patch.dict(
                            sys.modules,
                            {"stellar_sdk": self._fake_keypair_sdk()}):
                        with mock.patch.object(o, "fund_with_friendbot",
                                               return_value={}):
                            with contextlib.redirect_stdout(io.StringIO()):
                                code = o.main(["init"])
            finally:
                os.chdir(cwd)
            self.assertEqual(code, 0)
            self.assertTrue(os.path.exists(os.path.join(tmp, ".orbit-secret")))

    def test_cli_unknown_command_exits_two(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                o.main(["explode"])
        self.assertEqual(ctx.exception.code, 2)

    def test_cli_report_invalid_json_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = os.path.join(tmp, "payload.json")
            out_path = os.path.join(tmp, "report.json")
            with open(payload_path, "w", encoding="utf-8") as fh:
                fh.write("{not json")
            with self.assertRaises(json.JSONDecodeError):
                o.main(["report", payload_path, "-o", out_path])
            self.assertFalse(os.path.exists(out_path))

    def test_cli_report_list_payload_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            payload_path = os.path.join(tmp, "payload.json")
            out_path = os.path.join(tmp, "report.json")
            with open(payload_path, "w", encoding="utf-8") as fh:
                json.dump([{"symbol": "X"}], fh)
            with self.assertRaises(ValueError):
                o.main(["report", payload_path, "-o", out_path])
            self.assertFalse(os.path.exists(out_path))


class MoreAnchorTests(unittest.TestCase):
    def _anchor(self, resp, horizon="https://horizon.example"):
        calls = {}
        report = o.build_report(PAYLOAD)
        with mock.patch.dict(sys.modules,
                             {"stellar_sdk": _fake_sdk(calls, resp)}):
            receipt = o.anchor_report(report, "fake-secret", horizon=horizon)
        return report, calls, receipt

    def test_anchor_builder_parameters(self):
        _, calls, _ = self._anchor({"hash": "ab" * 32, "ledger": 1})
        self.assertEqual(calls["base_fee"], 1000)
        self.assertEqual(calls["timeout"], 120)
        self.assertEqual(calls["account"], "account:GEXAMPLE")
        self.assertEqual(calls["passphrase"], "testnet-passphrase")
        self.assertEqual(calls["horizon"], "https://horizon.example")

    def test_anchor_secret_account_and_submitted_tx(self):
        _, calls, _ = self._anchor({"hash": "cd" * 32, "ledger": 2})
        self.assertEqual(calls["secret"], "fake-secret")
        self.assertEqual(calls["loaded"], "GEXAMPLE")
        self.assertIs(calls["submitted"], calls["tx"])
        self.assertEqual(calls["signed_by"], "GEXAMPLE")

    def test_anchor_receipt_without_ledger(self):
        report, _, receipt = self._anchor({"hash": "ef" * 32})
        self.assertIsNone(receipt["ledger"])
        self.assertEqual(receipt["account"], "GEXAMPLE")
        self.assertEqual(receipt["tx_hash"], "ef" * 32)
        self.assertEqual(receipt["report_sha256"],
                         o.report_digest(report).hex())

    def test_anchor_data_entry_value_is_full_hex_digest(self):
        report, calls, receipt = self._anchor({"hash": "ab" * 32, "ledger": 3})
        name, value = calls["operation"]
        self.assertEqual(name, receipt["data_key"])
        self.assertEqual(len(name.encode()), 22)
        self.assertEqual(value, o.report_digest(report).hex().encode())
        self.assertEqual(len(value), 64)

    def test_anchor_explorer_stays_testnet_with_custom_horizon(self):
        _, _, receipt = self._anchor({"hash": "ab" * 32, "ledger": 4},
                                     horizon="https://horizon.example/api")
        self.assertEqual(receipt["explorer"],
                         "https://stellar.expert/explorer/testnet/tx/"
                         + "ab" * 32)
        self.assertEqual(receipt["horizon_tx"],
                         "https://horizon.example/api/transactions/"
                         + "ab" * 32)

    def test_get_json_invalid_body_raises(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return b"not json"

        with mock.patch.object(o.urllib.request, "urlopen",
                               lambda req, timeout=None: Response()):
            with self.assertRaises(json.JSONDecodeError):
                o._get_json("https://horizon.example/tx/abc")

    def test_get_json_http_failure_propagates(self):
        def fail(req, timeout=None):
            raise OSError("connection refused")

        with mock.patch.object(o.urllib.request, "urlopen", fail):
            with self.assertRaises(OSError):
                o._get_json("https://horizon.example/tx/abc")

    def test_get_json_decodes_unicode(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

            def read(self):
                return '{"note": "café ☕"}'.encode("utf-8")

        with mock.patch.object(o.urllib.request, "urlopen",
                               lambda req, timeout=None: Response()):
            self.assertEqual(o._get_json("https://horizon.example/x"),
                             {"note": "café ☕"})


class ValidateAndEvidenceTests(unittest.TestCase):
    def _load(self, name):
        path = os.path.join(os.path.dirname(__file__), "..", name)
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)

    def test_sweeps_with_zero_count(self):
        import validate
        report = o.build_report(PAYLOAD)
        self.assertEqual(validate.tamper_sweep(report, count=0),
                         {"edits": 0, "digest_changed": 0,
                          "verification_failed": 0})
        self.assertEqual(validate.shuffle_sweep(report, count=0),
                         {"shuffles": 0, "identical_digest": 0})

    def test_tamper_sweep_is_deterministic(self):
        import validate
        report = o.build_report(PAYLOAD)
        self.assertEqual(validate.tamper_sweep(report, count=30),
                         validate.tamper_sweep(report, count=30))

    def test_boundary_checks_exact_result(self):
        import validate
        self.assertEqual(validate.boundary_checks(), {
            "boundary_cases": 9, "boundary_passed": 9,
            "all_flags_score": 100, "all_flags_count": 5})

    def test_shuffle_preserves_content_and_list_order(self):
        import random
        import validate
        data = {"b": [3, 1, 2], "a": {"y": 1, "x": 2}}
        shuffled = validate._shuffle(data, random.Random(7))
        self.assertEqual(shuffled, data)
        self.assertEqual(shuffled["b"], [3, 1, 2])

    def test_run_validation_shape_and_sample_digest(self):
        import validate
        result = validate.run_validation()
        self.assertEqual(set(result), {"tamper", "canonical", "scoring",
                                       "sample_risk_score",
                                       "sample_report_sha256", "all_passed"})
        self.assertEqual(result["sample_report_sha256"],
                         self._load("receipt.json")["report_sha256"])

    def test_committed_report_subject_equals_fixture(self):
        self.assertEqual(self._load("report.json")["subject"], PAYLOAD)

    def test_committed_report_flags_recompute_from_subject(self):
        report = self._load("report.json")
        self.assertEqual(o.risk_flags(report["subject"]), report["risk_flags"])
        self.assertEqual(o.risk_score(report["subject"]), report["risk_score"])

    def test_committed_receipt_identifier_formats(self):
        receipt = self._load("receipt.json")
        self.assertRegex(receipt["account"], r"^G[A-Z2-7]{55}$")
        self.assertRegex(receipt["tx_hash"], r"^[0-9a-f]{64}$")
        self.assertIsInstance(receipt["ledger"], int)
        self.assertGreater(receipt["ledger"], 0)

    def test_committed_receipt_urls_built_from_tx_hash(self):
        receipt = self._load("receipt.json")
        self.assertEqual(
            receipt["explorer"],
            "https://stellar.expert/explorer/testnet/tx/" + receipt["tx_hash"])
        self.assertEqual(
            receipt["horizon_tx"],
            "https://horizon-testnet.stellar.org/transactions/"
            + receipt["tx_hash"])


@unittest.skipUnless(shutil.which("node"), "node not available")
class WebVerifierTests(unittest.TestCase):
    def _run_page_script(self, driver):
        page = os.path.join(os.path.dirname(__file__), "..", "web", "index.html")
        with open(page, encoding="utf-8") as fh:
            script = re.search(r"<script>(.*?)</script>", fh.read(),
                               re.DOTALL).group(1)
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "page.mjs")
            with open(path, "w", encoding="utf-8") as fh:
                fh.write("globalThis.document = "
                         "{ getElementById: () => ({}) };\n")
                fh.write(script)
                fh.write("\n" + driver)
            proc = subprocess.run(["node", path], capture_output=True,
                                  text=True, timeout=30)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_web_verifier_matches_anchored_sample_despite_float_spelling(self):
        # Python writes price_usd as 1.0; JSON.parse in the browser reads 1.
        # The plain browser canonical form therefore hashes differently, and
        # the variant spellings are what make the sample verify in-browser.
        here = os.path.dirname(__file__)
        with open(os.path.join(here, "..", "report.json"),
                  encoding="utf-8") as fh:
            report = json.load(fh)
        with open(os.path.join(here, "..", "receipt.json"),
                  encoding="utf-8") as fh:
            receipt = json.load(fh)
        driver = (
            f"const report = {json.dumps(report)};\n"
            "const hashes = await Promise.all("
            "canonicalVariants(report).map(sha256hex));\n"
            "console.log(JSON.stringify({plain: canonical(report), hashes}));")
        result = self._run_page_script(driver)
        plain_hash = hashlib.sha256(result["plain"].encode()).hexdigest()
        self.assertNotEqual(plain_hash, receipt["report_sha256"])
        self.assertIn(receipt["report_sha256"], result["hashes"])

    def test_web_canonical_agrees_with_python_for_nested_unicode(self):
        value = {"b": [True, None, "café ☕"], "a": {"d": 2, "c": "x"}}
        driver = (f"console.log(JSON.stringify("
                  f"{{canonical: canonical({json.dumps(value)})}}));")
        result = self._run_page_script(driver)
        self.assertEqual(result["canonical"],
                         o.canonical_bytes(value).decode("utf-8"))


class ConstantsTests(unittest.TestCase):
    def test_endpoints_are_testnet_only(self):
        self.assertEqual(o.HORIZON, "https://horizon-testnet.stellar.org")
        self.assertEqual(o.FRIENDBOT, "https://friendbot.stellar.org")
        self.assertEqual(o.EXPLORER_TX,
                         "https://stellar.expert/explorer/testnet/tx/{}")
        self.assertEqual(o.DATA_KEY_PREFIX, "orbit:")


if __name__ == "__main__":
    unittest.main()
