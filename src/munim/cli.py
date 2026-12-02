"""python -m munim.cli run data/cases/c1   |   python -m munim.cli eval"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from . import pipeline, sie_io

CASES = pipeline.ROOT / "data" / "cases"
OUT = pipeline.ROOT / "out"


def run(case_dir: Path) -> dict:
    res = pipeline.process(case_dir)
    OUT.mkdir(exist_ok=True)
    (OUT / f"{res['case']}.{res['mode']}.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    return res


def evaluate() -> None:
    rows, ok_status, ok_amount = [], 0, 0
    dirs = sorted(d for d in CASES.iterdir() if (d / "case.json").exists())
    for d in dirs:
        exp = json.loads((d / "case.json").read_text(encoding="utf-8"))["expect"]
        res = run(d)
        s = res["status"] == exp["status"]
        a = abs(res["payable_amount"] - exp["payable_amount"]) < 0.01
        ok_status += s; ok_amount += a
        rows.append((res["case"], exp["status"], res["status"], exp["payable_amount"], res["payable_amount"], s and a))
    print(f"mode: {'offline-baseline' if sie_io.OFFLINE else 'SIE'}")
    print(f"{'case':<5}{'expected':<24}{'got':<24}{'exp ₹':>10}{'got ₹':>10}  pass")
    for r in rows:
        print(f"{r[0]:<5}{r[1]:<24}{r[2]:<24}{r[3]:>10}{r[4]:>10}  {'✓' if r[5] else '✗'}")
    n = len(rows)
    print(f"status accuracy {ok_status}/{n}, amount accuracy {ok_amount}/{n}")


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "eval"
    if cmd == "run":
        print(json.dumps(run(Path(sys.argv[2])), ensure_ascii=False, indent=2))
    else:
        evaluate()
