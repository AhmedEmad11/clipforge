"""Campaign rules in highlight detection (FR-CMP-08): prompts v3, campaign length limits and the
sentence overrun never passing the campaign maximum. The LLM is a fake."""

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.integration.helpers import make_client
from tests.integration.hl_helpers import hl_env
from tests.integration.test_campaign_checks import RAW, link, make_campaign

pytestmark = pytest.mark.integration
_ = hl_env


@pytest.fixture
def client(hl_env: Path) -> TestClient:
    return make_client()


def detect_campaign(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, campaign: dict[str, Any] | None
) -> tuple[str, Any]:
    from tests.integration.hl_helpers import ScriptedLLM, make_source, run_detect, window_replies
    from tests.integration.test_clips import LOUDNESS, prepare_media

    llm = ScriptedLLM(window_replies())
    monkeypatch.setattr("app.pipeline.stages.detect_highlights.create_provider", lambda s: llm)
    source_id = make_source(loudness=LOUDNESS)
    prepare_media(source_id)
    if campaign is not None:
        link(client, str(source_id), campaign["id"])
    run_detect(source_id)
    return str(source_id), llm


def test_fr_cmp_08_detection_uses_campaign_rules_limits_and_never_overruns_the_maximum(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    camp = make_campaign(
        client, {"min_s": 8, "max_s": 25}, rules_text="Never mention the secret sauce."
    )
    client.post(
        f"/api/campaigns/{camp['id']}/files",
        params={"filename": "more.md"},
        content=b"Keep it upbeat.",
        headers=RAW,
    )
    sid, llm = detect_campaign(client, monkeypatch, camp)
    assert llm.prompts and all(
        "secret sauce" in p and "Keep it upbeat." in p and "runs 8 to 25 seconds" in p
        for p in llm.prompts
    )
    cands = client.get(f"/api/sources/{sid}/candidates", params={"all": True}).json()
    assert cands and {c["prompt_version"] for c in cands} == {"highlights-v3"}
    eligible = [c for c in cands if c["dropped_reason"] is None]
    assert eligible and all(c["end_s"] - c["start_s"] <= 25.0 + 1e-6 for c in eligible)
    # the Claude bundle carries the same rules and limits, and its import is snapped to them
    bundle = client.get(f"/api/sources/{sid}/claude-bundle")
    assert bundle.status_code == 200
    assert "secret sauce" in bundle.text and "claude-bundle-v3" in bundle.text
    assert "runs 8 to 25 seconds" in bundle.text


def test_fr_cmp_08_other_videos_keep_the_default_prompt(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid, llm = detect_campaign(client, monkeypatch, None)
    assert llm.prompts and all("campaign" not in p.lower() for p in llm.prompts)
    cands = client.get(f"/api/sources/{sid}/candidates", params={"all": True}).json()
    assert {c["prompt_version"] for c in cands} == {"highlights-v2"}
    assert max(c["end_s"] - c["start_s"] for c in cands if c["dropped_reason"] is None) > 25.0
