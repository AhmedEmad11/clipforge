"""Phase 1 integration: FR-SRC-01..06, NFR-R1/R2, NFR-S3 against real Postgres and Redis."""

import json
import shutil
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import get_engine
from app.models.source import Source
from app.models.stage_run import StageRun
from app.pipeline.registry import StageRegistry
from app.pipeline.runner import job_id_for
from app.queue import get_redis
from tests.integration.helpers import (
    PERMISSION,
    make_client,
    run_worker,
    serve_directory,
    stage,
    upload,
)

pytestmark = pytest.mark.integration


@pytest.fixture
def client(app_env: Path) -> TestClient:
    return make_client()


@pytest.fixture(autouse=True)
def probe_is_last_stage(monkeypatch: pytest.MonkeyPatch) -> None:
    """These Phase 1 tests exercise ingest + probe only; the audio/transcribe chain is covered in
    test_transcription.py."""
    from dataclasses import replace

    import app.pipeline.stages as stages

    original = stages.build_registry

    def build(settings: Settings) -> StageRegistry:
        registry = original(settings)
        registry._stages["probe"] = replace(registry.get("probe"), next=())
        return registry

    monkeypatch.setattr(stages, "build_registry", build)


@pytest.fixture
def fake_ffprobe(monkeypatch: pytest.MonkeyPatch, ffprobe_json: str) -> None:
    """Stand-in for ffprobe, which is not installed on the host (the worker image has it)."""
    monkeypatch.setattr(
        "app.pipeline.stages.probe.run_ffprobe", lambda path: json.loads(ffprobe_json)
    )


def _count(model: type[Source] | type[StageRun]) -> int:
    with Session(get_engine()) as session:
        return session.scalar(select(func.count()).select_from(model)) or 0


# ---- FR-SRC-03 -------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "overrides",
    [
        {"permission_note": ""},
        {"permission_note": "    "},
        {"permission_note": "x" * 501},
        {"permission_type": "nonsense"},
        {"permission_type": None},
    ],
)
def test_fr_src_03_permission_required_for_upload(
    client: TestClient, overrides: dict[str, Any]
) -> None:
    body = {"filename": "a.mp4", "size_bytes": 10, **PERMISSION, **overrides}
    assert client.post("/api/sources/uploads", json=body).status_code == 422
    assert _count(Source) == 0


def test_fr_src_03_missing_permission_fields(client: TestClient) -> None:
    assert (
        client.post("/api/sources/uploads", json={"filename": "a.mp4", "size_bytes": 1}).status_code
        == 422
    )
    assert client.post("/api/sources", json={"url": "https://example.com/a.mp4"}).status_code == 422


@pytest.mark.parametrize(
    ("filename", "size"), [("a.exe", 10), ("a.mp4", 0), ("a.mp4", 10**12), ("noext", 5)]
)
def test_fr_src_01_rejects_bad_uploads(client: TestClient, filename: str, size: int) -> None:
    body = {"filename": filename, "size_bytes": size, **PERMISSION}
    res = client.post("/api/sources/uploads", json=body)
    assert res.status_code == 422
    assert "detail" in res.json()


# ---- FR-SRC-01 / FR-SRC-04 ------------------------------------------------------------------
def test_fr_src_01_chunked_upload_resume_and_probe(
    client: TestClient, tiny_mp4: bytes, fake_ffprobe: None, app_env: Path
) -> None:
    total = len(tiny_mp4)
    body = {"filename": "My Clip.MP4", "size_bytes": total, **PERMISSION}
    created = client.post("/api/sources/uploads", json=body).json()
    sid = created["source_id"]
    assert created["received_bytes"] == 0
    assert created["chunk_bytes"] == 8 * 1024**2
    url = f"/api/sources/{sid}/upload"
    octet = {"content-type": "application/octet-stream"}

    first = client.put(url, params={"offset": 0}, content=tiny_mp4[:10000], headers=octet)
    assert first.json()["received_bytes"] == 10000

    # wrong offsets: 409 with the current offset, nothing appended
    for bad in (0, 5000, 20000):
        res = client.put(url, params={"offset": bad}, content=tiny_mp4[:100], headers=octet)
        assert res.status_code == 409
        assert res.json()["received_bytes"] == 10000
    assert client.get(url).json()["received_bytes"] == 10000

    # completing early is a 409 that says where to resume
    early = client.post(f"{url}/complete")
    assert early.status_code == 409
    assert early.json()["received_bytes"] == 10000

    # a chunk that would run past the declared size is rejected and leaves no trace
    too_big = client.put(
        url, params={"offset": 10000}, content=tiny_mp4[10000:] + b"x", headers=octet
    )
    assert too_big.status_code == 413
    assert client.get(url).json()["received_bytes"] == 10000

    # retrying the same chunk after a lost response is a 409 with the correct offset: resume
    resumed = client.put(url, params={"offset": 10000}, content=tiny_mp4[10000:], headers=octet)
    assert resumed.status_code == 200
    assert resumed.json()["received_bytes"] == total

    done = client.post(f"{url}/complete")
    assert done.status_code == 200, done.text
    detail = done.json()
    assert detail["status"] == "processing"
    assert detail["file_path"] == f"sources/{sid}/original.mp4"
    assert stage(detail, "probe")["status"] == "queued"
    media = app_env / detail["file_path"]
    assert media.read_bytes() == tiny_mp4
    assert not (app_env / "sources" / sid / "upload.part").exists()

    run_worker()
    detail = client.get(f"/api/sources/{sid}").json()
    assert detail["status"] == "ready"
    assert stage(detail, "probe")["status"] == "done"
    assert (detail["width"], detail["height"], detail["fps"]) == (320, 240, 25.0)
    assert detail["video_codec"] == "h264"
    assert detail["audio_codec"] == "aac"
    assert detail["duration_s"] == pytest.approx(2.0, abs=0.1)
    assert detail["disk_usage_bytes"] == total
    assert detail["original_filename"] == "My Clip.MP4"

    listing = client.get("/api/sources").json()["items"]
    assert [i["id"] for i in listing] == [sid]
    assert listing[0]["current_stage"] == "probe"
    assert listing[0]["current_stage_status"] == "done"
    assert listing[0]["disk_usage_bytes"] == total
    # a finished upload cannot be appended to
    assert client.put(url, params={"offset": total}, content=b"x", headers=octet).status_code == 409


@pytest.mark.skipif(shutil.which("ffprobe") is None, reason="ffprobe is not installed on this host")
def test_fr_src_04_real_ffprobe(client: TestClient, tiny_mp4: bytes) -> None:
    sid = upload(client, tiny_mp4)
    assert client.post(f"/api/sources/{sid}/upload/complete").status_code == 200
    run_worker()
    detail = client.get(f"/api/sources/{sid}").json()
    assert detail["status"] == "ready"
    assert (detail["width"], detail["height"]) == (320, 240)


def test_fr_src_04_probe_without_video_stream_fails_clearly(
    client: TestClient, tiny_mp4: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.pipeline.stages.probe.run_ffprobe",
        lambda path: {"streams": [{"codec_type": "audio"}], "format": {"duration": "2"}},
    )
    sid = upload(client, tiny_mp4)
    client.post(f"/api/sources/{sid}/upload/complete")
    run_worker()
    detail = client.get(f"/api/sources/{sid}").json()
    probe = stage(detail, "probe")
    assert detail["status"] == "failed"
    assert probe["status"] == "failed"
    assert probe["attempts"] == 1  # non-retryable errors are not retried
    assert probe["error"].startswith("Probe failed: the file has no video stream.")
    assert "retry" in probe["error"]
    assert detail["error"] == probe["error"]


# ---- FR-SRC-05 / NFR-R1 / NFR-R2 -------------------------------------------------------------
def test_nfr_r2_retries_then_fails_then_manual_retry(
    client: TestClient, tiny_mp4: bytes, monkeypatch: pytest.MonkeyPatch, ffprobe_json: str
) -> None:
    calls = {"n": 0}

    def flaky(path: Path) -> dict[str, Any]:
        calls["n"] += 1
        raise RuntimeError("disk exploded\nbadly")

    monkeypatch.setattr("app.pipeline.stages.probe.run_ffprobe", flaky)
    sid = upload(client, tiny_mp4)
    client.post(f"/api/sources/{sid}/upload/complete")
    run_worker()

    detail = client.get(f"/api/sources/{sid}").json()
    probe = stage(detail, "probe")
    assert calls["n"] == 3
    assert (probe["status"], probe["attempts"], probe["max_attempts"]) == ("failed", 3, 3)
    assert probe["error"].startswith("Probe failed after 3 attempts: badly.")
    assert "retry the stage" in probe["error"]
    assert detail["status"] == "failed"

    # fix the cause and retry through the API: 202 and the same StageRun row is reused
    monkeypatch.setattr(
        "app.pipeline.stages.probe.run_ffprobe", lambda path: json.loads(ffprobe_json)
    )
    retry = client.post(f"/api/sources/{sid}/stages/probe/retry")
    assert retry.status_code == 202
    assert stage(retry.json(), "probe")["status"] == "queued"
    assert stage(retry.json(), "probe")["attempts"] == 0
    run_worker()
    detail = client.get(f"/api/sources/{sid}").json()
    assert detail["status"] == "ready"
    assert stage(detail, "probe")["status"] == "done"
    assert stage(detail, "probe")["error"] is None
    assert _count(StageRun) == 1

    # finished stages cannot be retried
    assert client.post(f"/api/sources/{sid}/stages/probe/retry").status_code == 409


def test_transient_failure_recovers_by_itself(
    client: TestClient, tiny_mp4: bytes, monkeypatch: pytest.MonkeyPatch, ffprobe_json: str
) -> None:
    calls = {"n": 0}

    def once(path: Path) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("temporary glitch")
        data: dict[str, Any] = json.loads(ffprobe_json)
        return data

    monkeypatch.setattr("app.pipeline.stages.probe.run_ffprobe", once)
    sid = upload(client, tiny_mp4)
    client.post(f"/api/sources/{sid}/upload/complete")
    run_worker()
    detail = client.get(f"/api/sources/{sid}").json()
    assert detail["status"] == "ready"
    assert stage(detail, "probe")["attempts"] == 2


def test_retry_endpoint_errors(client: TestClient, tiny_mp4: bytes, fake_ffprobe: None) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    assert client.post(f"/api/sources/{missing}/stages/probe/retry").status_code == 404
    sid = upload(client, tiny_mp4)
    # no probe yet (upload not completed)
    assert client.post(f"/api/sources/{sid}/stages/probe/retry").status_code == 409
    # unknown stage / stage that does not apply to uploads
    assert client.post(f"/api/sources/{sid}/stages/bogus/retry").status_code == 422
    assert client.post(f"/api/sources/{sid}/stages/download/retry").status_code == 422
    client.post(f"/api/sources/{sid}/upload/complete")
    # queued with a live RQ job: genuinely in progress
    res = client.post(f"/api/sources/{sid}/stages/probe/retry")
    assert res.status_code == 409
    assert "in progress" in res.json()["detail"]


def test_stale_running_stage_can_be_retried(
    client: TestClient, tiny_mp4: bytes, fake_ffprobe: None
) -> None:
    sid = upload(client, tiny_mp4)
    client.post(f"/api/sources/{sid}/upload/complete")
    # simulate a worker crash: row says running, RQ job vanished
    get_redis().delete(f"rq:job:{job_id_for(UUID(sid), 'probe', 1)}")
    with Session(get_engine()) as session:
        run = session.scalars(select(StageRun)).one()
        run.status = "running"
        session.commit()
    res = client.post(f"/api/sources/{sid}/stages/probe/retry")
    assert res.status_code == 202
    run_worker()
    assert client.get(f"/api/sources/{sid}").json()["status"] == "ready"


# ---- FR-SRC-02 / NFR-S3 ----------------------------------------------------------------------
@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/x.mp4",
        "http://user:pass@example.com/x.mp4",
        "http://127.0.0.1:8000/x.mp4",
        "http://localhost/x.mp4",
        "http://169.254.169.254/latest/meta-data",
        "http://[::1]/x.mp4",
        "http://10.0.0.5/x.mp4",
    ],
)
def test_nfr_s3_rejects_unsafe_urls(client: TestClient, url: str) -> None:
    res = client.post("/api/sources", json={"url": url, **PERMISSION})
    assert res.status_code == 422
    assert res.json()["detail"].startswith("URL rejected")
    assert _count(Source) == 0


def test_fr_src_02_download_from_url(
    client: TestClient,
    fixture_dir: Path,
    tiny_mp4: bytes,
    monkeypatch: pytest.MonkeyPatch,
    fake_ffprobe: None,
    app_env: Path,
) -> None:
    monkeypatch.setenv("CLIPFORGE_ALLOW_PRIVATE_URLS", "true")
    from tests.conftest import clear_caches

    clear_caches()
    client = make_client()
    with serve_directory(fixture_dir) as base:
        res = client.post("/api/sources", json={"url": f"{base}/tiny.mp4", **PERMISSION})
        assert res.status_code == 201, res.text
        sid = res.json()["id"]
        assert res.json()["status"] == "downloading"
        assert stage(res.json(), "download")["status"] == "queued"
        run_worker()

    detail = client.get(f"/api/sources/{sid}").json()
    download = stage(detail, "download")
    assert download["status"] == "done", download
    assert download["progress"] == 1.0
    assert stage(detail, "probe")["status"] == "done"
    assert [s["stage"] for s in detail["stages"]] == ["download", "probe"]
    assert detail["status"] == "ready"
    assert detail["size_bytes"] == len(tiny_mp4)
    assert detail["file_path"].startswith(f"sources/{sid}/original.")
    assert (app_env / detail["file_path"]).read_bytes() == tiny_mp4
    assert detail["original_filename"] == "tiny.mp4"
    assert not (app_env / "sources" / sid / "download.tmp").exists()


def test_download_enforces_max_size(
    client: TestClient, fixture_dir: Path, monkeypatch: pytest.MonkeyPatch, app_env: Path
) -> None:
    monkeypatch.setenv("CLIPFORGE_ALLOW_PRIVATE_URLS", "true")
    monkeypatch.setenv("CLIPFORGE_MAX_SOURCE_BYTES", "1000")
    from tests.conftest import clear_caches

    clear_caches()
    client = make_client()
    with serve_directory(fixture_dir) as base:
        sid = client.post("/api/sources", json={"url": f"{base}/tiny.mp4", **PERMISSION}).json()[
            "id"
        ]
        run_worker()
    detail = client.get(f"/api/sources/{sid}").json()
    download = stage(detail, "download")
    assert download["status"] == "failed"
    assert download["attempts"] == 1
    assert "larger than" in download["error"]
    assert detail["status"] == "failed"
    assert not list((app_env / "sources" / sid).glob("original.*"))


def test_download_failure_message_for_dead_link(
    monkeypatch: pytest.MonkeyPatch, app_env: Path, fixture_dir: Path
) -> None:
    monkeypatch.setenv("CLIPFORGE_ALLOW_PRIVATE_URLS", "true")
    from tests.conftest import clear_caches

    clear_caches()
    client = make_client()
    with serve_directory(fixture_dir) as base:
        sid = client.post("/api/sources", json={"url": f"{base}/nope.mp4", **PERMISSION}).json()[
            "id"
        ]
        run_worker()
    download = stage(client.get(f"/api/sources/{sid}").json(), "download")
    assert download["status"] == "failed"
    assert download["error"].startswith("Download failed")
    assert "Check the link" in download["error"]


# ---- FR-SRC-06 -------------------------------------------------------------------------------
def test_fr_src_06_delete_removes_rows_files_and_jobs(
    client: TestClient, tiny_mp4: bytes, fake_ffprobe: None, app_env: Path
) -> None:
    sid = upload(client, tiny_mp4)
    client.post(f"/api/sources/{sid}/upload/complete")  # probe job is queued, not run
    job_key = f"rq:job:{job_id_for(UUID(sid), 'probe', 1)}"
    assert get_redis().exists(job_key)
    assert (app_env / "sources" / sid).is_dir()

    assert client.delete(f"/api/sources/{sid}").status_code == 204
    assert _count(Source) == 0
    assert _count(StageRun) == 0
    assert not (app_env / "sources" / sid).exists()
    assert not get_redis().exists(job_key)
    assert client.get(f"/api/sources/{sid}").status_code == 404
    assert client.delete(f"/api/sources/{sid}").status_code == 404
    run_worker()  # nothing left to do, must not crash


def test_job_for_deleted_source_exits_cleanly(
    client: TestClient, tiny_mp4: bytes, fake_ffprobe: None, app_env: Path
) -> None:
    sid = upload(client, tiny_mp4)
    client.post(f"/api/sources/{sid}/upload/complete")
    # delete the rows behind the queue's back so the job is still waiting when the worker starts
    with Session(get_engine()) as session:
        session.delete(session.get(Source, UUID(sid)))
        session.commit()
    run_worker()
    from rq import Queue
    from rq.registry import FailedJobRegistry

    from app.config import get_settings

    registry = FailedJobRegistry(
        queue=Queue(get_settings().queue_prefix + "default", connection=get_redis())
    )
    assert registry.count == 0
    assert not (app_env / "sources" / sid).exists()


def test_upload_is_atomic_complete_after_crash_leaves_no_partial_original(
    client: TestClient, tiny_mp4: bytes, app_env: Path
) -> None:
    """NFR-R1: partial data only ever lives in upload.part, never in original.*"""
    body = {"filename": "a.mp4", "size_bytes": len(tiny_mp4), **PERMISSION}
    sid = client.post("/api/sources/uploads", json=body).json()["source_id"]
    client.put(
        f"/api/sources/{sid}/upload",
        params={"offset": 0},
        content=tiny_mp4[:500],
        headers={"content-type": "application/octet-stream"},
    )
    files = sorted(p.name for p in (app_env / "sources" / sid).iterdir())
    assert files == ["upload.part"]
