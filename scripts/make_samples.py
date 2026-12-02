"""Generate the five synthetic demo cases (PDF, photo, voice note, text).

Each PDF / photo / voice file gets a `.offline.txt` sidecar so tests can run
without SIE. For the final demo, REPLACE the generated photo and voice files
with real ones (a handwritten chit, your own Hindi voice note) and delete the
sidecars you no longer trust.
"""
import json
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
CASES = ROOT / "data" / "cases"
FONT = ImageFont.load_default(size=34)


def pdf(path: Path, lines: list[str]) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    y = 800
    for ln in lines:
        c.drawString(60, y, ln); y -= 22
    c.save()
    Path(str(path) + ".offline.txt").write_text("\n".join(lines), encoding="utf-8")


def photo(path: Path, lines: list[str]) -> None:
    img = Image.new("RGB", (900, 120 + 60 * len(lines)), (238, 233, 215))
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        d.text((40, 40 + 60 * i), ln, fill=(25, 25, 70), font=FONT)
    img = img.rotate(-1.5, expand=True, fillcolor=(238, 233, 215)).filter(ImageFilter.GaussianBlur(0.6))
    img.save(path)
    Path(str(path) + ".offline.txt").write_text("\n".join(lines), encoding="utf-8")


def voice(path: Path, spoken: str, offline_text: str) -> None:
    subprocess.run(["say", "-v", "Lekha", "-o", str(path), "--data-format=LEI16@16000", spoken], check=True)
    Path(str(path) + ".offline.txt").write_text(offline_text, encoding="utf-8")


def case(cid, sender, po, artifacts, expect, build):
    d = CASES / cid
    d.mkdir(parents=True, exist_ok=True)
    build(d)
    (d / "case.json").write_text(json.dumps(
        {"id": cid, "sender": sender, "po": po, "artifacts": artifacts, "expect": expect},
        ensure_ascii=False, indent=2), encoding="utf-8")


S1, S2, S3 = "+919822000001", "+919822000002", "+919822000003"

# c1: English PDF invoice + Hindi voice GRN -> clean match
case("c1", S1, "PO-1001",
     [{"kind": "invoice_pdf", "path": "invoice.pdf"}, {"kind": "grn_voice", "path": "grn.wav", "lang": "hi"}],
     {"status": "APPROVE_PENDING_HUMAN", "payable_amount": 10135.2},
     lambda d: (pdf(d / "invoice.pdf", ["TAX INVOICE", "Invoice No: INV-4471", "GSTIN: 27AABCS1234F1Z5",
                                        "Maggi Masala 12 pack carton x 20 @ 168.00",
                                        "Parle-G Gold x 10 @ 540.00"]),
                voice(d / "grn.wav", "मैगी बारह वाला डिब्बा बीस और पारले जी दस डिब्बे आ गए, सब ठीक है।",
                      "Maggi 12 wala box x 20\nParle-G Gold x 10")))

# c2: Hinglish WhatsApp invoice + handwritten GRN photo, 2 cartons damaged -> partial; messy ref
case("c2", S1, "PO-1002",
     [{"kind": "invoice_text", "path": "invoice.txt"}, {"kind": "grn_photo", "path": "grn.png"}],
     {"status": "PARTIAL_PENDING_HUMAN", "payable_amount": 8860.8},
     lambda d: ((d / "invoice.txt").write_text(
         "Invoice No: INV-4480\nGSTIN: 27AABCS1234F1Z5\nMaggi 12 wala box x 20 @ 168\nParle G x 10 @ 540\n", encoding="utf-8"),
         photo(d / "grn.png", ["GRN 12/12", "Maggi 12 wala box x 20", "Parle G x 8", "2 carton phate hue"])))

# c3: Marathi WhatsApp text, duplicate invoice -> hold
case("c3", S2, "PO-1003",
     [{"kind": "invoice_text", "path": "invoice.txt"}, {"kind": "grn_text", "path": "grn.txt"}],
     {"status": "HOLD", "payable_amount": 0.0},
     lambda d: ((d / "invoice.txt").write_text(
         "माल पाठवला आहे. बिल क्र. JD/2291\nGSTIN: 27AAKFJ5678K1Z2\nटाटा मीठ x 15 @ 575\n", encoding="utf-8"),
         (d / "grn.txt").write_text("टाटा मीठ x 15\n", encoding="utf-8")))

# c4: English PDF + chit photo, would breach credit limit -> hold
case("c4", S3, "PO-1004",
     [{"kind": "invoice_pdf", "path": "invoice.pdf"}, {"kind": "grn_photo", "path": "grn.png"}],
     {"status": "HOLD", "payable_amount": 0.0},
     lambda d: (pdf(d / "invoice.pdf", ["TAX INVOICE", "Invoice No: SAI/778", "GSTIN: 27AAHFS9012M1Z8",
                                        "Aashirvaad aata 5 kilo x 30 @ 1180.00"]),
                photo(d / "grn.png", ["GRN 13/12", "Ashirwad atta bori x 30"])))

# c5: ambiguous "Maggi box" -> agent must ask, not guess
case("c5", S1, "PO-1005",
     [{"kind": "invoice_text", "path": "invoice.txt"}, {"kind": "grn_voice", "path": "grn.wav", "lang": "hi"}],
     {"status": "ASK", "payable_amount": 0.0},
     lambda d: ((d / "invoice.txt").write_text(
         "Invoice No: INV-4493\nGSTIN: 27AABCS1234F1Z5\nMaggi box x 10 @ 672\n", encoding="utf-8"),
         voice(d / "grn.wav", "मैगी के दस डिब्बे आए हैं।", "Maggi box x 10")))

print("cases written to", CASES)
