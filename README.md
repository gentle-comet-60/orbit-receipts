# Orbit Receipts

![Orbit Receipts validation summary](cover.png)

Anchor a token due diligence report on Stellar testnet so anyone can verify
later that the report existed, unchanged, at a specific ledger time.

Built for analysts and research teams who publish token reports, including
reports drafted by agents. Prices move and risk flags quietly disappear
when memos are edited after the fact. Orbit Receipts fixes the provenance,
not the opinion: a reader can check in the browser that the report in
front of them is the one that was anchored, figure for figure.

## Judge quickstart

Three clicks first. Open the live verifier, see the anchored sample
verify itself, then press the tamper button and watch it flip to
MISMATCH: https://gentle-comet-60.github.io/orbit-receipts/

- Demo, 89 seconds, captioned, no face or voice: `demo.mp4` in this repo
- Soroban registry: https://stellar.expert/explorer/testnet/contract/CAGO5BUVJPWXS3M7NZUTEBOAEFEVY4PH3LHCYAL37XLRN7E6JEZ7GVYG
- Reproduce with no secrets and no funds. You need Python 3 with pip.
  Rust and Cargo are only needed for the 5 contract tests.

```sh
git clone https://github.com/gentle-comet-60/orbit-receipts.git
cd orbit-receipts
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
make verify   # 100 Python tests plus the validation sweep
make test     # the same, plus the 5 Rust contract tests
```

`python3 validate.py` prints `"all_passed": true`, and the full test
commands under Tests below pass 105 of 105 (100 Python + 5 Rust).

![How Orbit Receipts works](evidence/architecture.png)

## Validation

Measured with `python3 validate.py` on the sample report in this repo.
The inputs are fixed, so anyone can rerun it and get the same numbers.
In total 105 tests pass: 100 Python unit tests plus 5 Rust unit tests
for the Soroban registry.

- 1,000 of 1,000 single figure edits changed the digest and failed
  verification against the anchored memo.
- 200 of 200 key order shuffles produced the identical digest, so the
  hash depends on content, not formatting.
- 9 of 9 scoring boundary cases passed, covering each risk flag just
  above, at, and below its threshold. All five flags together score 100.
- 100 of 100 Python unit tests pass, covering each risk flag at and either side of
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
- The Soroban registry contract is deployed live on testnet at
  `CAGO5BUVJPWXS3M7NZUTEBOAEFEVY4PH3LHCYAL37XLRN7E6JEZ7GVYG`. The sample
  report digest is anchored in it, `verify` returns the anchor account
  and ledger time for that digest, and a one bit changed digest returns
  null. Details are in `evidence/contract.json`. Its 5 Rust unit tests
  pass with `cargo test --locked` in `contracts/receipt_registry/`,
  covering anchor then verify, an unknown digest, a one bit changed
  digest, first anchor wins on a repeat anchor, and separate digests
  staying independent. Rebuilding the contract after adding those tests
  gives the same wasm hash as the deployed contract,
  `2773aa17fc0f85c4e9610efe0aba8270b0e670f04a44fe8a85fb92766f28fc0d`,
  so the tests change nothing on chain.
- Three different reports are anchored live on testnet (risk scores 85,
  0 and 15), each in one transaction costing 100 stroops in fees.
  Verification against Horizon passes for all three today, and changing
  one figure in the clean report makes verification fail against its
  anchored memo. The transactions are listed under Live testnet
  evidence below.

![Verifier proof: the anchored report verifies, and changing its risk
score from 85 to 86 makes the hash mismatch the on chain memo](evidence/verifier-proof.png)

The picture is rendered by `evidence/make_verifier_proof.py`, which
recomputes both hashes from `report.json`, so it cannot drift from the
code or the anchor in `receipt.json`.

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

Account `GD3RIJKAFCX2JAQTEZZLVQGZ6HKHCHR6LGG56IL7GZFMFR7LGYT3B2LI`,
funded via Friendbot. Testnet only, no real funds. Each anchor is one
transaction with a 100 stroop fee (0.00001 XLM at testnet prices).
All figures in the reports are illustrative sample data.

| Report | Risk score | Ledger | Anchor transaction |
| --- | --- | --- | --- |
| `report.json` | 85 | 6238328 | [dd71b08f…811549](https://stellar.expert/explorer/testnet/tx/dd71b08faa7b0612f12b02bcded1d1b08fadd203007ce297788f4042ed811549) |
| `evidence/report-clean.json` | 0 | 6263390 | [89730696…c237d](https://stellar.expert/explorer/testnet/tx/89730696a5b3aaf1e5afdcdd790f7ed998f33d7bdc013d705bd60ba968ac237d) |
| `evidence/report-freeze.json` | 15 | 6263391 | [420a47d8…2dea](https://stellar.expert/explorer/testnet/tx/420a47d8421c8517634937e81a6f7414bc3229a819f442be7cdb1cd42c622dea) |

Soroban registry, deployed 16 Dec 2026 on testnet. Wasm hash
`2773aa17fc0f85c4e9610efe0aba8270b0e670f04a44fe8a85fb92766f28fc0d`
(7,264 bytes), create transaction
[ced6a897…01aa6](https://stellar.expert/explorer/testnet/tx/ced6a897c1d27188137912f0081f8d5c3a9a7bfe8757db7db09ee730f0f01aa6)
at ledger 6266439, sample digest anchored in
[a393121b…3beb](https://stellar.expert/explorer/testnet/tx/a393121b8d75db9d3e4623e41c9c5524310c5372f3276854c3dcb57deb523beb)
at ledger 6266447. Contract explorer:
https://stellar.expert/explorer/testnet/contract/CAGO5BUVJPWXS3M7NZUTEBOAEFEVY4PH3LHCYAL37XLRN7E6JEZ7GVYG

The sample report SHA-256 is
`f52930f89af00fe04d2556dadd09a9f10b421583d78fc55f8ad7df88fc772b35`.
Receipts with the full hashes sit next to each report
(`receipt.json`, `evidence/receipt-clean.json`,
`evidence/receipt-freeze.json`), and every transaction is also on
Horizon at `https://horizon-testnet.stellar.org/transactions/<hash>`.

## What judges can run

No secrets and no funds needed for the first three. Expected results
are the ones measured above.

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest discover -s tests   # Ran 100 tests, OK
python3 validate.py                              # "all_passed": true
.venv/bin/python orbit_receipts.py verify report.json dd71b08faa7b0612f12b02bcded1d1b08fadd203007ce297788f4042ed811549
# prints "verified": true and exits 0. Edit any figure in a copy of
# report.json and the same command prints "verified": false, exit 1.
```

To anchor your own report on testnet, run `init` once (it creates a
Friendbot funded keypair and saves the secret to `.orbit-secret`,
mode 600), then `report` and `anchor` as under Usage below.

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

## What is new here

Timestamping a hash is a known idea. The twist is how the pieces fit
Stellar and the reader:

- One transaction anchors the digest twice, as the hash memo and as an
  account data entry, so the proof is readable from Horizon with no
  contract call and no server run by the author.
- The Soroban registry adds first anchor wins: the first account to
  anchor a digest keeps that date, so a later copy cannot claim it.
- The canonical hash ignores key order and formatting, and the browser
  verifier handles the one place Python and JavaScript spell a whole
  number differently, so the same report hashes the same in both.
- Only the hash goes on chain. The report itself stays private until
  the author shares it, and then any reader can check it in the
  browser in seconds, with no account and nothing uploaded.

## Market fit: who it is for

Anyone who publishes research other people act on and later needs to prove
what they actually said: token analysts sharing due diligence, grant
reviewers recording why a project passed or failed, and teams keeping an
audit trail of risk calls. The report stays private until the author
chooses to share it. Only the hash goes on chain, so anchoring costs one
small Stellar transaction and reveals nothing about the contents. Stellar
fits because the memo and data entry are native operations with a public
ledger time, so verification needs no contract call and no trust in the
author's own server.

Why not the usual alternatives. A screenshot or PDF proves nothing once
edited. A trusted timestamp service asks readers to trust that service and
its clock. A general attestation registry on a slower, dearer chain costs
more per report and still leaves the report format to invent. Orbit
Receipts pairs a fixed, explainable report format with the cheapest
public anchor that carries a ledger time: one Stellar transaction, plus a
Soroban registry where the first anchor of a digest wins, so a later copy
cannot claim an earlier date. No users or pilots are claimed. The sample
reports are illustrative, and the tool is ready for a publisher to anchor
real reports the same way.

## Web verifier

Live at https://gentle-comet-60.github.io/orbit-receipts/ . The anchored
sample loads and verifies itself when the page opens, so the proof needs
no click. One tamper button changes the risk score from 85 to 86 and the
result flips to MISMATCH. Restoring the sample makes it verify again.

The same page is `web/index.html` in this repo (served from `docs/`). It
hashes a pasted report in the browser with Web Crypto and compares it
with the on chain memo from Horizon. Nothing is uploaded.

## Tests

One command runs the Python tests and the validation sweep. It uses
`.venv` when present, as set up under Usage above.

```sh
make verify
```

The same checks, plus the registry contract tests, in full:

```sh
.venv/bin/python -m unittest discover -s tests -v
python3 validate.py   # tamper, shuffle and boundary sweep above
cargo test --locked --manifest-path contracts/receipt_registry/Cargo.toml
# 5 passed: the registry contract tests above
```

## What is live vs planned

Live: report generation and scoring, canonical hashing, testnet anchoring
(hash memo + ManageData) via the Python Stellar SDK and Horizon, CLI and
browser verification, tamper detection, and the Soroban registry contract
in `contracts/receipt_registry/` (digest to anchor account and ledger
timestamp, first anchor wins), deployed at the contract ID above with the
sample digest anchored and verified. Build it with `stellar contract
build` in that folder. The classic operations path needs no contract and
remains the simplest way to anchor and verify.

## Built during the submission window

Plainly: a first prototype was committed on 12 Dec 2026, before the
submission window opened on 14 Dec, and the sample report was reanchored
on 14 Dec at ledger 6238328. The work done inside the submission window,
all visible in the commit history from 15 Dec on, is the validation
sweep, the 105 test suite (100 Python tests plus 5 Rust contract tests),
the live browser verifier, the cover and market fit writeup, the two
extra anchored reports in `evidence/`, this judges section, the Soroban
registry deployment on 16 Dec Hong Kong time with the sample digest
anchored in the contract, and the demo video refresh. Judge the entry on
that in window work and on what runs today.

## Demo

`demo.mp4` in this repo is an 89 second captioned walkthrough with no
face and no voice: the problem, how anchoring works, the validation
numbers, the three live anchors, the Soroban registry, and the verifier
proof. The slides are rendered by `slides/make_slides.py` from the same
numbers measured above.

## Limitations

Testnet only, with sample figures. This proves a report existed unchanged
at a ledger time. It does not prove the figures were right, and it is not
financial advice. Anchoring reveals the hash and the anchor account, so an
author who needs unlinkability should use a fresh account. There is no
hosted service or user base claimed here; the value today is a small tool
anyone can rerun and check.

## License

MIT. See `LICENSE`.
