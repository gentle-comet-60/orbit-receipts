# Orbit Receipts

![Orbit Receipts validation summary](cover.png)

Anchor a token due diligence report on Stellar testnet so anyone can verify
later that the report existed, unchanged, at a specific ledger time.

## Validation

Measured with `python3 validate.py` on the sample report in this repo.
The inputs are fixed, so anyone can rerun it and get the same numbers.

- 1,000 of 1,000 single figure edits changed the digest and failed
  verification against the anchored memo.
- 200 of 200 key order shuffles produced the identical digest, so the
  hash depends on content, not formatting.
- 9 of 9 scoring boundary cases passed, covering each risk flag just
  above, at, and below its threshold. All five flags together score 100.
- 100 of 100 unit tests pass, covering each risk flag at and either side of
  its threshold, canonical hashing (key order, nesting, unicode, integer
  versus float, bool versus int, null versus missing, negative zero),
  verification refusals (wrong, short, empty or malformed memo, failed or
  unconfirmed transaction, tampered report), the CLI paths and exit codes
  (report, verify, anchor and init, including the secret file being
  written mode 600 and never printed), the anchoring transaction shape and
  parameters with a fake Stellar SDK, the validation sweep itself, and the
  committed sample evidence, so no network or funds are needed to rerun
  them. Two of the tests run the web verifier's own script under Node:
  its canonical form agrees with Python's for nested unicode reports, and
  it verifies the anchored sample even though Python writes a whole-number
  float as `1.0` where the browser reads back `1`, by trying both
  spellings of each whole number.
- The sample report is anchored live on testnet at ledger 6238328.
  Verification against Horizon passes today, and the transaction is
  linked under Live testnet evidence below.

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

## Who it is for

Anyone who publishes research other people act on and later needs to prove
what they actually said: token analysts sharing due diligence, grant
reviewers recording why a project passed or failed, and teams keeping an
audit trail of risk calls. The report stays private until the author
chooses to share it. Only the hash goes on chain, so anchoring costs one
small Stellar transaction and reveals nothing about the contents. Stellar
fits because the memo and data entry are native operations with a public
ledger time, so verification needs no contract call and no trust in the
author's own server.

## Web verifier

Live at https://gentle-comet-60.github.io/orbit-receipts/ with the
anchored sample preloaded, so verification is two clicks: load the sample,
then press Verify. Change any figure first and the result flips to
MISMATCH.

The same page is `web/index.html` in this repo (served from `docs/`). It
hashes a pasted report in the browser with Web Crypto and compares it
with the on chain memo from Horizon. Nothing is uploaded.

## Tests

```sh
.venv/bin/python -m unittest discover -s tests -v
python3 validate.py   # tamper, shuffle and boundary sweep above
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
