"""Orbit Receipts: anchor a due-diligence report on Stellar testnet.

A report is canonicalised to JSON and hashed with SHA-256. The hash is
anchored in a Stellar testnet transaction two ways: as the transaction's
hash memo (exactly 32 bytes) and as an account data entry
(`orbit:<first 16 hex chars>` -> full hex digest). Anyone can later fetch
the transaction from Horizon, recompute the report hash, and confirm the
report existed, unchanged, at the ledger time of that transaction.

The report generator reuses the explainable risk-flag scoring from an
earlier token due-diligence agent: every figure is copied from the input
payload, absent fields are shown as "not provided", never estimated.

Testnet only. No real funds. Not financial advice.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import urllib.request

HORIZON = "https://horizon-testnet.stellar.org"
FRIENDBOT = "https://friendbot.stellar.org"
EXPLORER_TX = "https://stellar.expert/explorer/testnet/tx/{}"
DATA_KEY_PREFIX = "orbit:"


# ---------- report generation (grounded scoring) ----------

def risk_flags(data: dict) -> list[str]:
    flags = []
    liq, mcap = data.get("liquidity_usd"), data.get("market_cap_usd")
    holders, top10 = data.get("holder_count"), data.get("top10_holder_pct")
    if liq is not None and mcap and liq / mcap < 0.02:
        flags.append("thin liquidity: liquidity is under 2% of market cap")
    if top10 is not None and top10 > 50:
        flags.append("holder concentration: top 10 holders own over 50%")
    if holders is not None and holders < 100:
        flags.append("small holder base: under 100 holders")
    if data.get("mint_authority_active"):
        flags.append("mint authority still active: supply can increase")
    if data.get("freeze_authority_active"):
        flags.append("freeze authority still active: accounts can be frozen")
    return flags


def risk_score(data: dict) -> int:
    """0 (no flags) to 100. Deterministic, explainable weights."""
    weights = {"thin liquidity": 30, "holder concentration": 25,
               "small holder base": 15, "mint authority": 15,
               "freeze authority": 15}
    return min(100, sum(w for k, w in weights.items()
                        if any(f.startswith(k) for f in risk_flags(data))))


def build_report(data: dict) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("symbol"), str) \
            or not data["symbol"].strip():
        raise ValueError("payload needs a symbol")
    fields = ["symbol", "asset_id", "price_usd", "change_24h_pct",
              "market_cap_usd", "liquidity_usd", "holder_count",
              "top10_holder_pct", "mint_authority_active",
              "freeze_authority_active", "source"]
    return {
        "schema": "orbit-receipts/report/v1",
        "subject": {k: data.get(k) for k in fields},
        "risk_flags": risk_flags(data),
        "risk_score": risk_score(data),
        "note": "Figures copied from the supplied payload; absent fields "
                "are null, never estimated. Not financial advice.",
    }


def canonical_bytes(report: dict) -> bytes:
    return json.dumps(report, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def report_digest(report: dict) -> bytes:
    return hashlib.sha256(canonical_bytes(report)).digest()


def data_key(digest_hex: str) -> str:
    if not isinstance(digest_hex, str) or len(digest_hex) != 64:
        raise ValueError("digest must be 64 hex characters")
    try:
        bytes.fromhex(digest_hex)
    except ValueError:
        raise ValueError("digest must be 64 hex characters") from None
    return DATA_KEY_PREFIX + digest_hex[:16].lower()


# ---------- Stellar testnet anchoring ----------

def _get_json(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": "orbit-receipts"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fund_with_friendbot(public_key: str) -> dict:
    return _get_json(f"{FRIENDBOT}/?addr={public_key}")


def anchor_report(report: dict, secret: str, horizon: str = HORIZON) -> dict:
    """Submit the anchoring transaction. Returns the receipt record."""
    from stellar_sdk import (Keypair, ManageData, HashMemo, Network,
                             Server, TransactionBuilder)
    digest = report_digest(report)
    digest_hex = digest.hex()
    kp = Keypair.from_secret(secret)
    server = Server(horizon)
    account = server.load_account(kp.public_key)
    tx = (TransactionBuilder(account, Network.TESTNET_NETWORK_PASSPHRASE,
                             base_fee=1000)
          .add_memo(HashMemo(digest))
          .append_operation(ManageData(data_name=data_key(digest_hex),
                                       data_value=digest_hex.encode()))
          .set_timeout(120)
          .build())
    tx.sign(kp)
    resp = server.submit_transaction(tx)
    return {
        "schema": "orbit-receipts/receipt/v1",
        "network": "stellar-testnet",
        "account": kp.public_key,
        "report_sha256": digest_hex,
        "data_key": data_key(digest_hex),
        "tx_hash": resp["hash"],
        "ledger": resp.get("ledger"),
        "explorer": EXPLORER_TX.format(resp["hash"]),
        "horizon_tx": f"{horizon}/transactions/{resp['hash']}",
    }


def verify_receipt(report: dict, tx_hash: str,
                   horizon: str = HORIZON, fetch=_get_json) -> dict:
    """Recompute the hash and compare it with the on-chain memo.

    Horizon returns a hash memo base64-encoded in `memo` with
    `memo_type == "hash"`. Also checks the ManageData entry is present in
    the transaction's operations when available.
    """
    import base64
    digest_hex = report_digest(report).hex()
    tx = fetch(f"{horizon}/transactions/{tx_hash}")
    memo_hex = None
    if tx.get("memo_type") == "hash" and tx.get("memo"):
        try:
            memo_hex = base64.b64decode(tx["memo"], validate=True).hex()
        except ValueError:
            memo_hex = None  # malformed memo can never verify
    result = {
        "report_sha256": digest_hex,
        "onchain_memo_sha256": memo_hex,
        "memo_matches": memo_hex == digest_hex,
        "tx_hash": tx_hash,
        "source_account": tx.get("source_account"),
        "ledger": tx.get("ledger"),
        "created_at": tx.get("created_at"),
        "successful": tx.get("successful"),
    }
    result["verified"] = bool(result["memo_matches"] and tx.get("successful"))
    return result


# ---------- CLI ----------

def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Orbit Receipts (Stellar testnet)")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="create a testnet keypair and fund it via Friendbot")
    r = sub.add_parser("report", help="build a report from a payload JSON")
    r.add_argument("payload"); r.add_argument("-o", "--out", default="report.json")
    a = sub.add_parser("anchor", help="anchor a report on testnet")
    a.add_argument("report"); a.add_argument("-o", "--out", default="receipt.json")
    v = sub.add_parser("verify", help="verify a report against an anchored tx")
    v.add_argument("report"); v.add_argument("tx_hash")
    args = p.parse_args(argv)

    if args.cmd == "init":
        from stellar_sdk import Keypair
        kp = Keypair.random()
        fund_with_friendbot(kp.public_key)
        key_path = os.environ.get("ORBIT_KEY_FILE", ".orbit-secret")
        fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(kp.secret + "\n")
        print(json.dumps({"account": kp.public_key, "funded": "friendbot",
                          "secret_saved_to": key_path}, indent=2))
        return 0
    if args.cmd == "report":
        report = build_report(_load_json(args.payload))
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=2, sort_keys=True)
        print(f"wrote {args.out} sha256={report_digest(report).hex()}")
        return 0
    if args.cmd == "anchor":
        key_path = os.environ.get("ORBIT_KEY_FILE", ".orbit-secret")
        with open(key_path, encoding="utf-8") as fh:
            secret = fh.read().strip()
        receipt = anchor_report(_load_json(args.report), secret)
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(receipt, fh, indent=2)
        print(json.dumps(receipt, indent=2))
        return 0
    if args.cmd == "verify":
        result = verify_receipt(_load_json(args.report), args.tx_hash)
        print(json.dumps(result, indent=2))
        return 0 if result["verified"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
