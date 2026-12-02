"""Three-way match of PO, goods-received note (GRN) and GST invoice."""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import matching, rules, sie_io

ROOT = Path(__file__).resolve().parents[2]
MASTER = ROOT / "data" / "master"
STATUS_RANK = {"APPROVE_PENDING_HUMAN": 0, "PARTIAL_PENDING_HUMAN": 1, "ASK": 2, "HOLD": 3}


def _load(name: str):
    return json.loads((MASTER / name).read_text(encoding="utf-8"))


_TRAIL_QTY = re.compile(r"\s+(\d+)(?:\s+\S+)?$")


def clean_ref(ref: str, qty: int) -> str:
    """Drop a trailing quantity (+unit word) the extractor glued onto a name,
    e.g. 'पारले जी 10' or 'Parle G 10 dabbe' with qty=10. Only strips when the
    number equals the line quantity, so '12 wala box' is left alone."""
    m = _TRAIL_QTY.search(ref)
    return ref[: m.start()] if m and int(m.group(1)) == qty else ref


def read_artifact(case_dir: Path, art: dict) -> str:
    p = case_dir / art["path"]
    return {
        "invoice_pdf": sie_io.parse_pdf,
        "invoice_text": lambda p: p.read_text(encoding="utf-8"),
        "grn_voice": lambda p: sie_io.transcribe(p, art.get("lang")),
        "grn_photo": sie_io.ocr_image,
        "grn_text": lambda p: p.read_text(encoding="utf-8"),
    }[art["kind"]](p)


def process(case_dir: Path) -> dict:
    case = json.loads((case_dir / "case.json").read_text(encoding="utf-8"))
    catalogue = _load("catalogue.json")
    by_sku = {c["sku"]: c for c in catalogue}
    supplier = next(s for s in _load("suppliers.json") if s["phone"] == case["sender"])
    po = next(p for p in _load("pos.json") if p["po"] == case["po"])
    processed = _load("ledger.json")["processed_invoices"].get(supplier["id"], [])
    scorer = matching.difflib_scorer if sie_io.OFFLINE else sie_io.embed_scorer

    inv_lines, recv_lines, header = [], [], {"invoice_no": None, "gstin": None}
    for art in case["artifacts"]:
        doc = sie_io.extract_doc(read_artifact(case_dir, art))
        if art["kind"].startswith("invoice"):
            inv_lines += doc["lines"]
            header["invoice_no"] = header["invoice_no"] or doc.get("invoice_no")
            header["gstin"] = header["gstin"] or doc.get("gstin")
        else:
            recv_lines += doc["lines"]

    reasons: list[str] = []
    lines: list[dict] = []
    status = "APPROVE_PENDING_HUMAN"

    def raise_to(new: str):
        nonlocal status
        if STATUS_RANK[new] > STATUS_RANK[status]:
            status = new

    if not inv_lines:
        raise_to("ASK"); reasons.append("could not read any invoice lines")
    if not recv_lines:
        raise_to("ASK"); reasons.append("no goods-received note (GRN) found for this invoice")

    def resolve(src: list[dict]) -> dict[str, dict]:
        out: dict[str, dict] = {}
        for ln in src:
            ln = {**ln, "ref": clean_ref(ln["ref"], ln["qty"]),
                  "ref_roman": clean_ref(ln.get("ref_roman") or "", ln["qty"]) or None}
            m = matching.decide(ln["ref"], catalogue, scorer)
            if m.status != "matched" and ln.get("ref_roman") and ln["ref_roman"] != ln["ref"]:
                m2 = matching.decide(ln["ref_roman"], catalogue, scorer)  # retry on Roman-script form
                if m2.status == "matched":
                    m = m2
            if m.status != "matched":
                raise_to("ASK")
                opts = ", ".join(f"{by_sku[s]['name']} ({v})" for s, v in m.candidates[:2])
                reasons.append(f"'{ln['ref']}' is {m.status} (confidence {m.confidence}); closest: {opts}")
                lines.append({"ref": ln["ref"], "sku": None, "match": m.status,
                              "confidence": m.confidence, "candidates": m.candidates})
                continue
            cur = out.setdefault(m.sku, {"qty": 0, "rate": ln.get("rate"), "ref": ln["ref"], "conf": m.confidence})
            cur["qty"] += ln["qty"]
        return out

    inv, recv = resolve(inv_lines), resolve(recv_lines)
    po_by_sku = {l["sku"]: l for l in po["lines"]}
    total = 0.0
    for sku, i in inv.items():
        item, pl = by_sku[sku], po_by_sku.get(sku)
        row = {"ref": i["ref"], "sku": sku, "match": "matched", "confidence": i["conf"],
               "po_qty": pl["qty"] if pl else 0, "inv_qty": i["qty"],
               "recv_qty": recv.get(sku, {}).get("qty", 0), "payable_qty": 0, "amount": 0.0}
        if not pl:
            raise_to("HOLD"); reasons.append(f"{sku} is not on {po['po']}")
        elif not rules.rate_ok(i["rate"], pl["rate"]):
            raise_to("HOLD"); reasons.append(f"{sku} billed at {i['rate']}, PO rate is {pl['rate']} (>2% off)")
        else:
            q = rules.payable_qty(pl["qty"], i["qty"], row["recv_qty"])
            row["payable_qty"], row["amount"] = q, rules.line_amount(q, pl["rate"], item["gst_pct"])
            if q < i["qty"]:
                raise_to("PARTIAL_PENDING_HUMAN")
                reasons.append(f"{sku}: billed {i['qty']}, received {row['recv_qty']}; paying for {q} only")
        total += row["amount"]
        lines.append(row)

    if rules.is_duplicate(header["invoice_no"], processed):
        raise_to("HOLD"); reasons.append(f"invoice {header['invoice_no']} was already processed")
    if not rules.gstin_ok(header["gstin"], supplier["gstin"]):
        raise_to("HOLD"); reasons.append("GSTIN on invoice does not match supplier master")
    if not rules.within_credit(supplier["outstanding"], total, supplier["credit_limit"]):
        raise_to("HOLD")
        reasons.append(f"outstanding {supplier['outstanding']:.0f} + {total:.0f} exceeds credit limit {supplier['credit_limit']}")

    payable = round(total if status in ("APPROVE_PENDING_HUMAN", "PARTIAL_PENDING_HUMAN") else 0.0, 2)
    reasons = list(dict.fromkeys(reasons))  # same ref flagged on invoice and GRN -> report once
    why = "; ".join(reasons) or "three-way match clean"
    text = sie_io.compose_reply(status, supplier["lang"], supplier["name"], header["invoice_no"] or "", why)
    ok, g = sie_io.guard(text)
    if not ok:  # LLM draft blocked: retry once with the fixed, pre-approved template
        blocked = g
        text = sie_io.compose_reply(status, supplier["lang"], supplier["name"],
                                    header["invoice_no"] or "", why, template_only=True)
        ok, g = sie_io.guard(text)
        g = f"llm draft blocked ({blocked}); template used: {g}"
    state = "blocked_by_guard" if not ok else ("queued_until_human_approval" if payable > 0 else "ready_to_send")
    return {
        "case": case["id"], "mode": "offline-baseline" if sie_io.OFFLINE else "sie",
        "supplier": supplier["id"], "po": po["po"], "invoice_no": header["invoice_no"],
        "status": status, "payable_amount": payable, "needs_human_approval": payable > 0,
        "reasons": reasons or ["three-way match clean"], "lines": lines,
        "messages": [{"to": supplier["phone"], "lang": supplier["lang"], "text": text,
                      "guard": {"ok": ok, "detail": g}, "send_state": state}],
    }
