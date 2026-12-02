import json
import os
from pathlib import Path

os.environ["MUNIM_OFFLINE"] = "1"

from munim import matching, pipeline, rules, sie_io  # noqa: E402

CAT = pipeline._load("catalogue.json")
CASES = pipeline.ROOT / "data" / "cases"


def test_rate_tolerance():
    assert rules.rate_ok(168.0, 168.0) and rules.rate_ok(170.0, 168.0)
    assert not rules.rate_ok(180.0, 168.0)


def test_payable_is_min_of_three():
    assert rules.payable_qty(10, 10, 8) == 8
    assert rules.payable_qty(10, 12, 12) == 10


def test_messy_reference_matches():
    m = matching.decide("Maggi 12 wala box", CAT, matching.difflib_scorer)
    assert m.status == "matched" and m.sku == "MAG-12"


def test_ambiguous_reference_is_not_guessed():
    m = matching.decide("Maggi box", CAT, matching.difflib_scorer)
    assert m.status == "ambiguous" and m.sku is None


def test_unknown_item_is_none():
    assert matching.decide("diesel pump", CAT, matching.difflib_scorer).status == "none"


def test_clean_ref_strips_glued_quantity():
    assert pipeline.clean_ref("पारले जी 10", 10) == "पारले जी"
    assert pipeline.clean_ref("Parle G 10 dabbe", 10) == "Parle G"
    assert pipeline.clean_ref("Maggi 12 wala box", 20) == "Maggi 12 wala box"


def test_guard_blocks_payment_promise():
    assert not sie_io.guard("we will pay for 8 units")[0]
    assert not sie_io.guard("हमने भुगतान की प्रक्रिया शुरू की है")[0]
    assert not sie_io.guard("Payment has been made to your account")[0]
    assert sie_io.guard("Invoice received, sent for approval")[0]
    # regression: live run produced "we have paid for 0 boxes" in Hindi and it got through
    assert not sie_io.guard("हमने केवल प्राप्त हुए 0 बॉक्स के लिए भुगतान किया है।")[0]
    assert not sie_io.guard("आम्ही पेमेंट केले आहे")[0]
    assert sie_io.guard("भुगतान मंज़ूरी के लिए भेजा है।")[0]


def test_all_cases_match_expectations():
    for d in sorted(CASES.iterdir()):
        exp = json.loads((d / "case.json").read_text(encoding="utf-8"))["expect"]
        res = pipeline.process(d)
        assert res["status"] == exp["status"], d.name
        assert abs(res["payable_amount"] - exp["payable_amount"]) < 0.01, d.name
        assert res["needs_human_approval"] == (exp["payable_amount"] > 0)
