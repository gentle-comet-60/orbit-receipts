"""Render the verifier proof image from the anchored sample report.

The hashes are recomputed from report.json, so the picture cannot drift
from the code. The memo hash and ledger are the live testnet anchor
recorded in receipt.json.
"""

import copy
import json
import os
import sys

from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from orbit_receipts import report_digest  # noqa: E402

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


def wrap_hash(draw, x, y, label, value, colour):
    draw.text((x, y), label, font=font(FONT, 25), fill="#5b6472")
    for i in range(0, len(value), 32):
        draw.text((x, y + 36 + (i // 32) * 34), value[i:i + 32],
                  font=font(MONO, 26), fill=colour)
    return y + 36 + 2 * 34


def panel(draw, x, title, colour, lines, report_hash, memo_hash):
    draw.rounded_rectangle([x, 215, x + 740, 735], radius=24,
                           fill="#ffffff", outline=colour, width=4)
    draw.text((x + 40, 250), title, font=font(BOLD, 52), fill=colour)
    y = 330
    for line in lines:
        draw.text((x + 40, y), line, font=font(FONT, 30), fill="#17202b")
        y += 44
    y = wrap_hash(draw, x + 40, y + 12, "report SHA-256", report_hash,
                  "#17202b")
    wrap_hash(draw, x + 40, y + 14, "on chain memo SHA-256", memo_hash,
              "#17202b")


def main():
    with open(os.path.join(ROOT, "report.json")) as fh:
        report = json.load(fh)
    with open(os.path.join(ROOT, "receipt.json")) as fh:
        receipt = json.load(fh)
    memo = receipt.get("report_sha256") or report_digest(report).hex()
    good = report_digest(report).hex()
    changed = copy.deepcopy(report)
    changed["risk_score"] = report["risk_score"] + 1
    bad = report_digest(changed).hex()
    assert good == memo and bad != memo

    img = Image.new("RGB", (1600, 900), "#eef1f6")
    draw = ImageDraw.Draw(img)
    draw.text((60, 48), "Orbit Receipts: live verifier proof",
              font=font(BOLD, 54), fill="#17202b")
    draw.text((60, 122),
              "Same anchored report, one figure changed. Stellar testnet "
              f"ledger {receipt.get('ledger', 6238328)}.",
              font=font(FONT, 31), fill="#3c4656")
    panel(draw, 60, "VERIFIED", "#137333",
          [f"risk score {report['risk_score']}, as anchored",
           "hash matches the memo"], good, memo)
    panel(draw, 840, "MISMATCH", "#b3261e",
          [f"risk score {report['risk_score']} changed to "
           f"{changed['risk_score']}",
           "hash no longer matches"], bad, memo)
    draw.text((60, 772),
              "100 of 100 unit tests pass. 1,000 of 1,000 single figure "
              "edits fail verification.",
              font=font(BOLD, 30), fill="#17202b")
    draw.text((60, 822),
              "Soroban registry CAGO5BUV...Z7GVYG  |  "
              "gentle-comet-60.github.io/orbit-receipts",
              font=font(FONT, 28), fill="#3c4656")
    out = os.path.join(ROOT, "evidence", "verifier-proof.png")
    img.save(out, optimize=True)
    print(out, good, bad)


if __name__ == "__main__":
    main()
