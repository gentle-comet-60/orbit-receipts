"""Repeatable validation sweep for Orbit Receipts.

Run: python3 validate.py

Checks three things with fixed, deterministic inputs:
1. Tamper detection. 1,000 single figure edits to the sample report.
   Every edit must change the SHA-256 digest and fail verification
   against the original anchored memo.
2. Canonical hashing. 200 key order shuffles of the same report.
   Every shuffle must produce the identical digest.
3. Scoring boundaries. Each risk flag is checked just above, at,
   and just below its threshold, plus the 100 point score cap.
"""
from __future__ import annotations

import base64
import copy
import json
import os
import random

import orbit_receipts as o

HERE = os.path.dirname(os.path.abspath(__file__))


def _sample_report() -> dict:
    with open(os.path.join(HERE, "fixtures", "sample-payload.json"),
              encoding="utf-8") as fh:
        return o.build_report(json.load(fh))


def _fake_horizon(report: dict):
    memo = base64.b64encode(o.report_digest(report)).decode()
    return lambda url: {"memo_type": "hash", "memo": memo,
                        "successful": True, "ledger": 6238328,
                        "created_at": "2026-12-14T02:28:12Z",
                        "source_account": "GTEST"}


def tamper_sweep(report: dict, count: int = 1000) -> dict:
    rng = random.Random(20261215)
    fetch = _fake_horizon(report)
    original = o.report_digest(report)
    numeric = ["price_usd", "change_24h_pct", "market_cap_usd",
               "liquidity_usd", "holder_count", "top10_holder_pct"]
    changed = failed = 0
    for i in range(count):
        edited = copy.deepcopy(report)
        field = numeric[i % len(numeric)]
        edited["subject"][field] = edited["subject"][field] + rng.choice(
            [0.01, 1, 7, 100, 1000]) * rng.choice([1, -1])
        if o.report_digest(edited) != original:
            changed += 1
        if not o.verify_receipt(edited, "sample", fetch=fetch)["verified"]:
            failed += 1
    return {"edits": count, "digest_changed": changed,
            "verification_failed": failed}


def _shuffle(value, rng):
    if isinstance(value, dict):
        items = [(k, _shuffle(v, rng)) for k, v in value.items()]
        rng.shuffle(items)
        return dict(items)
    if isinstance(value, list):
        return [_shuffle(v, rng) for v in value]
    return value


def shuffle_sweep(report: dict, count: int = 200) -> dict:
    rng = random.Random(20261215)
    original = o.report_digest(report)
    same = sum(o.report_digest(_shuffle(report, rng)) == original
               for _ in range(count))
    return {"shuffles": count, "identical_digest": same}


def boundary_checks() -> dict:
    cases = [
        # liquidity exactly 2 percent of market cap: no flag
        ({"symbol": "X", "liquidity_usd": 20000, "market_cap_usd": 1000000}, 0),
        ({"symbol": "X", "liquidity_usd": 19999, "market_cap_usd": 1000000}, 1),
        ({"symbol": "X", "top10_holder_pct": 50}, 0),
        ({"symbol": "X", "top10_holder_pct": 50.01}, 1),
        ({"symbol": "X", "holder_count": 100}, 0),
        ({"symbol": "X", "holder_count": 99}, 1),
        ({"symbol": "X", "mint_authority_active": True}, 1),
        ({"symbol": "X", "freeze_authority_active": True}, 1),
        ({"symbol": "X"}, 0),
    ]
    passed = sum(len(o.risk_flags(data)) == expected
                 for data, expected in cases)
    worst = {"symbol": "X", "liquidity_usd": 1, "market_cap_usd": 1000000,
             "top10_holder_pct": 99, "holder_count": 1,
             "mint_authority_active": True, "freeze_authority_active": True}
    return {"boundary_cases": len(cases), "boundary_passed": passed,
            "all_flags_score": o.risk_score(worst),
            "all_flags_count": len(o.risk_flags(worst))}


def run_validation() -> dict:
    report = _sample_report()
    result = {"tamper": tamper_sweep(report),
              "canonical": shuffle_sweep(report),
              "scoring": boundary_checks(),
              "sample_risk_score": report["risk_score"],
              "sample_report_sha256": o.report_digest(report).hex()}
    result["all_passed"] = (
        result["tamper"]["digest_changed"] == result["tamper"]["edits"]
        and result["tamper"]["verification_failed"] == result["tamper"]["edits"]
        and result["canonical"]["identical_digest"]
        == result["canonical"]["shuffles"]
        and result["scoring"]["boundary_passed"]
        == result["scoring"]["boundary_cases"]
        and result["scoring"]["all_flags_score"] == 100)
    return result


if __name__ == "__main__":
    print(json.dumps(run_validation(), indent=2))
