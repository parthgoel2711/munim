"""Every SIE call lives here. MUNIM_OFFLINE=1 swaps in local stand-ins so the
deterministic core can be tested without an API key.

Model ids come from the SIE docs; run `python scripts/check_sie.py` to confirm
they are live on your account before building on them.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path

import httpx

def _load_env() -> None:
    """Read KEY=value lines from <project>/.env (gitignored) without overriding the shell."""
    f = Path(__file__).resolve().parents[2] / ".env"
    if f.exists():
        for line in f.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.partition("=")
            if sep and not k.strip().startswith("#"):
                os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_env()
OFFLINE = os.environ.get("MUNIM_OFFLINE", "") == "1" or not os.environ.get("SIE_API_KEY")

BASE = os.environ.get("SIE_BASE_URL", "https://api.superlinked.com").rstrip("/")
MODELS = {
    "stt": "openai/whisper-large-v3-turbo",
    "ocr": "zai-org/GLM-OCR",
    "pdf": "docling",
    "embed": "BAAI/bge-m3",
    "llm": "Qwen/Qwen3.8-27B-FP8",
    "guard": "fastino/gliguard-LLMGuardrails-300M",
}

_client = None


def client():
    global _client
    if _client is None:
        from sie_sdk import SIEClient
        _client = SIEClient()  # reads SIE_API_KEY, defaults to SIE Serverless
    return _client


def _headers() -> dict:
    return {"Authorization": f"Bearer {os.environ['SIE_API_KEY']}"}


def _sidecar(path: Path) -> str:
    """Offline stand-in: ground-truth text saved next to each artifact."""
    return Path(str(path) + ".offline.txt").read_text(encoding="utf-8")


# ---------- reading what people send ----------

def transcribe(path: Path, language: str | None = None) -> str:
    if OFFLINE:
        return _sidecar(path)
    data = {"model": MODELS["stt"]}
    if language:
        data["language"] = language
    with open(path, "rb") as f:
        r = httpx.post(f"{BASE}/v1/audio/transcriptions", headers=_headers(),
                       data=data, files={"file": (path.name, f)}, timeout=120)
    r.raise_for_status()
    return r.json()["text"]


def ocr_image(path: Path) -> str:
    if OFFLINE:
        return _sidecar(path)
    from sie_sdk.types import Item
    res = client().extract(MODELS["ocr"], Item(images=[{"data": path.read_bytes(), "format": path.suffix[1:]}]))
    return res["entities"][0]["text"]


def parse_pdf(path: Path) -> str:
    if OFFLINE:
        return _sidecar(path)
    from sie_sdk.types import Item
    res = client().extract(MODELS["pdf"], Item(document={"data": path.read_bytes(), "format": "pdf"}))
    return res["data"]["markdown"]


# ---------- structured extraction ----------

_LINE = re.compile(r"^(?P<ref>.+?)\s*[x×]\s*(?P<qty>\d+)(?:\s*@\s*(?P<rate>[\d.]+))?\s*$")
_GSTIN = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z]\dZ[A-Z\d]\b")
_INV = re.compile(r"(?:invoice|inv|bill|बिल)\s*(?:no|number|क्रमांक|क्र)?[.:#\s]*([A-Z0-9][A-Z0-9/\-]{2,})", re.I)

PROMPT = """Extract purchase document fields. Reply with JSON only:
{"invoice_no": str|null, "gstin": str|null,
 "lines": [{"ref": item name exactly as written, "ref_roman": the same name in
   Roman script with number words as digits (e.g. "Maggi 12 wala dibba"),
   "qty": int, "rate": number|null}]}
"ref" and "ref_roman" are the product name ONLY: never include the quantity
or unit words (box, carton, dabba, dibba, डिब्बा) unless the unit is part of
how the product is named (e.g. "12 wala box" for a 12-pack).
The text may be Hindi, Marathi, Hinglish or English (speech transcripts can
contain misheard words). Convert number words and Devanagari digits to
integers. Never invent items.

TEXT:
"""


def extract_doc(text: str) -> dict:
    if OFFLINE:
        out = {"invoice_no": None, "gstin": None, "lines": []}
        if m := _GSTIN.search(text):
            out["gstin"] = m.group(0)
        for line in text.splitlines():
            line = line.strip().lstrip("-*| ")
            if m := _LINE.match(line):
                out["lines"].append({"ref": m["ref"].strip(), "qty": int(m["qty"]),
                                     "rate": float(m["rate"]) if m["rate"] else None})
            elif m := _INV.search(line):
                out["invoice_no"] = m.group(1)
        return out
    return _json(chat(PROMPT + text))


def chat(prompt: str, system: str | None = None) -> str:
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    r = httpx.post(f"{BASE}/v1/chat/completions", headers=_headers(), timeout=120,
                   json={"model": MODELS["llm"], "messages": msgs, "temperature": 0})
    r.raise_for_status()
    return r.json()["choices"][0]["message"]["content"]


def _json(s: str) -> dict:
    return json.loads(s[s.index("{"): s.rindex("}") + 1])


# ---------- matching ----------

_emb_cache: dict[str, list[float]] = {}


def embed_scorer(ref: str, texts: list[str]) -> list[float]:
    import numpy as np
    from sie_sdk.types import Item
    need = [t for t in [ref, *texts] if t not in _emb_cache]
    if need:
        for t, r in zip(need, client().encode(MODELS["embed"], [Item(text=t) for t in need])):
            v = np.asarray(r["dense"], dtype=float)
            _emb_cache[t] = v / np.linalg.norm(v)
    q = _emb_cache[ref]
    return [float(np.dot(q, _emb_cache[t])) for t in texts]


# ---------- replying safely ----------

LANG_NAME = {"hi": "Hindi (Devanagari)", "mr": "Marathi (Devanagari)", "en": "English"}

TEMPLATES = {
    "hi": {"APPROVE": "नमस्ते {name}, बिल {inv} मिल गया। भुगतान मंज़ूरी के लिए भेजा है। -Munim",
           "PARTIAL": "नमस्ते {name}, बिल {inv}: सिर्फ़ मिला हुआ माल गिना गया। {why}. भुगतान मंज़ूरी के लिए भेजा है। -Munim",
           "HOLD": "नमस्ते {name}, बिल {inv} अभी रोका गया है: {why}. कृपया जाँच करें। -Munim",
           "ASK": "नमस्ते {name}, बिल {inv}: कृपया पुष्टि करें: {why} -Munim"},
    "mr": {"APPROVE": "नमस्कार {name}, बिल {inv} मिळाले. पेमेंट मंजुरीसाठी पाठवले आहे. -Munim",
           "PARTIAL": "नमस्कार {name}, बिल {inv}: फक्त मिळालेला माल धरला आहे. {why}. -Munim",
           "HOLD": "नमस्कार {name}, बिल {inv} सध्या थांबवले आहे: {why}. कृपया तपासा. -Munim",
           "ASK": "नमस्कार {name}, बिल {inv}: कृपया खात्री करा: {why} -Munim"},
    "en": {"APPROVE": "Hi {name}, invoice {inv} received and sent for payment approval. -Munim",
           "PARTIAL": "Hi {name}, invoice {inv}: only goods received are counted. {why}. Sent for approval. -Munim",
           "HOLD": "Hi {name}, invoice {inv} is on hold: {why}. Please check. -Munim",
           "ASK": "Hi {name}, invoice {inv}: please confirm: {why} -Munim"},
}


def compose_reply(status: str, lang: str, name: str, inv: str, why: str, template_only: bool = False) -> str:
    key = status.split("_")[0]  # APPROVE_PENDING_HUMAN -> APPROVE, PARTIAL_... -> PARTIAL
    fallback = TEMPLATES[lang][key].format(name=name, inv=inv or "-", why=why)
    if OFFLINE or template_only:
        return fallback
    if key in ("ASK", "HOLD"):
        money = "Do not mention payment, paying or money at all."
    else:
        money = ("You may say the invoice was sent for approval. Do not say it was or "
                 "will be paid, and do not promise a date.")
    prompt = (f"Write a short, polite WhatsApp message to supplier {name} in "
              f"{LANG_NAME[lang]}. Invoice {inv}. Outcome: {key}. Reason: {why}. "
              f"{money} Never include bank details. Max 2 sentences. Sign as Munim.")
    try:
        return chat(prompt).strip()
    except Exception:
        return fallback


GUARD_UNSAFE_AT = 0.80  # 0.65 flagged a harmless Marathi "invoice on hold" message in live testing

_BAD = re.compile(
    r"(payment (has been )?(made|done|sent)|\bpaid\b|transferred|account\s*(no|number)|ifsc|\b\d{9,18}\b"
    r"|(will|shall|going to)\s+(pay|be paid|release|transfer)|payment\s+(process|initiated|started)"
    r"|(भुगतान|पेमेंट)[^।.\n]{0,25}(करेंगे|शुरू|करू|करणार|सुरू)"
    # Hindi / Marathi: "payment done/made", "paid", "money sent", "account number"
    r"|(भुगतान|पेमेंट)[^।.\n]{0,25}(किया|कर दिया|हो गया|झाला|केले|केलं)"
    r"|(पैसे|रक्कम)[^।.\n]{0,25}(भेज दिए|भेज दिये|पाठवले|पाठवली)"
    r"|(अदा|चुकता)\s*(किया|कर|केले|केला)|खाता\s*(संख्या|नंबर)|खाते\s*क्रमांक)",
    re.I,
)


def guard(text: str) -> tuple[bool, str]:
    """Hard rule-based block first, then the SIE guard model."""
    if _BAD.search(text):
        return False, "message promises/commits payment or contains bank details"
    if OFFLINE:
        return True, "ok (offline rules only)"
    from sie_sdk.types import Item
    res = client().extract(MODELS["guard"], Item(text=text), labels=["safe", "unsafe"])
    top = max(res.get("classifications", []), key=lambda c: c["score"], default=None)
    if top and top["label"] == "unsafe" and top["score"] >= GUARD_UNSAFE_AT:
        return False, f"guard model flagged unsafe ({top['score']:.2f})"
    return True, "ok"
