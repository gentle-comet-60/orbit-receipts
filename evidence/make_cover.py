from PIL import Image, ImageDraw, ImageFont
from pathlib import Path
root=Path.home()/"workspace/bounties/stellar-full-orbit"
B="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
R="/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
def f(p,s): return ImageFont.truetype(p,s)
BG=(8,15,26); CARD=(18,34,58); GREEN=(110,231,183); WHITE=(255,255,255); BLUE=(147,197,253); LINE=(59,91,219)
# cover 1200x1200 matching prior style
img=Image.new("RGB",(1200,1200),BG); d=ImageDraw.Draw(img)
d.ellipse([70,70,330,330],outline=(96,165,250),width=22)
d.ellipse([165,165,235,235],fill=(251,191,36))
d.ellipse([285,75,345,135],fill=GREEN)
d.text((390,85),"Orbit",font=f(B,125),fill=WHITE)
d.text((390,220),"Receipts",font=f(B,125),fill=WHITE)
d.text((75,385),"Report provenance on Stellar testnet",font=f(R,44),fill=BLUE)
def card(y,big,small):
    d.rounded_rectangle([70,y,1130,y+205],radius=28,fill=CARD,outline=LINE,width=2)
    d.text((110,y+28),big,font=f(B,92),fill=GREEN)
    d.text((110,y+140),small,font=f(R,40),fill=WHITE)
card(470,"1,000 / 1,000","single figure edits fail verification")
card(705,"105 / 105","tests pass: 100 Python + 5 Rust")
d.rounded_rectangle([70,940,1130,1045],radius=24,fill=CARD,outline=LINE,width=2)
d.text((110,968),"3 live anchors  ·  Soroban registry deployed",font=f(B,40),fill=GREEN)
d.text((75,1085),"Verify in the browser. Change one figure and it fails.",font=f(R,36),fill=BLUE)
img.save(root/"cover.png")
# architecture 1600x900
img=Image.new("RGB",(1600,900),BG); d=ImageDraw.Draw(img)
d.text((70,55),"How Orbit Receipts works",font=f(B,64),fill=WHITE)
d.text((70,140),"Only the hash goes on chain. The report stays with its author until they share it.",font=f(R,34),fill=BLUE)
boxes=[
 ("1  Report","Risk flags scored\nfrom the payload.\nMissing fields\nstay null."),
 ("2  Hash","Canonical JSON,\nthen SHA-256.\nFormatting cannot\nchange it."),
 ("3  Anchor","One Stellar testnet\ntransaction: hash\nmemo, data entry,\nSoroban registry."),
 ("4  Verify","Recompute in CLI\nor browser. Check\nHorizon or contract.\nEdits fail."),
]
x=70
for title,body in boxes:
    d.rounded_rectangle([x,260,x+335,640],radius=28,fill=CARD,outline=LINE,width=3)
    d.text((x+32,300),title,font=f(B,46),fill=GREEN)
    d.multiline_text((x+32,385),body,font=f(R,29),fill=WHITE,spacing=12)
    if x<1100:
        d.text((x+340,420),"›",font=f(B,64),fill=GREEN)
    x+=375
d.rounded_rectangle([70,700,1530,815],radius=24,fill=CARD,outline=LINE,width=2)
d.text((105,730),"Proof: 1,000 / 1,000 edits caught  ·  105 / 105 tests  ·  3 live anchors",font=f(B,36),fill=GREEN)
img.save(root/"evidence/architecture.png")
print("ok")
