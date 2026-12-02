"""Business rules: pure functions, no I/O. Every outcome carries a reason."""
from __future__ import annotations

RATE_TOLERANCE = 0.02


def rate_ok(invoice_rate: float | None, po_rate: float) -> bool:
    if invoice_rate is None:
        return True
    return abs(invoice_rate - po_rate) / po_rate <= RATE_TOLERANCE


def payable_qty(po_qty: int, inv_qty: int, recv_qty: int) -> int:
    """Pay only for what was ordered, billed AND physically received."""
    return max(0, min(po_qty, inv_qty, recv_qty))


def line_amount(qty: int, rate: float, gst_pct: float) -> float:
    return round(qty * rate * (1 + gst_pct / 100), 2)


def is_duplicate(invoice_no: str | None, processed: list[str]) -> bool:
    if not invoice_no:
        return False
    norm = lambda s: s.replace(" ", "").upper()  # noqa: E731
    return norm(invoice_no) in {norm(p) for p in processed}


def gstin_ok(invoice_gstin: str | None, master_gstin: str) -> bool:
    return invoice_gstin is None or invoice_gstin.strip().upper() == master_gstin


def within_credit(outstanding: float, new_amount: float, limit: float) -> bool:
    return outstanding + new_amount <= limit
