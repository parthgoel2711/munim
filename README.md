# Munim: purchase desk agent for Indian MSMEs

- **Workflow:** The accounts clerk at a small FMCG distributor checks every supplier bill against the purchase order and what the godown actually received (a three-way match) before approving payment. Today they do it by hand, across WhatsApp, calls and paper.
- **Input:** A GST invoice as PDF or WhatsApp text, plus a goods-received note as a Hindi voice note, a photo of a handwritten chit, or text, in English, Hinglish, Hindi or Marathi.
- **Action:** Outputs a structured decision (`APPROVE_PENDING_HUMAN`, `PARTIAL_PENDING_HUMAN`, `ASK` or `HOLD`) with per-line payable amounts and reasons, and a reply to the supplier in their language. Nothing that commits money is sent or paid until a person approves.
- **Proof:** `python -m munim.cli eval` checks each case against a labelled expected outcome and prints status and amount accuracy, with and without SIE models (see Results).

Superlinked has permission to republish this project as an example.

## What it handles

| Case | Inputs | Languages | Outcome |
|---|---|---|---|
| c1 | PDF invoice + voice note | English, Hindi | Clean match, queued for approval |
| c2 | WhatsApp text + handwritten photo | Hinglish | Partial: 2 cartons damaged, pays for 8 of 10; "Maggi 12 wala box" matched to `MAG-12` |
| c3 | WhatsApp text + text GRN | Marathi | Held: duplicate invoice `JD/2291` |
| c4 | PDF invoice + chit photo | English | Held: would exceed supplier credit limit |
| c5 | WhatsApp text + voice note | Hinglish, Hindi | Asks: "Maggi box" could be the 12-pack or the 48-pack, so it does not guess |

## How SIE is used

| Step | SIE capability | Model |
|---|---|---|
| Voice note to text | audio transcription | `openai/whisper-large-v3-turbo` |
| Handwritten chit to text | OCR | `zai-org/GLM-OCR` |
| PDF invoice to text | document to markdown | `docling` |
| Messy name to catalogue SKU | embeddings | `BAAI/bge-m3` |
| Text to typed fields, replies | generation | `Qwen/Qwen3.8-27B-FP8` |
| Check every outgoing message | guard | `fastino/gliguard-LLMGuardrails-300M` plus hard rules |

A match is accepted only if the top score is at least 0.75 and beats the runner-up SKU by 0.05. Otherwise the agent asks. Below 0.50 it reports no match.

## Run it

```bash
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/python scripts/make_samples.py          # regenerate demo cases
export SIE_API_KEY=sk-sie-...                     # US-region key from console.superlinked.com
.venv/bin/python scripts/check_sie.py             # confirm model ids are live
.venv/bin/python -m munim.cli eval                # all five cases
.venv/bin/python -m munim.cli run data/cases/c2   # one case, full JSON
.venv/bin/python -m pytest                        # offline tests, no key needed
```

Without `SIE_API_KEY` (or with `MUNIM_OFFLINE=1`) it runs a local baseline: difflib matching and regex extraction on text sidecars. That is the "without SIE" row in the results.

## Safety

- Any decision with money to pay waits for human approval (`needs_human_approval`).
- Every outgoing message passes the guard. Messages that promise payment or contain bank details are blocked.
- The agent never picks between ambiguous SKUs.

## Results

TODO: fill in after a live run. Baseline (offline, on the clean synthetic sidecars): 5/5. The real comparison is on noisy inputs, so add more cases with real photos and recorded voice notes.

## Closest existing product

TODO: name the closest product (for example Zoho Books bill capture or Vyapar) and what this handles that it doesn't (voice-note GRNs, Marathi and Hinglish, refuse-to-guess matching).

## Status

All six models confirmed live with `scripts/check_sie.py`. Live run on the 5 synthetic cases: 5/5 status and amount (single run; Whisper and the LLM are not fully deterministic, so repeat before quoting). Live testing found and fixed three issues: Whisper garbling Hindi item names (fixed with a Roman-script retry), the LLM gluing quantities onto names, and LLM replies promising payment in Hindi that an English-only guard missed.
