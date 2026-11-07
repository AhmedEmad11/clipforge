"""FR-TRN-06 / FR-TRN-07: the language is chosen per source and passed to Whisper.

Whisper and ffmpeg are replaced by fakes (faster-whisper only exists in the GPU image)."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.transcription.base import EngineOutput
from app.config import Settings
from app.core.enums import StageStatus
from app.core.transcript import EngineChoice, RawSegment, RawWord
from app.db import get_engine
from app.models.stage_run import StageRun
from tests.integration.helpers import PERMISSION, make_client, run_worker, stage, upload

pytestmark = pytest.mark.integration

MISSING = "00000000-0000-0000-0000-000000000000"


class FakeEngine:
    requested: list[str] = []
    detected = "en"  # what Whisper "reports", independent of what was requested

    def __init__(self, settings: Settings) -> None:
        pass

    def resolve(self) -> EngineChoice:
        return EngineChoice("cpu", "fake-small", "int8")

    def transcribe(self, audio_path: Path, language: str) -> EngineOutput:
        type(self).requested.append(language)
        seg = RawSegment(0, 1, "hi", (RawWord(0, 1, "hi", 0.9),))
        segments: Iterator[RawSegment] = iter([seg])
        return EngineOutput(type(self).detected, 0.42, 1.0, segments)


@pytest.fixture(autouse=True)
def fakes(monkeypatch: pytest.MonkeyPatch, ffprobe_json: str) -> type[FakeEngine]:
    class Engine(FakeEngine):
        requested: list[str] = []

    def fake_extract(src: Path, dst: Path, **kw: Any) -> None:
        Path(dst).write_bytes(b"RIFF....WAVE")

    monkeypatch.setattr(
        "app.pipeline.stages.probe.run_ffprobe", lambda path: json.loads(ffprobe_json)
    )
    monkeypatch.setattr("app.pipeline.stages.extract_audio.run_extract_audio", fake_extract)
    monkeypatch.setattr("app.pipeline.stages.transcribe.create_engine", lambda s: Engine(s))
    return Engine


@pytest.fixture
def client(app_env: Path) -> TestClient:
    return make_client()


def _create(client: TestClient, tiny_mp4: bytes, **extra: Any) -> str:
    created = client.post(
        "/api/sources/uploads",
        json={"filename": "c.mp4", "size_bytes": len(tiny_mp4), **PERMISSION, **extra},
    )
    assert created.status_code == 201, created.text
    sid: str = created.json()["source_id"]
    res = client.put(
        f"/api/sources/{sid}/upload",
        params={"offset": 0},
        content=tiny_mp4,
        headers={"content-type": "application/octet-stream"},
    )
    assert res.status_code == 200, res.text
    return sid


def _complete(client: TestClient, sid: str) -> dict[str, Any]:
    assert client.post(f"/api/sources/{sid}/upload/complete").status_code == 200
    return client.get(f"/api/sources/{sid}").json()  # type: ignore[no-any-return]


def test_fr_trn_06_upload_defaults_to_english(client: TestClient, tiny_mp4: bytes) -> None:
    sid = upload(client, tiny_mp4)
    assert client.get(f"/api/sources/{sid}").json()["language"] == "en"


def test_fr_trn_06_default_language_is_configurable(
    app_env: Path, tiny_mp4: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.conftest import clear_caches

    monkeypatch.setenv("CLIPFORGE_DEFAULT_LANGUAGE", "ar")
    clear_caches()
    client = make_client()
    sid = upload(client, tiny_mp4)
    assert client.get(f"/api/sources/{sid}").json()["language"] == "ar"
    explicit = _create(client, tiny_mp4, language="en")
    assert client.get(f"/api/sources/{explicit}").json()["language"] == "en"


def test_fr_trn_06_upload_stores_chosen_language(client: TestClient, tiny_mp4: bytes) -> None:
    sid = _create(client, tiny_mp4, language="ar")
    detail = _complete(client, sid)
    assert detail["language"] == "ar"
    summary = next(s for s in client.get("/api/sources").json()["items"] if s["id"] == sid)
    assert summary["language"] == "ar"


def test_fr_trn_06_url_source_stores_language(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, fixture_dir: Path
) -> None:
    from tests.conftest import clear_caches
    from tests.integration.helpers import serve_directory

    monkeypatch.setenv("CLIPFORGE_ALLOW_PRIVATE_URLS", "true")
    clear_caches()
    client = make_client()
    with serve_directory(fixture_dir) as base:
        url = f"{base}/tiny.mp4"
        arabic = client.post("/api/sources", json={"url": url, "language": "ar", **PERMISSION})
        default = client.post("/api/sources", json={"url": url, **PERMISSION})
    assert arabic.status_code == 201 and arabic.json()["language"] == "ar"
    assert default.status_code == 201 and default.json()["language"] == "en"


def test_fr_trn_06_unsupported_language_is_422(client: TestClient, tiny_mp4: bytes) -> None:
    body = {"filename": "c.mp4", "size_bytes": 10, **PERMISSION}
    assert client.post("/api/sources/uploads", json={**body, "language": "fr"}).status_code == 422
    assert (
        client.post(
            "/api/sources",
            json={"url": "https://example.com/a.mp4", "language": "xx", **PERMISSION},
        ).status_code
        == 422
    )


def test_fr_trn_06_stage_passes_language_and_keeps_it(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine]
) -> None:
    fakes.detected = "en"  # Whisper "heard" English; the owner said Arabic
    sid = _create(client, tiny_mp4, language="ar")
    _complete(client, sid)
    run_worker()
    assert fakes.requested == ["ar"]
    detail = client.get(f"/api/sources/{sid}").json()
    assert detail["language"] == "ar"  # not overwritten by the detected language
    out = stage(detail, "transcribe")["output_ref"]
    assert (out["requested_language"], out["language"], out["language_probability"]) == (
        "ar",
        "en",
        0.42,
    )
    assert client.get(f"/api/sources/{sid}/transcript").json()["language"] == "ar"


def test_fr_trn_07_language_saved_before_transcription(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine]
) -> None:
    sid = _create(client, tiny_mp4)  # upload not completed: no stage has run
    res = client.put(f"/api/sources/{sid}/language", json={"language": "ar"})
    assert res.status_code == 200, res.text
    assert res.json()["language"] == "ar"
    assert res.json()["stages"] == []
    _complete(client, sid)
    run_worker()
    assert fakes.requested == ["ar"]


def test_fr_trn_07_change_after_transcription_reruns_it(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine]
) -> None:
    sid = _create(client, tiny_mp4)
    _complete(client, sid)
    run_worker()
    assert fakes.requested == ["en"]
    res = client.put(f"/api/sources/{sid}/language", json={"language": "ar"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["language"] == "ar"
    assert stage(body, "transcribe")["status"] == "queued"
    assert stage(body, "probe")["status"] == "done"  # earlier stages are untouched
    run_worker()
    assert fakes.requested == ["en", "ar"]
    final = client.get(f"/api/sources/{sid}").json()
    assert (final["language"], final["status"]) == ("ar", "ready")
    assert client.get(f"/api/sources/{sid}/transcript").json()["language"] == "ar"


def test_fr_trn_07_same_language_after_success_is_a_noop(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine]
) -> None:
    sid = _create(client, tiny_mp4)
    _complete(client, sid)
    run_worker()
    res = client.put(f"/api/sources/{sid}/language", json={"language": "en"})
    assert res.status_code == 200
    assert stage(res.json(), "transcribe")["status"] == "done"
    assert fakes.requested == ["en"]


def test_fr_trn_07_failed_transcription_is_rerun_with_new_language(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine]
) -> None:
    sid = _create(client, tiny_mp4)
    _complete(client, sid)
    run_worker()
    with Session(get_engine()) as session:
        run = session.scalars(
            select(StageRun).where(StageRun.source_id == UUID(sid), StageRun.stage == "transcribe")
        ).one()
        run.status = StageStatus.FAILED
        session.commit()
    res = client.put(f"/api/sources/{sid}/language", json={"language": "ar"})
    assert res.status_code == 200
    assert stage(res.json(), "transcribe")["status"] == "queued"
    run_worker()
    assert fakes.requested == ["en", "ar"]


def test_fr_trn_07_conflict_while_a_stage_is_running(
    client: TestClient, tiny_mp4: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    sid = _create(client, tiny_mp4)
    _complete(client, sid)
    run_worker()
    with Session(get_engine()) as session:
        run = session.scalars(
            select(StageRun).where(StageRun.source_id == UUID(sid), StageRun.stage == "transcribe")
        ).one()
        run.status = StageStatus.RUNNING
        session.commit()
    monkeypatch.setattr("app.services.sources.rq_job_is_alive", lambda job_id: True)
    res = client.put(f"/api/sources/{sid}/language", json={"language": "ar"})
    assert res.status_code == 409
    assert "transcribe" in res.json()["detail"] and "Wait" in res.json()["detail"]
    assert client.get(f"/api/sources/{sid}").json()["language"] == "en"


def test_fr_trn_07_validation_and_missing(client: TestClient, tiny_mp4: bytes) -> None:
    sid = _create(client, tiny_mp4)
    assert client.put(f"/api/sources/{sid}/language", json={"language": "fr"}).status_code == 422
    assert client.put(f"/api/sources/{sid}/language", json={}).status_code == 422
    missing = client.put(f"/api/sources/{MISSING}/language", json={"language": "ar"})
    assert missing.status_code == 404
