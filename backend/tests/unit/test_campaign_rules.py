"""Checklist schema, rule evaluation and detection limits: FR-CMP-03, 08, 09."""

import json

import pytest

from app.core.campaign_rules import (
    CheckInput,
    Checklist,
    ManualCheck,
    detection_limits,
    evaluate,
    failures,
    find_banned,
    parse_checklist,
)
from app.prompts.loader import CHECKLIST_SCHEMA_FILE
from app.schemas.campaigns import (
    Checklist as ChecklistModel,
)
from app.schemas.campaigns import (
    ChecklistOutputError,
    checklist_json_schema,
    parse_checklist_draft,
)


def inp(**kw: object) -> CheckInput:
    base: dict[str, object] = {
        "duration_s": 30.0,
        "watermark_applied": True,
        "captions_present": True,
        "spoken_text": "hello there and welcome",
        "caption_text": "hello there and welcome",
        "headline": "A friendly welcome",
    }
    base.update(kw)
    return CheckInput(**base)  # type: ignore[arg-type]


def by_rule(results: list) -> dict:  # type: ignore[type-arg]
    return {r.rule: r for r in results}


def test_fr_cmp_03_empty_checklist_has_no_rules() -> None:
    assert Checklist().is_empty
    assert evaluate(Checklist(), inp()) == []
    assert parse_checklist(None).is_empty
    assert parse_checklist({"min_s": "x", "banned_phrases": [" ", 3]}).banned_phrases == ("3",)


def test_fr_cmp_03_schema_file_matches_model() -> None:
    assert json.loads(CHECKLIST_SCHEMA_FILE.read_text()) == checklist_json_schema()
    assert set(checklist_json_schema()["required"]) == {
        "min_s",
        "max_s",
        "watermark_required",
        "captions_required",
        "banned_phrases",
        "manual_checks",
    }


def test_fr_cmp_03_model_rejects_inconsistent_checklists() -> None:
    with pytest.raises(ValueError, match="min_s"):
        ChecklistModel(min_s=60, max_s=30)
    with pytest.raises(ValueError, match="different"):
        ChecklistModel(manual_checks=[{"id": "a", "label": "x"}, {"id": "a", "label": "y"}])
    assert ChecklistModel().model_dump()["manual_checks"] == []


def test_fr_cmp_03_draft_parser_repairs_cosmetic_problems() -> None:
    reply = json.dumps(
        {
            "min_s": 0,
            "max_s": 45,
            "watermark_required": True,
            "captions_required": False,
            "banned_phrases": ["Damn", "damn ", "  "],
            "manual_checks": [
                {"id": "Show The Product!", "label": "Show the product"},
                {"id": "", "label": "Show the product"},
            ],
        }
    )
    draft = parse_checklist_draft(reply)
    assert draft.min_s is None and draft.max_s == 45
    assert draft.banned_phrases == ["Damn"]
    assert [c.id for c in draft.manual_checks] == ["show-the-product", "show-the-product-2"]


@pytest.mark.parametrize("reply", ["", "not json", "[]", '{"min_s": 90, "max_s": 30}'])
def test_fr_cmp_03_draft_parser_rejects_invalid_output(reply: str) -> None:
    with pytest.raises(ChecklistOutputError):
        parse_checklist_draft(reply)


def test_fr_cmp_09_length_rule() -> None:
    ck = Checklist(min_s=20, max_s=60)
    assert by_rule(evaluate(ck, inp(duration_s=30)))["length"].ok
    assert by_rule(evaluate(ck, inp(duration_s=60.1)))["length"].ok  # encoder rounding
    short = by_rule(evaluate(ck, inp(duration_s=12)))["length"]
    assert not short.ok and "shorter than the minimum of 20s" in short.reason
    long = by_rule(evaluate(ck, inp(duration_s=75)))["length"]
    assert not long.ok and "longer than the maximum of 60s" in long.reason
    assert by_rule(evaluate(Checklist(max_s=60), inp(duration_s=5)))["length"].ok


def test_fr_cmp_09_watermark_and_captions_rules() -> None:
    ck = Checklist(watermark_required=True, captions_required=True)
    ok = by_rule(evaluate(ck, inp()))
    assert ok["watermark"].ok and ok["captions"].ok
    bad = by_rule(evaluate(ck, inp(watermark_applied=False, captions_present=False)))
    assert not bad["watermark"].ok and "re-cut" in bad["watermark"].reason
    assert not bad["captions"].ok
    # not required: no result at all
    assert evaluate(Checklist(), inp(watermark_applied=False)) == []


def test_fr_cmp_09_banned_phrases_whole_word_case_insensitive() -> None:
    assert find_banned(["ass"], {"spoken words": "a class of bass"}) == []
    assert find_banned(["ass"], {"spoken words": "what an ASS."}) == [("ass", "spoken words")]
    assert find_banned(["buy now"], {"captions": "Buy   NOW, friends"}) == [("buy now", "captions")]
    assert find_banned(["حرام"], {"spoken words": "هذا حرام تماما"}) == [("حرام", "spoken words")]
    ck = Checklist(banned_phrases=("casino", "free money"))
    results = by_rule(
        evaluate(
            ck, inp(spoken_text="no problem", caption_text="Free Money!", headline="Casino night")
        )
    )
    rule = results["banned_phrases"]
    assert not rule.ok
    assert (
        '"casino" in the headline' in rule.reason and '"free money" in the captions' in rule.reason
    )
    assert by_rule(evaluate(ck, inp()))["banned_phrases"].ok


def test_fr_cmp_09_manual_checks_must_be_ticked() -> None:
    ck = Checklist(
        manual_checks=(ManualCheck("logo", "No other logos"), ManualCheck("tag", "Hashtag"))
    )
    results = by_rule(evaluate(ck, inp(manual_checks={"logo": True})))
    assert results["manual:logo"].ok and not results["manual:tag"].ok
    assert [r.rule for r in failures(list(results.values()))] == ["manual:tag"]
    assert results["manual:tag"].to_json() == {
        "rule": "manual:tag",
        "label": "Hashtag",
        "ok": False,
        "reason": "Not ticked yet. Tick it once you have checked.",
    }


def test_fr_cmp_08_detection_limits_replace_defaults_and_drop_overrun() -> None:
    d = dict(min_s=20.0, max_s=60.0, overrun_s=10.0)
    assert detection_limits(None, **d).max_s == 60.0
    assert detection_limits(Checklist(), **d) == detection_limits(None, **d)
    capped = detection_limits(Checklist(min_s=15, max_s=30), **d)
    assert (capped.min_s, capped.max_s, capped.overrun_s) == (15, 30, 0.0)
    only_min = detection_limits(Checklist(min_s=45), **d)
    assert (only_min.min_s, only_min.max_s, only_min.overrun_s) == (45, 60, 10.0)
    big_min = detection_limits(Checklist(min_s=90), **d)
    assert big_min.min_s == 90 and big_min.max_s == 90
    small_max = detection_limits(Checklist(max_s=10), **d)
    assert (small_max.min_s, small_max.max_s) == (10, 10)
