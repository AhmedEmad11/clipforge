"""Campaign rendering and checks: watermark snapshot, rule results after a render, manual checks,
Keep blocking and override, re-cut (FR-CMP-06, 07, 09, 10, 11). Renderer and LLM are fakes."""

import re
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.integration.helpers import make_client
from tests.integration.hl_helpers import hl_env  # noqa: F401
from tests.integration.test_clips import (  # noqa: F401 - fixtures used by name
    FakeRenderer,
    clips,
    detect,
    renderer,
    run_render_worker,
)

pytestmark = [pytest.mark.integration, pytest.mark.usefixtures("renderer")]
_ = (hl_env, renderer)

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
RAW = {"content-type": "application/octet-stream"}


@pytest.fixture
def client(hl_env: Path) -> TestClient:
    return make_client()


def make_campaign(client: TestClient, checklist: dict[str, Any], **kw: Any) -> dict[str, Any]:
    res = client.post("/api/campaigns", json={"name": "Cup", "checklist": checklist, **kw})
    assert res.status_code == 201, res.text
    body: dict[str, Any] = res.json()
    return body


def with_logo(client: TestClient, cid: str) -> None:
    res = client.put(
        f"/api/campaigns/{cid}/watermark",
        params={"filename": "logo.png"},
        content=PNG,
        headers=RAW,
    )
    assert res.status_code == 200, res.text


def link(client: TestClient, sid: str, cid: str | None, **kw: Any) -> None:
    res = client.patch(f"/api/sources/{sid}", json={"campaign_id": cid, **kw})
    assert res.status_code == 200, res.text


def version(client: TestClient, clip: dict[str, Any]) -> dict[str, Any]:
    detail = client.get(f"/api/clips/{clip['id']}").json()
    return dict(detail["versions"][0])


def keep(client: TestClient, clip_id: str, **kw: Any) -> Any:
    return client.patch(f"/api/clips/{clip_id}", json={"status": "kept", **kw})


def test_fr_cmp_07_version_records_the_watermark_it_was_rendered_with(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(client, {})
    with_logo(client, camp["id"])
    client.patch(
        f"/api/campaigns/{camp['id']}/watermark", json={"position": "top_left", "opacity": 0.5}
    )
    link(client, sid, camp["id"])
    run_render_worker()
    job = renderer.jobs[0]
    assert job.watermark is not None and job.watermark.position == "top_left"
    assert job.watermark_path is not None and job.watermark_path.name == "watermark.png"
    first = version(client, clips(client, sid)[0])
    snap = first["watermark"]
    assert snap["origin"] == "campaign" and snap["position"] == "top_left"
    assert snap["opacity"] == 0.5 and snap["path"] == f"campaigns/{camp['id']}/watermark.png"
    # Changing the watermark does not touch the render that exists (FR-CMP-07) ...
    client.patch(f"/api/campaigns/{camp['id']}/watermark", json={"position": "top_right"})
    assert version(client, clips(client, sid)[0])["watermark"]["position"] == "top_left"
    # ... the next re-cut uses the current one.
    clip = clips(client, sid)[0]
    client.post(f"/api/clips/{clip['id']}/versions", json={})
    run_render_worker()
    latest = client.get(f"/api/clips/{clip['id']}").json()["versions"][0]
    assert latest["version"] == 2 and latest["watermark"]["position"] == "top_right"


def test_fr_cmp_06_source_override_none_and_custom(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(client, {})
    with_logo(client, camp["id"])
    link(client, sid, camp["id"], watermark_mode="none")
    run_render_worker()
    assert renderer.jobs[0].watermark_path is None
    assert version(client, clips(client, sid)[0])["watermark"] is None
    # custom with no image: no watermark and a warning that says what to do
    link(client, sid, camp["id"], watermark_mode="custom")
    clip = clips(client, sid)[0]
    client.post(f"/api/clips/{clip['id']}/versions", json={})
    run_render_worker()
    v = client.get(f"/api/clips/{clip['id']}").json()["versions"][0]
    assert v["watermark"] is None
    assert any(w["kind"] == "watermark" and "Upload" in w["message"] for w in v["warnings"])
    # custom with its own image and settings
    res = client.put(
        f"/api/sources/{sid}/watermark", params={"filename": "mine.png"}, content=PNG, headers=RAW
    )
    assert res.status_code == 200
    client.patch(f"/api/sources/{sid}", json={"watermark_settings": {"position": "top_center"}})
    client.post(f"/api/clips/{clip['id']}/versions", json={})
    run_render_worker()
    v = client.get(f"/api/clips/{clip['id']}").json()["versions"][0]
    assert v["watermark"]["origin"] == "source" and v["watermark"]["position"] == "top_center"
    assert v["watermark"]["path"] == f"sources/{sid}/watermark.png"


def test_fr_cmp_07_missing_watermark_file_fails_the_render_with_a_next_step(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, hl_env: Path
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(client, {})
    with_logo(client, camp["id"])
    link(client, sid, camp["id"])
    (hl_env / "campaigns" / camp["id"] / "watermark.png").unlink()
    run_render_worker()
    v = version(client, clips(client, sid)[0])
    assert v["render_status"] == "failed"
    assert "watermark image is missing" in v["error"] and "Upload the watermark again" in v["error"]


def test_fr_cmp_09_checks_run_after_each_render_and_are_shown(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(
        client,
        {
            "min_s": 5,
            "max_s": 10,
            "watermark_required": True,
            "captions_required": True,
            "banned_phrases": [],
            "manual_checks": [{"id": "logo", "label": "No other logos"}],
        },
    )
    link(client, sid, camp["id"])  # no watermark uploaded: that rule fails
    run_render_worker()
    v = version(client, clips(client, sid)[0])
    results = {r["rule"]: r for r in v["rule_results"]["results"]}
    assert v["rule_results"]["passed"] is False
    assert (
        not results["length"]["ok"]
        and "longer than the maximum of 10s" in results["length"]["reason"]
    )
    assert not results["watermark"]["ok"]
    assert results["captions"]["ok"]
    assert not results["manual:logo"]["ok"]
    # no campaign: nothing is checked
    link(client, sid, None)
    clip = clips(client, sid)[0]
    client.post(f"/api/clips/{clip['id']}/versions", json={})
    run_render_worker()
    assert client.get(f"/api/clips/{clip['id']}").json()["versions"][0]["rule_results"] is None


def test_fr_cmp_09_banned_phrase_in_spoken_words_headline_and_caption_edits(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    clip = clips(client, sid)[0]
    ctx = client.get(f"/api/clips/{clip['id']}/context").json()
    spoken = [w["text"] for w in ctx["words"] if w["in_clip"]]
    banned = re.sub(r"\W", "", spoken[5]).upper()  # case must not matter
    camp = make_campaign(client, {"banned_phrases": [banned, "zebra crossing"]})
    link(client, sid, camp["id"])
    run_render_worker()
    v = version(client, clip)
    rule = v["rule_results"]["results"][0]
    assert rule["rule"] == "banned_phrases" and not rule["ok"]
    assert f'"{banned}" in the spoken words' in rule["reason"]
    # An edited caption and a headline are checked too.
    client.post(
        f"/api/clips/{clip['id']}/versions",
        json={
            "hook_text": "Zebra   Crossing safety",
            "caption_overrides": {"full_text": " ".join(["fine"] * len(spoken))},
        },
    )
    run_render_worker()
    latest = client.get(f"/api/clips/{clip['id']}").json()["versions"][0]
    reason = latest["rule_results"]["results"][0]["reason"]
    assert '"zebra crossing" in the headline' in reason
    assert "in the captions" not in reason


def test_fr_cmp_10_keep_is_blocked_until_overridden_with_a_reason(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(
        client,
        {"manual_checks": [{"id": "logo", "label": "No other logos"}], "max_s": 1000},
    )
    link(client, sid, camp["id"])
    run_render_worker()
    clip = clips(client, sid)[0]
    blocked = keep(client, clip["id"])
    assert blocked.status_code == 409
    body = blocked.json()
    assert body["code"] == "campaign_rules_failed" and body["can_override"] is True
    assert body["failed_rules"][0]["rule"] == "manual:logo"
    assert "Keep is blocked" in body["detail"] and "reason" in body["detail"]
    assert client.get(f"/api/clips/{clip['id']}").json()["status"] == "to_review"
    # a blank reason does not count
    assert keep(client, clip["id"], override_reason="   ").status_code == 409
    ok = keep(client, clip["id"], override_reason="Client approved the logo verbally")
    assert ok.status_code == 200, ok.text
    detail = ok.json()
    assert detail["status"] == "kept"
    assert detail["versions"][0]["rules_override_reason"] == "Client approved the logo verbally"
    log = client.get("/api/log").json()["items"][0]
    assert log["campaign_name"] == "Cup"
    assert log["clips"][0]["rules_override_reason"] == "Client approved the logo verbally"
    assert log["clips"][0]["rules_passed"] is False


def test_fr_cmp_10_ticking_manual_checks_unblocks_keep_and_untick_blocks_again(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(client, {"manual_checks": [{"id": "logo", "label": "No other logos"}]})
    link(client, sid, camp["id"])
    run_render_worker()
    clip = clips(client, sid)[0]
    vid = version(client, clip)["id"]
    unknown = client.put(f"/api/clip-versions/{vid}/manual-checks", json={"checks": {"nope": True}})
    assert unknown.status_code == 422
    ticked = client.put(f"/api/clip-versions/{vid}/manual-checks", json={"checks": {"logo": True}})
    assert ticked.status_code == 200
    assert ticked.json()["manual_checks"] == {"logo": True}
    assert ticked.json()["rule_results"]["passed"] is True
    done = keep(client, clip["id"])
    assert done.status_code == 200 and done.json()["versions"][0]["rules_override_reason"] is None
    client.patch(f"/api/clips/{clip['id']}", json={"status": "to_review"})
    client.put(f"/api/clip-versions/{vid}/manual-checks", json={"checks": {"logo": False}})
    assert keep(client, clip["id"]).status_code == 409
    # the checklist changed: a re-check applies the new rules to the same render
    client.patch(f"/api/campaigns/{camp['id']}", json={"checklist": {}})
    again = client.post(f"/api/clip-versions/{vid}/rule-checks")
    assert again.status_code == 200 and again.json()["rule_results"]["results"] == []
    assert keep(client, clip["id"]).status_code == 200


def test_fr_cmp_10_recut_checks_again_and_the_override_does_not_carry_over(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(client, {"manual_checks": [{"id": "logo", "label": "No other logos"}]})
    link(client, sid, camp["id"])
    run_render_worker()
    clip = clips(client, sid)[0]
    assert keep(client, clip["id"], override_reason="ok for now").status_code == 200
    client.patch(f"/api/clips/{clip['id']}", json={"status": "to_review"})
    client.post(f"/api/clips/{clip['id']}/versions", json={})
    run_render_worker()
    versions = client.get(f"/api/clips/{clip['id']}").json()["versions"]
    assert versions[0]["version"] == 2
    assert versions[0]["rules_override_reason"] is None and versions[0]["manual_checks"] == {}
    assert versions[0]["rule_results"]["passed"] is False
    assert keep(client, clip["id"]).status_code == 409


def test_fr_cmp_10_keep_waits_for_the_render_when_checks_exist(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(client, {"captions_required": True})
    link(client, sid, camp["id"])
    clip = clips(client, sid)[0]  # still queued
    blocked = keep(client, clip["id"])
    assert blocked.status_code == 409 and "not finished rendering" in str(blocked.json())
    assert keep(client, clip["id"], override_reason="Will check later").status_code == 200


def test_fr_cmp_10_videos_without_a_campaign_or_checklist_keep_as_before(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    plain = clips(client, sid)[0]
    assert keep(client, plain["id"]).status_code == 200  # no campaign, not even rendered
    camp = make_campaign(client, {})  # a campaign without rules
    link(client, sid, camp["id"])
    other = clips(client, sid)[1]
    assert keep(client, other["id"]).status_code == 200


def test_fr_cmp_11_review_and_log_filter_by_campaign(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    camp = make_campaign(client, {})
    other = client.post("/api/campaigns", json={"name": "Other"}).json()
    link(client, sid, camp["id"])
    page = client.get("/api/clips", params={"campaign_id": camp["id"]}).json()
    assert page["total"] == 4 and page["items"][0]["campaign_name"] == "Cup"
    assert page["items"][0]["campaign_id"] == camp["id"]
    empty = client.get("/api/clips", params={"campaign_id": other["id"]}).json()
    assert empty["total"] == 0 and empty["items"] == []
    log = client.get("/api/log", params={"campaign_id": camp["id"]}).json()
    assert log["total"] == 1 and log["items"][0]["campaign_id"] == camp["id"]
    assert client.get("/api/log", params={"campaign_id": other["id"]}).json()["total"] == 0
    detail = client.get(f"/api/clips/{page['items'][0]['id']}").json()
    assert detail["campaign_name"] == "Cup"
