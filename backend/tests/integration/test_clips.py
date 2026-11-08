"""Phase 4 integration: auto-render, versions, re-cut, retry, delete (FR-RND-01/09/10, NFR-R1/R2)
against real Postgres and Redis. The renderer (ffmpeg, face detection) is a fake."""

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue, SimpleWorker
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.config import get_settings
from app.core.render_plan import PLATFORM_LABELS
from app.db import get_engine
from app.models.clip import Clip, ClipVersion
from app.models.source import Source
from app.pipeline.errors import StageError
from app.pipeline.render_clip import RenderJob, RenderOutput
from app.queue import get_redis
from tests.integration.helpers import make_client
from tests.integration.hl_helpers import (
    ScriptedLLM,
    hl_env,
    make_source,
    run_detect,
    window_replies,
)

pytestmark = pytest.mark.integration
_ = hl_env

LOUDNESS = [-50.0 + (i % 40) for i in range(360)]


class FakeRenderer:
    """Stands in for render_clip: writes small files, records jobs, can be told to fail."""

    def __init__(self) -> None:
        self.jobs: list[RenderJob] = []
        self.failures: list[Exception] = []  # popped one per call before succeeding
        self.crash_after_writing = False

    def __call__(self, job: RenderJob, settings: Any, report: Any) -> RenderOutput:
        self.jobs.append(job)
        report(0.5)
        job.out_video.parent.mkdir(parents=True, exist_ok=True)
        job.out_video.write_bytes(b"mp4-bytes-" * 100)
        if self.crash_after_writing:
            raise RuntimeError("ffmpeg died")
        if self.failures:
            raise self.failures.pop(0)
        job.out_thumbnail.write_bytes(b"\xff\xd8jpeg")
        return RenderOutput(
            1080,
            1920,
            30.0,
            job.end_s - job.start_s,
            job.layout,
            [{"kind": "reframe", "message": "x"}],
        )


@pytest.fixture
def renderer(monkeypatch: pytest.MonkeyPatch) -> FakeRenderer:
    fake = FakeRenderer()
    monkeypatch.setattr("app.pipeline.render.render_clip", fake)
    return fake


@pytest.fixture
def client(hl_env: Path) -> TestClient:
    return make_client()


def run_render_worker() -> None:
    conn: Redis = get_redis()
    queue = Queue(get_settings().queue_prefix + "render", connection=conn)
    SimpleWorker([queue], connection=conn).work(burst=True)


def queued_jobs() -> int:
    return Queue(get_settings().queue_prefix + "render", connection=get_redis()).count


def prepare_media(source_id: UUID) -> None:
    """Give the transcript-only test source a (dummy) video file and geometry."""
    storage = get_storage()
    path = storage.original_path(source_id, ".mp4")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"not a real video")
    with Session(get_engine()) as session:
        src = session.get(Source, source_id)
        assert src is not None
        src.file_path = storage.relative(path)
        src.width, src.height, src.fps, src.audio_codec = 1920, 1080, 30.0, "aac"
        session.commit()


def detect(monkeypatch: pytest.MonkeyPatch) -> tuple[UUID, str]:
    monkeypatch.setattr(
        "app.pipeline.stages.detect_highlights.create_provider",
        lambda s: ScriptedLLM(window_replies()),
    )
    source_id = make_source(loudness=LOUDNESS)
    prepare_media(source_id)
    run_detect(source_id)
    return source_id, str(source_id)


def clips(client: TestClient, sid: str) -> list[dict[str, Any]]:
    res = client.get(f"/api/sources/{sid}/clips")
    assert res.status_code == 200, res.text
    body: list[dict[str, Any]] = res.json()
    return body


def kept(client: TestClient, sid: str) -> list[dict[str, Any]]:
    body: list[dict[str, Any]] = client.get(f"/api/sources/{sid}/candidates").json()
    return body


# ---- auto-render (FR-RND-01) ------------------------------------------------------------------


def test_fr_rnd_01_detection_creates_a_clip_and_a_queued_render_per_kept_candidate(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    cands = kept(client, sid)
    listed = clips(client, sid)
    assert len(cands) == 4 and len(listed) == 4
    assert queued_jobs() == 4
    assert [c["rank"] for c in listed] == [1, 2, 3, 4]  # best candidate first
    for clip, cand in zip(listed, cands, strict=True):
        v = clip["current_version"]
        assert clip["status"] == "to_review" and clip["candidate_id"] == cand["id"]
        assert v["version"] == 1 and v["render_status"] == "queued"
        assert (v["start_s"], v["end_s"]) == (cand["start_s"], cand["end_s"])
        # The on-screen headline is the clip subject (title), not the opening line.
        assert v["hook_text"] == cand["title"] and v["layout"] == "auto_crop"
        assert v["video_url"] is None
    styles = [c["current_version"]["caption_style"] for c in listed]
    assert all(a != b for a, b in zip(styles, styles[1:], strict=False))  # FR-RND-05


def test_fr_rnd_01_auto_render_is_idempotent_across_reruns_and_imports(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    first = {c["id"] for c in clips(client, sid)}
    run_detect(source_id)  # candidates are rebuilt with new ids; clips must not be duplicated
    assert {c["id"] for c in clips(client, sid)} == first
    assert queued_jobs() == 4
    # Existing clips are relinked to the rebuilt candidates, so they keep a title and a score.
    new_ids = {c["id"] for c in kept(client, sid)}
    listed = client.get(f"/api/clips?source_id={sid}").json()["items"]
    assert all(c["candidate_id"] in new_ids for c in listed)
    assert all(c["title"] and c["score"] is not None for c in listed)
    # A re-import re-merges: the unchanged kept list creates nothing new.
    res = client.post(
        f"/api/sources/{sid}/candidates/import", json={"content": '{"candidates": []}'}
    )
    assert res.status_code == 200
    assert {c["id"] for c in clips(client, sid)} == first


def test_fr_rnd_01_import_adding_a_candidate_renders_only_the_new_one(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    before = {c["id"] for c in clips(client, sid)}
    proposal = {
        "start_word": 186, "end_word": 200, "title": "Far away", "hook": "A new one",
        "reason": "r", "hook_strength": 9, "self_contained": 9, "payoff": 9, "surprise": 9,
    }  # fmt: skip
    res = client.post(
        f"/api/sources/{sid}/candidates/import",
        json={"content": json.dumps({"candidates": [proposal]})},
    )
    assert res.status_code == 200, res.text
    after = clips(client, sid)
    assert len(after) == len(before) + 1
    new = next(c for c in after if c["id"] not in before)
    assert new["current_version"]["hook_text"] == "Far away"  # the title is the headline
    assert queued_jobs() == 5


def test_fr_rnd_01_dropped_candidates_keep_their_clips(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    source_id, sid = detect(monkeypatch)
    monkeypatch.setenv("CLIPFORGE_HIGHLIGHT_TOP_N", "1")
    from tests.conftest import clear_caches

    clear_caches()
    monkeypatch.setattr(
        "app.pipeline.stages.detect_highlights.create_provider",
        lambda s: ScriptedLLM(window_replies()),
    )
    run_detect(source_id)
    assert len(kept(client, sid)) == 1
    assert len(clips(client, sid)) == 4  # work the owner may already have reviewed is not deleted


def test_fr_rnd_01_auto_render_can_be_switched_off(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CLIPFORGE_AUTO_RENDER", "false")
    from tests.conftest import clear_caches

    clear_caches()
    _, sid = detect(monkeypatch)
    assert clips(client, sid) == [] and queued_jobs() == 0


# ---- the render worker (NFR-R1, NFR-R2) -------------------------------------------------------


def test_fr_rnd_01_worker_renders_and_marks_done_with_files(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, hl_env: Path
) -> None:
    source_id, sid = detect(monkeypatch)
    run_render_worker()
    listed = clips(client, sid)
    assert len(renderer.jobs) == 4
    for clip in listed:
        v = clip["current_version"]
        assert v["render_status"] == "done" and v["progress"] == 1.0 and v["error"] is None
        assert (v["width"], v["height"], v["fps"]) == (1080, 1920, 30.0)
        assert v["video_url"].endswith("/video") and v["thumbnail_url"].endswith("/thumbnail")
        assert v["render_seconds"] is not None and v["warnings"][0]["kind"] == "reframe"
    clip_dir = hl_env / "sources" / sid / "clips" / listed[0]["id"]
    assert sorted(p.name for p in clip_dir.iterdir()) == [
        "v1.jpg",
        "v1.mp4",
    ]  # no .part, no work dir
    job = renderer.jobs[0]
    assert job.words and job.has_audio and (job.src_w, job.src_h) == (1920, 1080)


def test_fr_rnd_10_video_and_thumbnail_stream_with_range(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = detect(monkeypatch)
    run_render_worker()
    v = clips(client, sid)[0]["current_version"]
    full = client.get(v["video_url"])
    assert full.status_code == 200 and full.headers["content-type"] == "video/mp4"
    assert full.headers["accept-ranges"] == "bytes" and len(full.content) == 1000
    part = client.get(v["video_url"], headers={"Range": "bytes=10-19"})
    assert part.status_code == 206 and part.content == full.content[10:20]
    thumb = client.get(v["thumbnail_url"])
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/jpeg"


def test_fr_rnd_10_media_of_an_unfinished_version_is_404(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    vid = clips(client, sid)[0]["current_version"]["id"]
    assert client.get(f"/api/clip-versions/{vid}/video").status_code == 404
    assert client.get(f"/api/clip-versions/{vid}/thumbnail").status_code == 404
    assert (
        client.get("/api/clip-versions/00000000-0000-0000-0000-000000000000/video").status_code
        == 404
    )


def test_nfr_r1_a_crash_leaves_no_file_marked_done_and_is_retried(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, hl_env: Path
) -> None:
    monkeypatch.setenv("CLIPFORGE_RENDER_MAX_ATTEMPTS", "2")
    from tests.conftest import clear_caches

    clear_caches()
    _, sid = detect(monkeypatch)
    renderer.crash_after_writing = True
    run_render_worker()
    assert len(renderer.jobs) == 8  # every version: first try plus one automatic retry (NFR-R2)
    for clip in clips(client, sid):
        v = clip["current_version"]
        assert v["render_status"] == "failed" and v["attempts"] == 2
        assert v["video_url"] is None
        assert "failed after 2 attempts" in v["error"] and "ffmpeg died" in v["error"]
        assert "Retry" in v["error"]  # says what to do next (NFR-U2)
    with Session(get_engine()) as session:
        rows = session.scalars(select(ClipVersion)).all()
        assert all(r.output_path is None and r.thumbnail_path is None for r in rows)
    leftovers = [p for p in (hl_env / "sources").rglob("*") if p.is_file()]
    assert [
        p.name for p in leftovers if p.name != "original.mp4" and p.name != "signals.json"
    ] == []


def test_nfr_r2_one_failure_is_retried_automatically_then_succeeds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = detect(monkeypatch)
    renderer.failures = [StageError("ffmpeg hiccup", "x", retryable=True)]
    run_render_worker()
    attempts = sorted(c["current_version"]["attempts"] for c in clips(client, sid))
    assert attempts == [1, 1, 1, 2]
    assert all(c["current_version"]["render_status"] == "done" for c in clips(client, sid))


def test_fr_rnd_01_a_non_retryable_failure_fails_at_once_with_the_hint(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = detect(monkeypatch)
    renderer.failures = [StageError("bad caption style", "Pick another style.", retryable=False)]
    run_render_worker()
    failed = [c for c in clips(client, sid) if c["current_version"]["render_status"] == "failed"]
    assert len(failed) == 1
    v = failed[0]["current_version"]
    assert v["attempts"] == 1
    assert v["error"] == "Render failed: bad caption style. Pick another style."


def test_fr_rnd_01_missing_source_file_fails_with_a_clear_message(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    source_id, sid = detect(monkeypatch)
    get_storage().original_path(source_id, ".mp4").unlink()
    run_render_worker()
    v = clips(client, sid)[0]["current_version"]
    assert v["render_status"] == "failed" and "source video file is missing" in v["error"]
    assert renderer.jobs == []


def test_nfr_r1_a_job_for_a_finished_version_does_nothing(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    from app.pipeline.render import execute_render

    _, sid = detect(monkeypatch)
    run_render_worker()
    done = clips(client, sid)[0]["current_version"]
    n = len(renderer.jobs)
    assert execute_render(UUID(done["id"])) == {"skipped": "render is already done"}
    assert len(renderer.jobs) == n


# ---- re-cut (FR-RND-09) -----------------------------------------------------------------------


def first_clip(client: TestClient, sid: str) -> dict[str, Any]:
    return clips(client, sid)[0]


def test_fr_rnd_09_recut_adds_a_version_and_keeps_the_old_one(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, hl_env: Path
) -> None:
    _, sid = detect(monkeypatch)
    run_render_worker()
    clip = first_clip(client, sid)
    v1 = clip["current_version"]
    res = client.post(
        f"/api/clips/{clip['id']}/versions",
        json={
            "start_s": v1["start_s"] + 1.0,
            "layout": "fit_blur",
            "caption_style": "clean_white",
            "hook_text": "A better hook",
            "caption_overrides": {"words": {"3": "fixed"}},
            "thumbnail_time_s": 2.0,
        },
    )
    assert res.status_code == 201, res.text
    v2 = res.json()
    assert v2["version"] == 2 and v2["render_status"] == "queued"
    assert v2["start_s"] == v1["start_s"] + 1.0 and v2["end_s"] == v1["end_s"]  # unchanged copied
    assert (v2["layout"], v2["caption_style"], v2["hook_text"]) == (
        "fit_blur", "clean_white", "A better hook",
    )  # fmt: skip
    assert v2["caption_overrides"] == {"words": {"3": "fixed"}} and v2["thumbnail_time_s"] == 2.0
    detail = client.get(f"/api/clips/{clip['id']}").json()
    assert [v["version"] for v in detail["versions"]] == [2, 1]
    assert detail["current_version"]["version"] == 1  # v2 is not done yet: v1 stays current
    assert detail["version_count"] == 2

    run_render_worker()
    detail = client.get(f"/api/clips/{clip['id']}").json()
    assert (
        detail["current_version"]["version"] == 2
        and detail["current_version"]["render_status"] == "done"
    )
    clip_dir = hl_env / "sources" / sid / "clips" / clip["id"]
    assert sorted(p.name for p in clip_dir.iterdir()) == ["v1.jpg", "v1.mp4", "v2.jpg", "v2.mp4"]
    job = renderer.jobs[-1]
    assert job.layout == "fit_blur" and job.caption_overrides == {"words": {"3": "fixed"}}


def test_fr_rnd_09_recut_without_changes_copies_the_latest_version(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    clip = first_clip(client, sid)
    v1 = clip["current_version"]
    v2 = client.post(f"/api/clips/{clip['id']}/versions", json={}).json()
    for key in ("start_s", "end_s", "layout", "caption_style", "hook_text"):
        assert v2[key] == v1[key]


def test_fr_rnd_09_recut_can_remove_the_hook_and_clear_text_edits(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    clip = first_clip(client, sid)
    url = f"/api/clips/{clip['id']}/versions"
    v2 = client.post(url, json={"caption_overrides": {"full_text": "all new"}}).json()
    assert v2["caption_overrides"] == {"full_text": "all new"}
    v3 = client.post(url, json={"hook_text": "", "caption_overrides": {}}).json()
    assert v3["hook_text"] == "" and v3["caption_overrides"] is None and v3["version"] == 3


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"start_s": 50.0, "end_s": 40.0}, "after the start"),
        ({"end_s": 400.0}, "past the end of the video"),
        ({"caption_style": "nope"}, "Unknown caption style"),
        ({"thumbnail_time_s": 5000.0}, "outside the clip"),
    ],
)
def test_fr_rnd_09_recut_validates(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, body: dict[str, Any], fragment: str
) -> None:
    _, sid = detect(monkeypatch)
    clip = first_clip(client, sid)
    res = client.post(f"/api/clips/{clip['id']}/versions", json=body)
    assert res.status_code == 422, res.text
    assert fragment in res.json()["detail"]
    assert client.get(f"/api/clips/{clip['id']}").json()["version_count"] == 1


def test_fr_rnd_09_recut_rejects_unknown_layouts_and_fields(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    url = f"/api/clips/{first_clip(client, sid)['id']}/versions"
    assert client.post(url, json={"layout": "wide"}).status_code == 422
    assert client.post(url, json={"bogus": 1}).status_code == 422
    assert client.post(url, json={"caption_overrides": {"words": {"x": "y"}}}).status_code == 422
    assert (
        client.post("/api/clips/00000000-0000-0000-0000-000000000000/versions", json={}).status_code
        == 404
    )


def test_fr_rnd_08_length_outside_the_usual_range_is_a_warning_not_an_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    clip = first_clip(client, sid)
    start = clip["current_version"]["start_s"]
    long = client.post(f"/api/clips/{clip['id']}/versions", json={"end_s": start + 200.0})
    assert long.status_code == 201, long.text
    kinds = [(w["kind"], w.get("platform")) for w in long.json()["warnings"]]
    assert ("length", None) in kinds
    assert ("platform", "youtube_shorts") in kinds and ("platform", "instagram_reels") in kinds
    assert ("platform", "tiktok") not in kinds
    assert all(w["message"] for w in long.json()["warnings"])
    shorts = next(w for w in long.json()["warnings"] if w.get("platform") == "youtube_shorts")
    assert PLATFORM_LABELS["youtube_shorts"] in shorts["message"]


def test_fr_rnd_09_two_recuts_get_different_numbers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    clip = first_clip(client, sid)
    nums = [
        client.post(f"/api/clips/{clip['id']}/versions", json={}).json()["version"]
        for _ in range(3)
    ]
    assert nums == [2, 3, 4]


# ---- retry and delete -------------------------------------------------------------------------


def test_fr_rnd_01_retry_requeues_a_failed_render(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = detect(monkeypatch)
    renderer.failures = [StageError("boom", "Try again.", retryable=False)]
    run_render_worker()
    failed = next(
        c["current_version"]
        for c in clips(client, sid)
        if c["current_version"]["render_status"] == "failed"
    )
    res = client.post(f"/api/clip-versions/{failed['id']}/retry")
    assert res.status_code == 200, res.text
    assert res.json()["render_status"] == "queued" and res.json()["error"] is None
    run_render_worker()
    assert all(c["current_version"]["render_status"] == "done" for c in clips(client, sid))


def test_fr_rnd_01_retry_only_applies_to_failed_renders(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, sid = detect(monkeypatch)
    vid = first_clip(client, sid)["current_version"]["id"]
    assert client.post(f"/api/clip-versions/{vid}/retry").status_code == 409
    assert (
        client.post("/api/clip-versions/00000000-0000-0000-0000-000000000000/retry").status_code
        == 404
    )


def test_fr_rnd_09_delete_version_rules(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, hl_env: Path
) -> None:
    _, sid = detect(monkeypatch)
    run_render_worker()
    clip = first_clip(client, sid)
    v1 = clip["current_version"]
    assert client.delete(f"/api/clip-versions/{v1['id']}").status_code == 409  # the only version
    v2 = client.post(f"/api/clips/{clip['id']}/versions", json={}).json()
    assert client.delete(f"/api/clip-versions/{v2['id']}").status_code == 409  # still rendering
    run_render_worker()
    clip_dir = hl_env / "sources" / sid / "clips" / clip["id"]
    res = client.delete(f"/api/clip-versions/{v1['id']}")
    assert res.status_code == 204
    assert sorted(p.name for p in clip_dir.iterdir()) == ["v2.jpg", "v2.mp4"]
    detail = client.get(f"/api/clips/{clip['id']}").json()
    assert [v["version"] for v in detail["versions"]] == [2]
    assert client.delete(f"/api/clip-versions/{v1['id']}").status_code == 404
    v3 = client.post(f"/api/clips/{clip['id']}/versions", json={}).json()
    assert v3["version"] == 3  # numbers keep counting up


# ---- misc -------------------------------------------------------------------------------------


def test_fr_rnd_03_render_options_list_layouts_styles_and_limits(client: TestClient) -> None:
    body = client.get("/api/render/options").json()
    assert [layout["id"] for layout in body["layouts"]] == ["auto_crop", "fit_blur", "split"]
    assert len(body["caption_styles"]) >= 3 and body["default_layout"] == "auto_crop"
    assert body["platform_limits_s"] == {
        "tiktok": 600.0, "youtube_shorts": 180.0, "instagram_reels": 180.0,
    }  # fmt: skip
    assert body["hook_seconds"] == 3.0 and body["clip_max_s"] == 60.0


def test_clips_listing_for_unknown_source_is_404(client: TestClient) -> None:
    assert client.get("/api/sources/00000000-0000-0000-0000-000000000000/clips").status_code == 404
    assert client.get("/api/clips/00000000-0000-0000-0000-000000000000").status_code == 404


def test_deleting_a_source_deletes_its_clips_and_files(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, hl_env: Path
) -> None:
    _, sid = detect(monkeypatch)
    run_render_worker()
    assert client.delete(f"/api/sources/{sid}").status_code in (200, 204)
    with Session(get_engine()) as session:
        assert session.scalar(select(func.count()).select_from(Clip)) == 0
        assert session.scalar(select(func.count()).select_from(ClipVersion)) == 0
    assert not (hl_env / "sources" / sid).exists()
    run_render_worker()  # leftover jobs for deleted rows are harmless
