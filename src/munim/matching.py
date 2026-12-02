"""Match a messy item reference to a catalogue SKU, with confidence.

The same decision rule is used with either scorer (SIE embeddings or the
offline difflib baseline), so the SIE-vs-baseline comparison is fair.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

ACCEPT = 0.75   # top score needed to auto-match
MARGIN = 0.05   # top must beat the runner-up SKU by this much
FLOOR = 0.50    # below this there is no candidate at all


@dataclass
class Match:
    ref: str
    status: str                 # matched | ambiguous | none
    sku: str | None = None
    confidence: float = 0.0
    candidates: list[tuple[str, float]] = field(default_factory=list)


def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().strip())


def texts_for(item: dict) -> list[str]:
    return [_norm(item["name"])] + [_norm(a) for a in item["aliases"]]


def difflib_scorer(ref: str, texts: list[str]) -> list[float]:
    r = _norm(ref)
    return [difflib.SequenceMatcher(None, r, t).ratio() for t in texts]


def decide(ref: str, catalogue: list[dict], scorer) -> Match:
    """scorer(ref, texts) -> one similarity per text."""
    per_sku: list[tuple[str, float]] = []
    for item in catalogue:
        scores = scorer(ref, texts_for(item))
        per_sku.append((item["sku"], float(max(scores))))
    per_sku.sort(key=lambda x: x[1], reverse=True)
    top_sku, top = per_sku[0]
    second = per_sku[1][1] if len(per_sku) > 1 else 0.0
    cands = [(s, round(v, 3)) for s, v in per_sku[:3]]
    if top < FLOOR:
        return Match(ref, "none", None, round(top, 3), cands)
    if top < ACCEPT or (top - second) < MARGIN:
        return Match(ref, "ambiguous", None, round(top, 3), cands)
    return Match(ref, "matched", top_sku, round(top, 3), cands)
