"""Phase 3 integration: FR-HLT-01..13 against real Postgres and Redis, with a MOCKED LLM."""

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.llm.base import LLMError
from app.db import get_engine
from app.models.candidate import Candidate
from tests.conftest import FIXTURES
from tests.integration.conftest import EmptyLLM
from tests.integration.helpers import make_client
from tests.integration.hl_helpers import (
    ScriptedLLM,
    hl_env,
    make_source,
    normalized,
    run_detect,
    window_replies,
)

pytestmark = pytest.mark.integration
_ = hl_env  # fixture re-exported for pytest

LOUDNESS = [-50.0 + (i % 40) for i in range(360)]


@pytest.fixture
def client(hl_env: Path) -> TestClient:
    return make_client()


def use_llm(monkeypatch: pytest.MonkeyPatch, llm: Any) -> Any:
    monkeypatch.setattr("app.pipeline.stages.detect_highlights.create_provider", lambda s: llm)
    return llm


def stage_run(client: TestClient, sid: str) -> dict[str, Any]:
    detail = client.get(f"/api/sources/{sid}").json()
    return next(s for s in detail["stages"] if s["stage"] == "detect_highlights")


def candidates(client: TestClient, sid: str, all_: bool = False) -> list[dict[str, Any]]:
    res = client.get(f"/api/sources/{sid}/candidates", params={"all": all_})
    assert res.status_code == 200, res.text
    body: list[dict[str, Any]] = res.json()
    return body


def count_rows() -> int:
    with Session(get_engine()) as session:
        return session.scalar(select(func.count()).select_from(Candidate)) or 0


# ---- golden file ------------------------------------------------------------------------------


def test_fr_hlt_golden_candidates_from_canned_llm(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = use_llm(monkeypatch, ScriptedLLM(window_replies()))
    sid = str(make_source(loudness=LOUDNESS))
    run_detect(UUID(sid))
    run = stage_run(client, sid)
    assert run["status"] == "done", run
    out = run["output_ref"]
    assert (out["windows"], out["proposals"], out["kept"]) == (2, 7, 4)
    assert out["model"] == "fake-gemma" and out["prompt_version"] == "highlights-v1"
    assert len(llm.prompts) == 2
    assert "[0-5] 00:00 w0 w1 w2 w3 w4 w5" in llm.prompts[0]  # FR-HLT-01 line format
    assert "[96-101] 02:40" in llm.prompts[1] and "[0-5] 00:00" not in llm.prompts[1]
    assert llm.schemas[0]["title"] == "HighlightCandidates"
    assert llm.unloaded == 1  # FR-HLT-13: VRAM released for the next GPU job

    actual = normalized(candidates(client, sid, all_=True))
    golden = FIXTURES / "highlights_expected.json"
    if not golden.exists():
        golden.write_text(json.dumps(actual, indent=1) + "\n")
    expected = json.loads(golden.read_text())
    assert actual == expected


# ---- idempotency and retries ------------------------------------------------------------------


def test_fr_hlt_rerun_replaces_only_gemma_candidates(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, ScriptedLLM(window_replies()))
    sid_u = make_source(loudness=LOUDNESS)
    sid = str(sid_u)
    run_detect(sid_u)
    imported = client.post(
        f"/api/sources/{sid}/candidates/import",
        json={"content": json.dumps({"candidates": [_proposal(186, 200, "Far away")]})},
    )
    assert imported.status_code == 200, imported.text
    first = normalized(candidates(client, sid, all_=True))
    total = count_rows()

    use_llm(monkeypatch, ScriptedLLM(window_replies()))
    run_detect(sid_u)
    assert count_rows() == total
    assert normalized(candidates(client, sid, all_=True)) == first
    assert any(c["origin"] == "claude_import" for c in candidates(client, sid))


def test_fr_hlt_08_invalid_output_is_retried_then_accepted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = window_replies()
    llm = use_llm(monkeypatch, ScriptedLLM(["not json", '{"candidates": [{}]}', good[0], good[1]]))
    sid_u = make_source()
    run_detect(sid_u)
    run = stage_run(client, str(sid_u))
    assert run["status"] == "done", run
    assert run["output_ref"]["invalid_reply_retries"] == 2
    assert len(llm.prompts) == 4
    assert "rejected" in llm.prompts[1] and "Not valid JSON" in llm.prompts[1]
    assert "candidates[0].start_word" in llm.prompts[2]
    assert "rejected" not in llm.prompts[3]  # a new window starts from the clean prompt


def test_fr_hlt_08_retries_exhausted_fails_with_a_clear_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = use_llm(monkeypatch, ScriptedLLM(["garbage"]))
    sid_u = make_source()
    run_detect(sid_u)
    run = stage_run(client, str(sid_u))
    assert run["status"] == "failed"
    assert run["attempts"] == 1  # not retryable: three tries already failed
    assert len(llm.prompts) == 3  # 1 try + llm_max_retries (2)
    err = run["error"]
    assert "Detect highlights failed" in err and "window 1" in err and "3 tries" in err
    assert "Retry the stage" in err  # NFR-U2: what to do next
    assert llm.unloaded == 1
    assert count_rows() == 0
    assert client.get(f"/api/sources/{sid_u}").json()["status"] == "failed"


def test_fr_hlt_09_ollama_down_is_retried_then_fails_readably(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = use_llm(monkeypatch, ScriptedLLM([LLMError("Ollama is not reachable at http://x")]))
    sid_u = make_source()
    run_detect(sid_u)
    run = stage_run(client, str(sid_u))
    assert run["status"] == "failed" and run["attempts"] == 2
    assert (
        "Ollama is not reachable" in run["error"] and "Check that Ollama is running" in run["error"]
    )
    assert len(llm.prompts) == 2


def test_fr_hlt_09_missing_model_is_not_retried(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, ScriptedLLM([LLMError("no model", retryable=False)]))
    sid_u = make_source()
    run_detect(sid_u)
    run = stage_run(client, str(sid_u))
    assert run["status"] == "failed" and run["attempts"] == 1


def test_fr_hlt_empty_transcript_finishes_with_no_candidates(
    client: TestClient, highlight_fakes: EmptyLLM
) -> None:
    sid_u = make_source(with_transcript=False)
    run_detect(sid_u)
    run = stage_run(client, str(sid_u))
    assert run["status"] == "done" and run["output_ref"]["windows"] == 0
    assert candidates(client, str(sid_u), all_=True) == []
    assert highlight_fakes.prompts == []


def test_fr_hlt_missing_signals_score_neutral(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, ScriptedLLM(window_replies()))
    sid_u = make_source(loudness=None)
    run_detect(sid_u)
    kept = candidates(client, str(sid_u))
    assert kept and all(c["loudness_score"] == 0.5 for c in kept)


# ---- list endpoint ----------------------------------------------------------------------------


def test_fr_hlt_06_list_is_ranked_and_all_shows_reasons(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, ScriptedLLM(window_replies()))
    sid_u = make_source(loudness=LOUDNESS)
    sid = str(sid_u)
    run_detect(sid_u)
    kept = candidates(client, sid)
    assert [c["rank"] for c in kept] == [1, 2, 3, 4]
    assert [c["score"] for c in kept] == sorted((c["score"] for c in kept), reverse=True)
    assert all(c["kept"] and c["dropped_reason"] is None for c in kept)
    for c in kept:  # FR-HLT-02/03: snapped and within the range
        assert 20.0 <= c["end_s"] - c["start_s"] <= 60.0
    everything = candidates(client, sid, all_=True)
    assert len(everything) == 7
    dropped = [c for c in everything if not c["kept"]]
    assert len(dropped) == 3 and all(c["dropped_reason"] for c in dropped)
    assert [c["kept"] for c in everything] == [True] * 4 + [False] * 3  # kept first
    assert (
        client.get("/api/sources/00000000-0000-0000-0000-000000000000/candidates").status_code
        == 404
    )


def test_fr_hlt_06_top_n_is_configurable(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLIPFORGE_HIGHLIGHT_TOP_N", "2")
    from tests.conftest import clear_caches

    clear_caches()
    use_llm(monkeypatch, ScriptedLLM(window_replies()))
    sid_u = make_source(loudness=LOUDNESS)
    run_detect(sid_u)
    assert len(candidates(make_client(), str(sid_u))) == 2
    reasons = [c["dropped_reason"] for c in candidates(make_client(), str(sid_u), True)]
    assert any(r and "top 2" in r for r in reasons)


# ---- Ask Claude -------------------------------------------------------------------------------


def _proposal(start: int, end: int, title: str, rating: int = 9) -> dict[str, Any]:
    return {
        "start_word": start,
        "end_word": end,
        "title": title,
        "hook": f"hook {title}",
        "reason": f"reason {title}",
        "hook_strength": rating,
        "self_contained": rating,
        "payoff": rating,
        "surprise": rating,
    }


def test_fr_hlt_10_bundle_download(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_llm(monkeypatch, ScriptedLLM(window_replies()))
    sid_u = make_source(loudness=LOUDNESS)
    sid = str(sid_u)
    run_detect(sid_u)
    res = client.get(f"/api/sources/{sid}/claude-bundle")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/markdown")
    assert f"clipforge-claude-bundle-{sid[:8]}.md" in res.headers["content-disposition"]
    assert res.headers["content-disposition"].startswith("attachment")
    text = res.text
    assert "claude-bundle-v1" in text and "talk.mp4" in text
    assert "[0-5] 00:00 w0 w1 w2 w3 w4 w5" in text and "[210-215] 05:50" in text  # full transcript
    assert "best 15 passages" in text and "ONLY a JSON document" in text
    assert '"hook_strength"' in text  # the exact schema
    assert "words 6-35 (00:10-00:58)" in text and "A | hook: hook A" in text  # Gemma's picks
    assert "(none yet)" not in text


def test_fr_hlt_10_bundle_without_picks_and_errors(client: TestClient) -> None:
    sid = str(make_source())
    assert "(none yet)" in client.get(f"/api/sources/{sid}/claude-bundle").text
    empty = str(make_source(with_transcript=False))
    assert client.get(f"/api/sources/{empty}/claude-bundle").status_code == 409
    assert (
        client.get("/api/sources/00000000-0000-0000-0000-000000000000/claude-bundle").status_code
        == 404
    )


def test_fr_hlt_11_import_valid_merges_with_gemma_and_agrees(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use_llm(monkeypatch, ScriptedLLM(window_replies()))
    sid_u = make_source(loudness=LOUDNESS)
    sid = str(sid_u)
    run_detect(sid_u)
    before = {c["title"]: c for c in candidates(client, sid)}
    doc = {"candidates": [_proposal(8, 33, "Claude on A", 6), _proposal(60, 77, "Claude new", 10)]}
    res = client.post(f"/api/sources/{sid}/candidates/import", json={"content": json.dumps(doc)})
    assert res.status_code == 200, res.text
    merged = res.json()
    by_title = {c["title"]: c for c in merged}
    assert [c["rank"] for c in merged] == list(range(1, len(merged) + 1))
    # same passage as Gemma's A: Gemma's lower-rated copy... the higher base score wins, once
    assert ("A" in by_title) != ("Claude on A" in by_title)
    winner = by_title.get("A") or by_title["Claude on A"]
    assert winner["agreement_bonus"] == 10.0
    if "A" in by_title:
        assert winner["score"] == pytest.approx(before["A"]["score"] + 10)
    new = by_title["Claude new"]
    assert new["origin"] == "claude_import" and new["model"] == "claude (manual import)"
    assert new["prompt_version"] == "claude-bundle-v1"
    assert 20.0 <= new["end_s"] - new["start_s"] <= 60.0
    # the dropped duplicate is explained in the full list
    everything = {c["title"]: c for c in candidates(client, sid, all_=True)}
    loser = everything["Claude on A" if "A" in by_title else "A"]
    assert not loser["kept"] and "overlaps a higher-scored" in loser["dropped_reason"]


def test_fr_hlt_11_import_accepts_a_fenced_reply(client: TestClient) -> None:
    sid = str(make_source())
    text = "```json\n" + json.dumps({"candidates": [_proposal(6, 35, "Fenced")]}) + "\n```"
    res = client.post(f"/api/sources/{sid}/candidates/import", json={"content": text})
    assert res.status_code == 200 and [c["title"] for c in res.json()] == ["Fenced"]


def test_fr_hlt_08_import_invalid_is_rejected_with_readable_errors(client: TestClient) -> None:
    sid = str(make_source())
    bad = {"candidates": [_proposal(6, 35, "ok"), {**_proposal(1, 2, "bad"), "payoff": 99}]}
    res = client.post(f"/api/sources/{sid}/candidates/import", json={"content": json.dumps(bad)})
    assert res.status_code == 422
    body = res.json()
    assert "not a valid candidates document" in body["detail"]
    assert any("candidates[1].payoff" in e for e in body["errors"]), body
    not_json = client.post(f"/api/sources/{sid}/candidates/import", json={"content": "oops"})
    assert not_json.status_code == 422 and "Not valid JSON" in not_json.json()["errors"][0]
    assert count_rows() == 0  # nothing stored on failure


def test_fr_hlt_11_import_replaces_previous_import(client: TestClient) -> None:
    sid = str(make_source())
    one = {"candidates": [_proposal(6, 35, "First")]}
    two = {"candidates": [_proposal(100, 130, "Second")]}
    client.post(f"/api/sources/{sid}/candidates/import", json={"content": json.dumps(one)})
    res = client.post(f"/api/sources/{sid}/candidates/import", json={"content": json.dumps(two)})
    assert [c["title"] for c in res.json()] == ["Second"]
    assert [c["title"] for c in candidates(client, sid, all_=True)] == ["Second"]


def test_fr_hlt_02_import_out_of_range_is_stored_as_dropped(client: TestClient) -> None:
    sid = str(make_source())
    doc = {"candidates": [_proposal(5000, 6000, "Nowhere"), _proposal(6, 35, "Fine")]}
    res = client.post(f"/api/sources/{sid}/candidates/import", json={"content": json.dumps(doc)})
    assert [c["title"] for c in res.json()] == ["Fine"]
    dropped = [c for c in candidates(client, sid, all_=True) if c["title"] == "Nowhere"][0]
    assert not dropped["kept"] and "outside the transcript" in dropped["dropped_reason"]


def test_fr_hlt_11_import_needs_a_transcript_and_a_source(client: TestClient) -> None:
    empty = str(make_source(with_transcript=False))
    content = json.dumps({"candidates": []})
    assert (
        client.post(
            f"/api/sources/{empty}/candidates/import", json={"content": content}
        ).status_code
        == 409
    )
    missing = "00000000-0000-0000-0000-000000000000"
    assert (
        client.post(
            f"/api/sources/{missing}/candidates/import", json={"content": content}
        ).status_code
        == 404
    )


def test_candidates_are_deleted_with_their_source(client: TestClient) -> None:
    sid = str(make_source())
    client.post(
        f"/api/sources/{sid}/candidates/import",
        json={"content": json.dumps({"candidates": [_proposal(6, 35, "x")]})},
    )
    assert count_rows() == 1
    assert client.delete(f"/api/sources/{sid}").status_code in (200, 204)
    assert count_rows() == 0
