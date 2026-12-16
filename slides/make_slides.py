#!/usr/bin/env python3
"""Render the demo slides from the numbers measured in this repo.

Every figure here is copied from README.md / evidence/contract.json, which
come from validate.py, the test suite and the live testnet anchors.
Run: python3 slides/make_slides.py && ffmpeg -y -f concat -safe 0 \
  -i slides/list.txt -vf fps=30 -c:v libx264 -pix_fmt yuv420p demo.mp4
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
W, H = 1280, 720
BG = (13, 16, 28)
BAR = (92, 156, 245)
TITLE = (238, 242, 250)
BODY = (197, 207, 228)
MUTED = (128, 140, 168)
GREEN = (74, 222, 128)

BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
REG = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"


def font(path, size):
    return ImageFont.truetype(path, size)


def slide(idx, total, title, lines, accent_lines=()):
    """lines: list of (text, size, colour, mono). Empty text = gap."""
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 10], fill=BAR)
    d.text((80, 78), title, font=font(BOLD, 56), fill=TITLE)
    y = 196
    for i, (text, size, colour, mono) in enumerate(lines):
        if not text:
            y += 26
            continue
        f = font(MONO if mono else REG, size)
        if i in accent_lines:
            d.rectangle([80, y + 4, 88, y + size + 8], fill=GREEN)
            d.text((108, y), text, font=f, fill=colour)
        else:
            d.text((80, y), text, font=f, fill=colour)
        y += size + 22
    d.text((80, H - 62), f"{idx} / {total}", font=font(REG, 26), fill=MUTED)
    return img


def b(text, size=34, colour=BODY):
    return (text, size, colour, False)


def m(text, size=27, colour=BODY):
    return (text, size, colour, True)


def gap():
    return ("", 10, BODY, False)


SLIDES = [
    ("Orbit Receipts", [
        b("Due diligence reports, anchored on Stellar testnet.", 36),
        b("Anyone can verify a report existed, unchanged.", 36),
        gap(),
        b("1,000 of 1,000 tamper edits caught", 34, GREEN),
        b("100 of 100 unit tests pass", 34, GREEN),
        b("Soroban registry live on testnet", 34, GREEN),
    ], (3, 4, 5)),
    ("The problem", [
        b("Analysts publish risk calls that other people act on."),
        b("After the fact, a report can be quietly edited,"),
        b("and readers have no way to tell what was said first."),
        gap(),
        b("Orbit Receipts fixes the report in place at publish"),
        b("time, without putting the report itself on chain."),
    ], ()),
    ("How it works", [
        b("1. Score the token with plain risk flags: thin"),
        b("    liquidity, holder concentration, mint authority."),
        b("2. Hash the report as canonical JSON, SHA-256."),
        b("3. Anchor the hash in one Stellar transaction, as"),
        b("    the hash memo and an account data entry."),
        b("4. Verify later from Horizon or in the browser."),
        b("    Change one figure and verification fails."),
    ], ()),
    ("Validation", [
        b("Measured by validate.py on the sample report.", 30, MUTED),
        gap(),
        b("1,000 of 1,000 single figure edits changed the", 36, GREEN),
        b("digest and failed verification.", 36, GREEN),
        b("200 of 200 key order shuffles kept the same digest.", 36),
        b("9 of 9 scoring boundary cases passed.", 36),
        b("100 of 100 unit tests pass, no network needed.", 36),
    ], (2,)),
    ("Live on testnet", [
        b("Three reports anchored, one transaction each,", 32),
        b("100 stroops in fees per anchor.", 32),
        gap(),
        m("risk score 85   ledger 6238328   dd71b08f...811549"),
        m("risk score 0    ledger 6263390   89730696...ac237d"),
        m("risk score 15   ledger 6263391   420a47d8...2dea"),
        gap(),
        b("Verification against Horizon passes for all three.", 32),
    ], ()),
    ("Soroban registry", [
        b("The same digest also lives in a Soroban contract,", 32),
        b("so other contracts can check a receipt on chain.", 32),
        gap(),
        m("CAGO5BUVJPWXS3M7NZUTEBOAEFEVY4PH3LHCYAL37XLRN7E6JEZ7GVYG", 25),
        gap(),
        b("Sample anchored at ledger 6266447. Verify returns", 32),
        b("the anchor account and time. A one bit changed", 32),
        b("digest returns null. 5 Rust unit tests pass.", 32),
    ], ()),
    # slide 7 is the verifier proof image, added in main()
    ("Try it", [
        b("Browser verifier, sample preloaded:", 34),
        m("gentle-comet-60.github.io/orbit-receipts", 30, GREEN),
        gap(),
        b("Or from the repo, no secrets and no funds:", 34),
        m(".venv/bin/python -m unittest discover -s tests", 27),
        m("python3 validate.py", 27),
        gap(),
        b("Testnet only. Not financial advice. Thank you.", 32, MUTED),
    ], ()),
]

DURATIONS = [9, 10, 12, 12, 11, 12, 12, 11]


def main():
    total = len(SLIDES) + 1
    images = []
    for i, (title, lines, accents) in enumerate(SLIDES):
        idx = i + 1 if i < 6 else i + 2  # leave slot 7 for the proof image
        images.append((idx, slide(idx, total, title, lines, accents)))
    proof = Image.open(HERE.parent / "evidence" / "verifier-proof.png")
    images.append((7, proof.resize((W, H))))
    for idx, img in images:
        img.save(HERE / f"s{idx - 1}.png")
    with open(HERE / "list.txt", "w") as fh:
        for i, dur in enumerate(DURATIONS):
            fh.write(f"file 's{i}.png'\nduration {dur}\n")
        fh.write(f"file 's{len(DURATIONS) - 1}.png'\n")
    print(f"wrote {total} slides, {sum(DURATIONS)}s of demo")


if __name__ == "__main__":
    main()
