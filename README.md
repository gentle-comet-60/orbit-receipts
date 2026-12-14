# Orbit Receipts

Anchor a token due-diligence report on Stellar testnet so anyone can verify
later that the report existed, unchanged, at a specific ledger time.

A report is canonicalised to JSON and hashed with SHA-256. The digest is
anchored in one Stellar transaction, twice: as the transaction's hash memo
(exactly 32 bytes) and as an account data entry
(`orbit:<first 16 hex chars>` → full hex digest). Verification recomputes
the hash and compares it with the memo fetched from Horizon. Changing any
figure in the report changes the hash and fails verification.

The report generator uses explainable risk-flag scoring (thin liquidity,
holder concentration, small holder base, active mint/freeze authority).
Every figure is copied from the input payload; absent fields are `null`,
never estimated. This is a research/provenance tool, not financial advice.

## Live testnet evidence

- Account: `GD3RIJKAFCX2JAQTEZZLVQGZ6HKHCHR6LGG56IL7GZFMFR7LGYT3B2LI`
  (funded via Friendbot; testnet only, no real funds)
- Sample report SHA-256:
  `f52930f89af00fe04d2556dadd09a9f10b421583d78fc55f8ad7df88fc772b35`
- Anchor transaction:
  `dd71b08faa7b0612f12b02bcded1d1b08fadd203007ce297788f4042ed811549`
  (ledger 6238328, 2026-12-14T02:28:12Z)
  - Explorer: https://stellar.expert/explorer/testnet/tx/dd71b08faa7b0612f12b02bcded1d1b08fadd203007ce297788f4042ed811549
  - Horizon: https://horizon-testnet.stellar.org/transactions/dd71b08faa7b0612f12b02bcded1d1b08fadd203007ce297788f4042ed811549

## Usage

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt

.venv/bin/python orbit_receipts.py init        # new testnet keypair + Friendbot
.venv/bin/python orbit_receipts.py report fixtures/sample-payload.json -o report.json
.venv/bin/python orbit_receipts.py anchor report.json -o receipt.json
.venv/bin/python orbit_receipts.py verify report.json <tx_hash>
```

`init` writes the secret key to `.orbit-secret` (mode 600, gitignored).
Never commit it. The sample `report.json` and `receipt.json` in this repo
are the ones anchored above, so `verify` works out of the box.

## Web verifier

`web/index.html` is a static page that hashes a pasted report in the
browser (Web Crypto) and compares it with the on-chain memo from Horizon.
Nothing is uploaded. Serve it with any static file server.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```

## What is live vs planned

Live: report generation and scoring, canonical hashing, testnet anchoring
(hash memo + ManageData) via the Python Stellar SDK and Horizon, CLI and
browser verification, tamper detection.

Planned, not deployed: `contracts/receipt_registry/` contains Soroban
contract source for a registry version (digest → anchor account + ledger
timestamp, first anchor wins). It has not been compiled or deployed; the
build environment had no Rust/Soroban toolchain. The classic-operations
path above needs no contract and is the working implementation.

## License

MIT. See `LICENSE`.
