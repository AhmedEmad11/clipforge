"""Phase 5 integration: review queue, keep/reject, output folder, trimming context, hook
alternatives, manual clips, downloads, post links and the Log (FR-REV-01..09, FR-LOG-01..05,
NFR-P3, NFR-U2) against real Postgres and Redis. Renderer and LLM are fakes."""

import io
import json
import time
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.adapters.llm.base import LLMError
from app.db import get_engine
from app.models.candidate import Candidate
from app.models.clip import Clip, ClipVersion
from app.models.source import Source
from tests.conftest import clear_caches
from tests.integration.helpers import make_client, run_worker
from tests.integration.hl_helpers import ScriptedLLM, hl_env
from tests.integration.test_clips import (  # noqa: F401 - fixtures used by name
    FakeRenderer,
    clips,
    detect,
    renderer,
    run_render_worker,
)

pytestmark = pytest.mark.integration
_ = (hl_env, renderer)


@pytest.fixture
def out_dir(hl_env: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = hl_env.parent / "output"
    path.mkdir()
    monkeypatch.setenv("CLIPFORGE_OUTPUT_DIR", str(path))
    clear_caches()
    return path


@pytest.fixture
def client(out_dir: Path) -> TestClient:
    return make_client()


def files(out_dir: Path) -> list[str]:
    return sorted(p.relative_to(out_dir).as_posix() for p in out_dir.rglob("*") if p.is_file())


def rendered(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> tuple[UUID, str]:
    source_id, sid = detect(monkeypatch)
    run_render_worker()
    return source_id, sid


def patch(client: TestClient, clip_id: str, **body: Any) -> dict[str, Any]:
    res = client.patch(f"/api/clips/{clip_id}", json=body)
    assert res.status_code == 200, res.text
    out: dict[str, Any] = res.json()
    return out


# ---- review queue (FR-REV-01) -----------------------------------------------------------------


def test_fr_rev_01_queue_returns_everything_in_one_call(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = rendered(client, monkeypatch)
    page = client.get("/api/clips").json()
    assert page["total"] == 4 and page["limit"] == 50 and page["offset"] == 0
    items = page["items"]
    scores = [i["score"] for i in items]
    assert scores == sorted(scores, reverse=True)  # best first
    top = items[0]
    assert top["source_name"] == "talk" and top["source_id"] == sid
    assert top["title"] and top["hook"] and top["reason"] and top["rank"] is not None
    assert top["status"] == "to_review" and top["notes"] is None and top["post_link_count"] == 0
    v = top["current_version"]
    assert v["render_status"] == "done" and v["video_url"] and v["thumbnail_url"]
    assert v["duration_s"] == pytest.approx(v["end_s"] - v["start_s"])
    assert top["version_count"] == 1 and top["output_state"] == "none"


def test_fr_rev_01_filters_sort_and_pagination(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = rendered(client, monkeypatch)
    ids = [i["id"] for i in client.get("/api/clips").json()["items"]]
    patch(client, ids[0], status="kept")
    patch(client, ids[1], status="rejected", reject_reason="boring")

    def listed(query: str) -> list[str]:
        res = client.get(f"/api/clips?{query}")
        assert res.status_code == 200, res.text
        return [i["id"] for i in res.json()["items"]]

    assert listed("status=kept") == [ids[0]]
    assert set(listed("status=kept&status=rejected")) == {ids[0], ids[1]}
    assert listed(f"source_id={sid}&status=to_review") == ids[2:]
    assert listed(f"source_id={uuid4()}") == []
    assert listed("render_state=done") == ids
    assert listed("render_state=failed") == []
    assert listed("sort=newest") == listed("sort=oldest")[::-1]
    page = client.get("/api/clips?limit=2&offset=1").json()
    assert [i["id"] for i in page["items"]] == ids[1:3] and page["total"] == 4
    assert client.get("/api/clips?status=bogus").status_code == 422


def test_fr_rev_01_queue_shows_unrendered_and_failed_state(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    items = client.get("/api/clips").json()["items"]
    assert {i["current_version"]["render_status"] for i in items} == {"queued"}
    assert all(i["current_version"]["video_url"] is None for i in items)
    assert len(client.get("/api/clips?render_state=queued").json()["items"]) == 4


# ---- keep / reject / notes and the output folder (FR-REV-02, FR-REV-09, FR-LOG-02) ------------


def test_fr_rev_09_keep_copies_the_mp4_to_a_stable_named_file(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, out_dir: Path
) -> None:
    _, sid = rendered(client, monkeypatch)
    items = client.get("/api/clips").json()["items"]
    first, second = items[0], items[1]
    kept = patch(client, first["id"], status="kept")
    assert kept["status"] == "kept" and kept["output_state"] == "copied"
    assert kept["output_error"] is None
    rel = kept["output_path"]
    assert rel.startswith("talk/01-") and rel.endswith(".mp4")
    assert files(out_dir) == [rel]
    assert (out_dir / rel).read_bytes() == b"mp4-bytes-" * 100
    second_rel = patch(client, second["id"], status="kept")["output_path"]
    assert second_rel.startswith("talk/02-")
    # Keeping again changes nothing: the name is stable.
    assert patch(client, first["id"], status="kept")["output_path"] == rel
    assert not [p for p in out_dir.rglob(".*.part")]


def test_fr_rev_09_reject_or_reset_removes_the_file_and_the_empty_folder(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, out_dir: Path
) -> None:
    _, sid = rendered(client, monkeypatch)
    a, b = (i["id"] for i in client.get("/api/clips").json()["items"][:2])
    patch(client, a, status="kept")
    patch(client, b, status="kept")
    assert len(files(out_dir)) == 2
    rejected = patch(client, a, status="rejected", reject_reason="  too slow ")
    assert rejected["reject_reason"] == "too slow" and rejected["output_path"] is None
    assert len(files(out_dir)) == 1
    patch(client, b, status="to_review")
    assert files(out_dir) == [] and not (out_dir / "talk").exists()
    # A rejected clip never lands in the output folder, and the reason is dropped on undo.
    assert patch(client, a, status="to_review")["reject_reason"] is None


def test_fr_rev_09_a_clip_kept_before_its_render_is_copied_when_it_finishes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, out_dir: Path
) -> None:
    detect(monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    kept = patch(client, clip_id, status="kept")
    assert kept["output_state"] == "pending" and files(out_dir) == []
    run_render_worker()
    detail = client.get(f"/api/clips/{clip_id}").json()
    assert detail["output_state"] == "copied"
    assert files(out_dir) == [detail["output_path"]]


def test_fr_rev_09_recut_of_a_kept_clip_replaces_the_file_when_it_finishes(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, out_dir: Path
) -> None:
    rendered(client, monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    rel = patch(client, clip_id, status="kept")["output_path"]
    before = (out_dir / rel).read_bytes()
    renderer_bytes = b"NEW-RENDER"
    original_call = renderer.__call__

    def new_content(job: Any, settings: Any, report: Any) -> Any:
        out = original_call(job, settings, report)
        job.out_video.write_bytes(renderer_bytes)
        return out

    monkeypatch.setattr("app.pipeline.render.render_clip", new_content)
    res = client.post(f"/api/clips/{clip_id}/versions", json={"hook_text": "new hook"})
    assert res.status_code == 201
    assert (out_dir / rel).read_bytes() == before  # still the old render while v2 renders
    run_render_worker()
    assert files(out_dir) == [rel]  # same name
    assert (out_dir / rel).read_bytes() == renderer_bytes


def test_fr_rev_09_posted_clips_keep_their_file_and_rejected_ones_do_not_get_one(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, out_dir: Path
) -> None:
    rendered(client, monkeypatch)
    a, b = (i["id"] for i in client.get("/api/clips").json()["items"][:2])
    patch(client, a, status="kept")
    assert patch(client, a, status="posted")["output_state"] == "copied"
    assert len(files(out_dir)) == 1
    patch(client, b, status="rejected")
    assert len(files(out_dir)) == 1


def test_fr_rev_09_two_videos_with_the_same_name_get_separate_folders(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, out_dir: Path
) -> None:
    rendered(client, monkeypatch)
    first_id = client.get("/api/clips").json()["items"][0]["id"]
    rendered(client, monkeypatch)
    other = next(
        i for i in client.get("/api/clips").json()["items"] if i["id"] != first_id
        and i["source_id"] != client.get(f"/api/clips/{first_id}").json()["source_id"]
    )  # fmt: skip
    a = patch(client, first_id, status="kept")["output_path"]
    b = patch(client, other["id"], status="kept")["output_path"]
    assert a.split("/")[0] == "talk" and b.split("/")[0].startswith("talk-")
    assert len(files(out_dir)) == 2


def test_nfr_u2_a_failed_copy_says_what_to_do_and_keeps_the_status(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, out_dir: Path
) -> None:
    rendered(client, monkeypatch)
    out_dir.rmdir()
    out_dir.write_text("a file, not a folder")
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    res = patch(client, clip_id, status="kept")
    assert res["status"] == "kept" and res["output_path"] is None
    assert "output folder" in res["output_error"] and "free space" in res["output_error"]


def test_fr_log_02_notes_and_title_can_be_set_and_cleared(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    rendered(client, monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    out = patch(client, clip_id, notes="  post on Friday ", title="My title")
    assert out["notes"] == "post on Friday" and out["title"] == "My title"
    assert out["status"] == "to_review"  # untouched
    out = patch(client, clip_id, notes=None, title=None)
    assert out["notes"] is None and out["title"] != "My title"
    assert client.patch(f"/api/clips/{clip_id}", json={"status": "nope"}).status_code == 422
    assert client.patch(f"/api/clips/{uuid4()}", json={"notes": "x"}).status_code == 404


# ---- trimming (FR-REV-03/04) ------------------------------------------------------------------


def test_fr_rev_03_context_lists_words_around_the_clip(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    clip = client.get("/api/clips").json()["items"][0]
    ctx = client.get(f"/api/clips/{clip['id']}/context?margin_s=5").json()
    v = clip["current_version"]
    assert ctx["version_id"] == v["id"] and ctx["start_s"] == v["start_s"]
    words = ctx["words"]
    assert [w["idx"] for w in words] == sorted(w["idx"] for w in words)
    inside = [w for w in words if w["in_clip"]]
    outside = [w for w in words if not w["in_clip"]]
    assert inside and outside
    assert all(w["end_s"] > v["start_s"] and w["start_s"] < v["end_s"] for w in inside)
    assert min(w["start_s"] for w in words) >= v["start_s"] - 5 - 3  # margin plus one word
    assert client.get(f"/api/clips/{uuid4()}/context").status_code == 404


def test_fr_rev_03_recut_rounds_times_and_rejects_tiny_clips(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    clip = client.get("/api/clips").json()["items"][0]
    v = clip["current_version"]
    res = client.post(
        f"/api/clips/{clip['id']}/versions", json={"start_s": v["start_s"] + 0.123456}
    )
    assert res.status_code == 201
    assert res.json()["start_s"] == round(v["start_s"] + 0.123456, 3)
    tiny = client.post(
        f"/api/clips/{clip['id']}/versions",
        json={"start_s": v["start_s"], "end_s": v["start_s"] + 0.5},
    )
    assert tiny.status_code == 422 and "at least" in tiny.json()["detail"]


def test_fr_rev_04_recut_covers_hook_caption_layout_and_style(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    clip = client.get("/api/clips").json()["items"][0]
    res = client.post(
        f"/api/clips/{clip['id']}/versions",
        json={
            "hook_text": "",
            "caption_overrides": {"full_text": "all new text"},
            "layout": "split",
            "caption_style": "bold_yellow",
        },
    )
    v = res.json()
    assert (v["hook_text"], v["layout"], v["caption_style"]) == ("", "split", "bold_yellow")
    assert v["caption_overrides"] == {"full_text": "all new text"}
    bad = client.post(f"/api/clips/{clip['id']}/versions", json={"caption_style": "nope"})
    assert bad.status_code == 422 and "Choose one of" in bad.json()["detail"]


# ---- hook alternatives (FR-REV-05) ------------------------------------------------------------


def test_fr_rev_05_hook_alternatives_job_stores_three_hooks(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    assert client.get(f"/api/clips/{clip_id}/hook-alternatives").json()["status"] == "none"
    llm = ScriptedLLM(
        [json.dumps({"hooks": ["Hook one", "Hook two?", "Hook three"]})], model="mock-gemma"
    )
    monkeypatch.setattr("app.pipeline.hooks.create_provider", lambda s: llm)
    res = client.post(f"/api/clips/{clip_id}/hook-alternatives")
    assert res.status_code == 202 and res.json()["status"] == "queued"
    # A second request while one is waiting returns the same request instead of queueing again.
    assert client.post(f"/api/clips/{clip_id}/hook-alternatives").json()["status"] == "queued"
    run_worker()
    out = client.get(f"/api/clips/{clip_id}/hook-alternatives").json()
    assert out["status"] == "done" and out["hooks"] == ["Hook one", "Hook two?", "Hook three"]
    assert out["model"] == "mock-gemma" and out["error"] is None
    assert len(llm.prompts) == 1  # one job only
    assert llm.schemas[0]["properties"]["hooks"]["minItems"] == 3
    assert "hello" in llm.prompts[0].lower() or len(llm.prompts[0]) > 500
    assert llm.unloaded == 1  # the model is unloaded at the end (FR-HLT-13)


def test_fr_rev_05_invalid_output_is_retried_then_succeeds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    llm = ScriptedLLM(["not json", json.dumps({"hooks": ["a", "b", "c"]})])
    monkeypatch.setattr("app.pipeline.hooks.create_provider", lambda s: llm)
    client.post(f"/api/clips/{clip_id}/hook-alternatives")
    run_worker()
    out = client.get(f"/api/clips/{clip_id}/hook-alternatives").json()
    assert out["status"] == "done" and len(llm.prompts) == 2
    assert "rejected" in llm.prompts[1]


def test_fr_rev_05_failures_say_what_to_do(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    llm = ScriptedLLM([LLMError("connection refused")])
    monkeypatch.setattr("app.pipeline.hooks.create_provider", lambda s: llm)
    client.post(f"/api/clips/{clip_id}/hook-alternatives")
    run_worker()
    out = client.get(f"/api/clips/{clip_id}/hook-alternatives").json()
    assert out["status"] == "failed" and out["hooks"] == []
    assert "connection refused" in out["error"] and "Ollama" in out["error"]
    assert llm.unloaded == 1
    # After a failure the owner can ask again.
    llm2 = ScriptedLLM([json.dumps({"hooks": ["x", "y", "z"]})])
    monkeypatch.setattr("app.pipeline.hooks.create_provider", lambda s: llm2)
    assert client.post(f"/api/clips/{clip_id}/hook-alternatives").json()["status"] == "queued"
    run_worker()
    assert client.get(f"/api/clips/{clip_id}/hook-alternatives").json()["status"] == "done"
    assert client.post(f"/api/clips/{uuid4()}/hook-alternatives").status_code == 404


def test_fr_rev_05_invalid_output_after_all_tries_fails_with_advice(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    llm = ScriptedLLM(['{"hooks": ["only one"]}'])
    monkeypatch.setattr("app.pipeline.hooks.create_provider", lambda s: llm)
    client.post(f"/api/clips/{clip_id}/hook-alternatives")
    run_worker()
    out = client.get(f"/api/clips/{clip_id}/hook-alternatives").json()
    assert out["status"] == "failed" and "invalid output" in out["error"]
    assert len(llm.prompts) == 3  # first try plus llm_max_retries


# ---- manual clip (FR-REV-07) ------------------------------------------------------------------


def test_fr_rev_07_manual_clip_from_a_word_range(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    source_id, sid = rendered(client, monkeypatch)
    res = client.post(
        f"/api/sources/{sid}/clips", json={"start_word": 30, "end_word": 40, "title": "Mine"}
    )
    assert res.status_code == 201, res.text
    clip = res.json()
    assert clip["origin"] == "manual" and clip["candidate_id"] is None and clip["title"] == "Mine"
    assert clip["score"] is None and clip["status"] == "to_review"
    v = clip["current_version"]
    assert v["version"] == 1 and v["render_status"] == "queued"
    ctx = client.get(f"/api/clips/{clip['id']}/context?margin_s=0").json()
    assert [w["idx"] for w in ctx["words"] if w["in_clip"]] == list(range(30, 41))
    assert any(w["kind"] == "length" for w in v["warnings"])  # far shorter than 20 s: warned
    run_render_worker()
    last = client.get(f"/api/clips/{clip['id']}").json()
    assert last["current_version"]["render_status"] == "done"
    # Manual clips sort after scored ones in the queue.
    items = client.get("/api/clips").json()["items"]
    assert items[-1]["id"] == clip["id"] and items[-1]["origin"] == "manual"


def test_fr_rev_07_manual_clip_from_times_snaps_to_words_and_gets_a_default_title(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = rendered(client, monkeypatch)
    res = client.post(f"/api/sources/{sid}/clips", json={"start_s": 100.3, "end_s": 130.4})
    assert res.status_code == 201, res.text
    clip = res.json()
    v = clip["current_version"]
    words = client.get(f"/api/clips/{clip['id']}/context?margin_s=0").json()["words"]
    assert v["start_s"] == words[0]["start_s"] and v["end_s"] == words[-1]["end_s"]
    assert abs(v["start_s"] - 100.3) < 3 and abs(v["end_s"] - 130.4) < 3
    assert clip["title"]  # first words of the clip


def test_fr_rev_07_manual_clip_validation(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = rendered(client, monkeypatch)
    url = f"/api/sources/{sid}/clips"
    for body in (
        {},
        {"start_word": 1},
        {"start_word": 1, "end_word": 5, "start_s": 1, "end_s": 5},
        {"start_word": 99999, "end_word": 100000},
        {"start_s": 50, "end_s": 40},
        {"start_s": 1000, "end_s": 1100},
    ):
        res = client.post(url, json=body)
        assert res.status_code == 422, (body, res.text)
        assert isinstance(res.json()["detail"], str)
    assert (
        client.post(f"/api/sources/{uuid4()}/clips", json={"start_s": 1, "end_s": 9}).status_code
        == 404
    )


def test_fr_rev_07_source_without_media_gets_a_clear_conflict(
    client: TestClient, hl_env: Path
) -> None:
    from tests.integration.hl_helpers import make_source

    sid = str(make_source())
    res = client.post(f"/api/sources/{sid}/clips", json={"start_word": 1, "end_word": 40})
    assert res.status_code == 409 and "Wait" in res.json()["detail"]


# ---- downloads (FR-REV-08) --------------------------------------------------------------------


def test_fr_rev_08_single_download_has_a_readable_filename(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    rendered(client, monkeypatch)
    clip = client.get("/api/clips").json()["items"][0]
    res = client.get(f"/api/clips/{clip['id']}/download")
    assert res.status_code == 200 and res.headers["content-type"] == "video/mp4"
    disposition = res.headers["content-disposition"]
    assert disposition.startswith("attachment") and "talk" in disposition
    assert ".mp4" in disposition and len(res.content) == 1000
    vid = clip["current_version"]["id"]
    assert client.get(f"/api/clips/{clip['id']}/download?version_id={vid}").status_code == 200
    assert client.get(f"/api/clips/{clip['id']}/download?version_id={uuid4()}").status_code == 404


def test_nfr_u2_download_of_an_unrendered_clip_says_to_wait(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    res = client.get(f"/api/clips/{clip_id}/download")
    assert res.status_code == 409 and "Wait for the render" in res.json()["detail"]


def test_fr_rev_08_zip_of_selected_clips_and_of_all_kept_clips(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = rendered(client, monkeypatch)
    ids = [i["id"] for i in client.get("/api/clips").json()["items"]]
    patch(client, ids[0], status="kept")
    patch(client, ids[2], status="kept")

    res = client.get("/api/clips/download.zip", params=[("clip_id", ids[1]), ("clip_id", ids[3])])
    assert res.status_code == 200 and res.headers["content-type"] == "application/zip"
    assert "attachment" in res.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        assert zf.testzip() is None and len(zf.namelist()) == 2
        assert all(n.endswith(".mp4") and "/" not in n for n in zf.namelist())
        assert all(zf.read(n) == b"mp4-bytes-" * 100 for n in zf.namelist())

    res = client.get(f"/api/clips/download.zip?source_id={sid}")  # kept clips by default
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        names = zf.namelist()
    assert len(names) == 2 and names == sorted(names)
    res = client.get(f"/api/clips/download.zip?source_id={sid}&status=to_review")
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        assert len(zf.namelist()) == 2


def test_fr_rev_08_zip_errors_are_clear(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    _, sid = rendered(client, monkeypatch)
    assert client.get("/api/clips/download.zip").status_code == 422
    res = client.get(f"/api/clips/download.zip?source_id={sid}")  # nothing kept yet
    assert res.status_code == 409 and "nothing to download" in res.json()["detail"]
    assert client.get(f"/api/clips/download.zip?clip_id={uuid4()}").status_code == 404


def test_fr_rev_08_zip_skips_clips_that_are_not_rendered(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    detect(monkeypatch)  # nothing rendered yet
    ids = [i["id"] for i in client.get("/api/clips").json()["items"]]
    res = client.get("/api/clips/download.zip", params=[("clip_id", i) for i in ids])
    assert res.status_code == 409
    run_render_worker()
    with Session(get_engine()) as s:  # make one clip unrendered again
        v = s.query(ClipVersion).filter(ClipVersion.clip_id == UUID(ids[0])).one()
        v.render_status, v.output_path = "failed", None
        s.commit()
    res = client.get("/api/clips/download.zip", params=[("clip_id", i) for i in ids])
    assert res.status_code == 200 and res.headers["x-skipped-clips"] == "1"
    with zipfile.ZipFile(io.BytesIO(res.content)) as zf:
        assert len(zf.namelist()) == 3


# ---- post links and the Log (FR-LOG-01..05) ---------------------------------------------------


def add_link(client: TestClient, clip_id: str, **body: Any) -> Any:
    payload = {"platform": "tiktok", "url": "https://www.tiktok.com/@me/video/1", **body}
    return client.post(f"/api/clips/{clip_id}/post-links", json=payload)


def test_fr_log_05_first_link_marks_posted_and_later_changes_stick(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    rendered(client, monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    res = add_link(client, clip_id, posted_at="2026-11-01")
    assert res.status_code == 201, res.text
    link = res.json()
    assert link["clip_status"] == "posted" and link["platform"] == "tiktok"
    assert link["posted_at"].startswith("2026-11-01T00:00:00")
    patch(client, clip_id, status="kept")  # the owner changes the status afterwards
    second = add_link(client, clip_id, platform="youtube_shorts", url="https://youtu.be/abc")
    assert second.status_code == 201
    assert client.get(f"/api/clips/{clip_id}").json()["status"] == "kept"  # only the FIRST link
    detail = client.get(f"/api/clips/{clip_id}").json()
    assert [p["platform"] for p in detail["post_links"]] == ["tiktok", "youtube_shorts"]
    queue_row = client.get("/api/clips").json()["items"][0]
    assert queue_row["post_link_count"] == 2
    assert [p["platform"] for p in client.get(f"/api/clips/{clip_id}/post-links").json()] == [
        "tiktok",
        "youtube_shorts",
    ]


def test_fr_log_03_links_can_be_edited_and_deleted_without_changing_status(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    rendered(client, monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    link_id = add_link(client, clip_id).json()["id"]
    res = client.patch(
        f"/api/post-links/{link_id}",
        json={
            "platform": "instagram_reels",
            "url": "https://instagram.com/reel/x",
            "posted_at": "2026-11-05T10:30:00+02:00",
        },
    )
    assert res.status_code == 200, res.text
    assert res.json()["platform"] == "instagram_reels"
    assert res.json()["posted_at"].startswith("2026-11-05T08:30:00")  # stored as UTC
    assert client.delete(f"/api/post-links/{link_id}").status_code == 204
    assert client.delete(f"/api/post-links/{link_id}").status_code == 404
    assert client.get(f"/api/clips/{clip_id}").json()["status"] == "posted"  # not reverted
    assert client.get(f"/api/clips/{clip_id}/post-links").json() == []


@pytest.mark.parametrize(
    "url",
    ["javascript:alert(1)", "file:///etc/passwd", "ftp://x.com/a", "https://u:p@x.com/a", "nope"],
)
def test_fr_log_04_only_http_and_https_links_are_accepted(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, url: str
) -> None:
    rendered(client, monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    res = add_link(client, clip_id, url=url)
    assert res.status_code == 422 and "http or https" in res.json()["detail"]
    assert client.get(f"/api/clips/{clip_id}").json()["status"] == "to_review"  # nothing saved
    assert client.get(f"/api/clips/{clip_id}/post-links").json() == []


def test_fr_log_03_platform_must_be_known_and_clip_must_exist(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    rendered(client, monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    assert add_link(client, clip_id, platform="myspace").status_code == 422
    assert add_link(client, str(uuid4())).status_code == 404
    assert (
        client.patch(f"/api/post-links/{uuid4()}", json={"url": "https://a.com"}).status_code == 404
    )


def test_fr_log_05_a_link_on_a_rejected_clip_marks_it_posted_and_copies_the_file(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer, out_dir: Path
) -> None:
    rendered(client, monkeypatch)
    clip_id = client.get("/api/clips").json()["items"][0]["id"]
    patch(client, clip_id, status="rejected", reject_reason="meh")
    assert add_link(client, clip_id).json()["clip_status"] == "posted"
    detail = client.get(f"/api/clips/{clip_id}").json()
    assert detail["reject_reason"] is None and detail["output_state"] == "copied"
    assert len(files(out_dir)) == 1


def test_fr_log_01_log_lists_sources_with_clips_status_notes_and_links(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, renderer: FakeRenderer
) -> None:
    source_id, sid = rendered(client, monkeypatch)
    empty_source = None
    from tests.integration.hl_helpers import make_source

    empty_source = str(make_source(with_transcript=False))
    ids = [i["id"] for i in client.get("/api/clips").json()["items"]]
    patch(client, ids[0], status="kept", notes="great one")
    add_link(client, ids[1])
    patch(client, ids[2], status="rejected", reject_reason="meh")

    log = client.get("/api/log").json()
    assert log["total"] == 2
    by_id = {s["id"]: s for s in log["items"]}
    assert set(by_id) == {sid, empty_source}  # sources without clips are listed too
    assert by_id[empty_source]["clips"] == []
    src = by_id[sid]
    assert src["name"] == "talk" and src["status"] == "ready"
    assert src["status_counts"] == {"to_review": 1, "kept": 1, "rejected": 1, "posted": 1}
    clips_by_id = {c["id"]: c for c in src["clips"]}
    assert clips_by_id[ids[0]]["notes"] == "great one" and clips_by_id[ids[0]]["status"] == "kept"
    assert clips_by_id[ids[0]]["output_state"] == "copied"
    assert clips_by_id[ids[1]]["post_links"][0]["url"] == "https://www.tiktok.com/@me/video/1"
    assert clips_by_id[ids[2]]["reject_reason"] == "meh"
    assert clips_by_id[ids[0]]["thumbnail_url"] and clips_by_id[ids[0]]["duration_s"] > 0

    only_posted = client.get("/api/log?status=posted").json()
    assert only_posted["total"] == 1
    assert [c["id"] for c in only_posted["items"][0]["clips"]] == [ids[1]]
    assert client.get(f"/api/log?source_id={empty_source}").json()["total"] == 1
    assert client.get("/api/log?limit=1&offset=1").json()["total"] == 2


# ---- performance (NFR-P3) ---------------------------------------------------------------------


@pytest.fixture
def thousand_clips(hl_env: Path) -> Iterator[None]:
    with Session(get_engine()) as s:
        sources = []
        for n in range(5):
            src = Source(
                origin="upload", original_filename=f"video {n}.mp4", permission_type="own_content",
                permission_note="x", duration_s=3600.0, status="ready", language="en",
            )  # fmt: skip
            s.add(src)
            sources.append(src)
        s.flush()
        for i in range(1000):
            src = sources[i % 5]
            cand = Candidate(
                source_id=src.id, origin="gemma", model="m", prompt_version="p",
                start_word_idx=i, end_word_idx=i + 5, start_s=float(i), end_s=float(i) + 30,
                title=f"Clip {i}", hook="hook", reason="reason", hook_strength=5,
                self_contained=5, payoff=5, surprise=5, llm_score=0.5, loudness_score=0.5,
                speech_rate_score=0.5, base_score=50.0, score=float(i % 100), kept=True, rank=i,
            )  # fmt: skip
            s.add(cand)
            s.flush()
            clip = Clip(source_id=src.id, candidate_id=cand.id, status=["to_review", "kept"][i % 2])
            s.add(clip)
            s.flush()
            for version in (1, 2):
                s.add(
                    ClipVersion(
                        clip_id=clip.id, version=version, start_s=float(i), end_s=float(i) + 30,
                        layout="auto_crop", caption_style="clean_white", render_status="done",
                        output_path=f"x/{clip.id}/v{version}.mp4", thumbnail_path="x.jpg",
                        duration_s=30.0, warnings=[], progress=1.0,
                    )
                )  # fmt: skip
        s.commit()
    yield


def test_nfr_p3_queue_of_1000_clips_is_fast_and_has_no_n_plus_one(
    client: TestClient, thousand_clips: None
) -> None:
    statements: list[str] = []

    def count(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    engine = get_engine()
    event.listen(engine, "before_cursor_execute", count)
    try:
        for query, expected_total in (
            ("limit=200", 1000),
            ("limit=200&offset=800&sort=newest", 1000),
            ("status=kept&limit=200", 500),
            ("render_state=done&sort=rank&limit=200", 1000),
        ):
            statements.clear()
            started = time.perf_counter()
            res = client.get(f"/api/clips?{query}")
            elapsed = time.perf_counter() - started
            assert res.status_code == 200
            body = res.json()
            assert body["total"] == expected_total and len(body["items"]) == min(
                200, expected_total
            )
            assert len(statements) == 2, statements  # the page and the total, whatever the size
            assert elapsed < 1.0, f"{query} took {elapsed:.2f}s"
            assert all(i["current_version"]["version"] == 2 for i in body["items"])
        body = client.get("/api/clips?limit=200").json()
        scores = [i["score"] for i in body["items"]]
        assert scores == sorted(scores, reverse=True)
        assert body["items"][0]["source_name"].startswith("video ")
    finally:
        event.remove(engine, "before_cursor_execute", count)


def test_nfr_p3_log_of_1000_clips_uses_a_constant_number_of_queries(
    client: TestClient, thousand_clips: None
) -> None:
    statements: list[str] = []
    engine = get_engine()

    def count(conn: Any, cursor: Any, statement: str, *args: Any) -> None:
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", count)
    try:
        started = time.perf_counter()
        res = client.get("/api/log")
        elapsed = time.perf_counter() - started
    finally:
        event.remove(engine, "before_cursor_execute", count)
    assert res.status_code == 200 and sum(len(s["clips"]) for s in res.json()["items"]) == 1000
    assert len(statements) <= 5, statements
    assert elapsed < 1.5
