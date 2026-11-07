"""Phase 2 integration: FR-TRN-01..04, FR-TRN-06, FR-HLT-13 against real Postgres and Redis.

Whisper and ffmpeg are replaced by fakes: faster-whisper only exists in the GPU image."""

import json
import shutil
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.llm.ollama import OllamaClient
from app.adapters.transcription.base import EngineOutput
from app.config import Settings
from app.core.transcript import EngineChoice, RawSegment, RawWord
from app.db import get_engine
from app.models.source import Source
from app.models.transcript import TranscriptSegment, TranscriptWord
from app.pipeline.runner import enqueue_stage
from tests.integration.helpers import make_client, run_worker, stage, upload

pytestmark = pytest.mark.integration


def _segments() -> list[RawSegment]:
    return [
        RawSegment(
            0.0,
            1.0,
            " Hello world.",
            (RawWord(0.0, 0.5, " Hello", 0.99), RawWord(0.5, 1.0, " world.", 0.95)),
            -0.1,
            0.01,
        ),
        RawSegment(1.2, 2.0, " Bye", (RawWord(1.2, 2.0, " Bye", 0.9), RawWord(2.0, 2.0, " ", 0.1))),
    ]


class FakeEngine:
    device = "cpu"
    language = "en"
    probability = 0.99
    segments_factory = staticmethod(_segments)
    calls = 0

    def __init__(self, settings: Settings) -> None:
        pass

    def resolve(self) -> EngineChoice:
        return EngineChoice(self.device, "fake-small", "int8")

    def transcribe(self, audio_path: Path) -> EngineOutput:
        assert audio_path.name == "audio.wav" and audio_path.is_file()
        type(self).calls += 1
        segments: Iterator[RawSegment] = iter(type(self).segments_factory())
        return EngineOutput(self.language, self.probability, 2.0, segments)


@pytest.fixture(autouse=True)
def fakes(monkeypatch: pytest.MonkeyPatch, ffprobe_json: str) -> type[FakeEngine]:
    class Engine(FakeEngine):
        pass

    def fake_extract(src: Path, dst: Path, **kw: Any) -> None:
        Path(dst).write_bytes(b"RIFF....WAVE")
        if kw.get("on_progress"):
            kw["on_progress"](0.5)

    monkeypatch.setattr(
        "app.pipeline.stages.probe.run_ffprobe", lambda path: json.loads(ffprobe_json)
    )
    monkeypatch.setattr("app.pipeline.stages.extract_audio.run_extract_audio", fake_extract)
    monkeypatch.setattr("app.pipeline.stages.transcribe.create_engine", lambda s: Engine(s))
    return Engine


@pytest.fixture
def client(app_env: Path) -> TestClient:
    return make_client()


def _counts() -> tuple[int, int]:
    with Session(get_engine()) as session:
        return (
            session.scalar(select(func.count()).select_from(TranscriptSegment)) or 0,
            session.scalar(select(func.count()).select_from(TranscriptWord)) or 0,
        )


def _process(client: TestClient, tiny_mp4: bytes) -> tuple[str, dict[str, Any]]:
    sid = upload(client, tiny_mp4)
    assert client.post(f"/api/sources/{sid}/upload/complete").status_code == 200
    run_worker()
    return sid, client.get(f"/api/sources/{sid}").json()


def test_pipeline_chain_persists_transcript(client: TestClient, tiny_mp4: bytes) -> None:
    sid, detail = _process(client, tiny_mp4)
    assert detail["status"] == "ready"
    assert [s["stage"] for s in detail["stages"]] == ["probe", "extract_audio", "transcribe"]
    assert all(s["status"] == "done" for s in detail["stages"])
    assert detail["language"] == "en"
    out = stage(detail, "transcribe")["output_ref"]
    assert (out["model"], out["device"], out["segments"], out["words"]) == (
        "fake-small",
        "cpu",
        2,
        3,
    )
    assert stage(detail, "extract_audio")["output_ref"]["audio_path"] == f"sources/{sid}/audio.wav"

    body = client.get(f"/api/sources/{sid}/transcript").json()
    assert set(body) == {"language", "model", "segments"}
    assert (body["language"], body["model"]) == ("en", "fake-small (cpu)")
    first, second = body["segments"]
    assert set(first) == {"idx", "start_s", "end_s", "text", "speaker", "words"}
    assert set(first["words"][0]) == {"idx", "start_s", "end_s", "text", "prob"}
    assert first["text"] == "Hello world."
    assert [w["text"] for w in first["words"]] == ["Hello", "world."]
    assert [w["idx"] for s in body["segments"] for w in s["words"]] == [0, 1, 2]  # blank dropped
    assert second["words"][0]["start_s"] == 1.2
    assert first["speaker"] is None


def test_rerun_replaces_transcript(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine]
) -> None:
    sid, _ = _process(client, tiny_mp4)
    assert _counts() == (2, 3)
    fakes.segments_factory = staticmethod(
        lambda: [RawSegment(0, 1, "only", (RawWord(0, 1, "only", 0.5),))]
    )
    with Session(get_engine()) as session:
        enqueue_stage(session, UUID(sid), "transcribe")
    run_worker()
    assert _counts() == (1, 1)
    body = client.get(f"/api/sources/{sid}/transcript").json()
    assert [s["text"] for s in body["segments"]] == ["only"]
    assert fakes.calls == 2


def test_fr_trn_06_non_english_fails_without_retry(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine]
) -> None:
    fakes.language = "fr"
    fakes.probability = 0.97
    sid, detail = _process(client, tiny_mp4)
    run = stage(detail, "transcribe")
    assert run["status"] == "failed"
    assert run["attempts"] == 1
    assert run["error"] == (
        "Transcribe failed: the audio was detected as fr (p=0.97). "
        "ClipForge only supports English sources. "
        "Delete this source, or disable CLIPFORGE_REQUIRE_ENGLISH to process it anyway."
    )
    assert detail["status"] == "failed"
    assert _counts() == (0, 0)
    assert client.get(f"/api/sources/{sid}/transcript").status_code == 404


def test_fr_trn_06_require_english_can_be_disabled(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.conftest import clear_caches

    monkeypatch.setenv("CLIPFORGE_REQUIRE_ENGLISH", "false")
    clear_caches()
    fakes.language = "fr"
    fakes.probability = 0.97
    sid, detail = _process(make_client(), tiny_mp4)
    assert stage(detail, "transcribe")["status"] == "done"
    assert detail["language"] == "fr"


def test_fr_hlt_13_cuda_unloads_ollama_first(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine], monkeypatch: pytest.MonkeyPatch
) -> None:
    unloads: list[str] = []

    def record(self: OllamaClient, timeout: float = 3.0) -> list[str]:
        unloads.append("called")
        return []

    monkeypatch.setattr(OllamaClient, "unload_all", record)
    fakes.device = "cuda"
    _, detail = _process(client, tiny_mp4)
    assert stage(detail, "transcribe")["output_ref"]["device"] == "cuda"
    assert len(unloads) == 1


def test_cpu_does_not_touch_ollama(
    client: TestClient, tiny_mp4: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(self: OllamaClient, timeout: float = 3.0) -> list[str]:
        raise AssertionError("must not be called on cpu")

    monkeypatch.setattr(OllamaClient, "unload_all", boom)
    _, detail = _process(client, tiny_mp4)
    assert stage(detail, "transcribe")["status"] == "done"


def test_engine_crash_is_retried_once_then_fails(
    client: TestClient, tiny_mp4: bytes, fakes: type[FakeEngine]
) -> None:
    def broken() -> list[RawSegment]:
        raise RuntimeError("kaboom")

    fakes.segments_factory = staticmethod(broken)
    _, detail = _process(client, tiny_mp4)
    run = stage(detail, "transcribe")
    assert (run["status"], run["attempts"], run["max_attempts"]) == ("failed", 2, 2)
    assert run["error"].startswith("Transcribe failed after 2 attempts: Whisper failed on cpu")


def test_extract_audio_fails_without_audio_stream(
    client: TestClient, tiny_mp4: bytes, monkeypatch: pytest.MonkeyPatch, ffprobe_json: str
) -> None:
    data = json.loads(ffprobe_json)
    data["streams"] = [s for s in data["streams"] if s["codec_type"] != "audio"]
    monkeypatch.setattr("app.pipeline.stages.probe.run_ffprobe", lambda path: data)
    _, detail = _process(client, tiny_mp4)
    run = stage(detail, "extract_audio")
    assert run["status"] == "failed"
    assert run["attempts"] == 1
    assert run["error"].startswith("Extract audio failed: the video has no audio stream.")
    assert "transcribe" not in [s["stage"] for s in detail["stages"]]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed on this host")
def test_fr_trn_01_real_extract_audio(
    client: TestClient, tiny_mp4: bytes, monkeypatch: pytest.MonkeyPatch, app_env: Path
) -> None:
    import wave

    from app.adapters.video.ffmpeg import run_extract_audio

    monkeypatch.setattr("app.pipeline.stages.extract_audio.run_extract_audio", run_extract_audio)
    sid, detail = _process(client, tiny_mp4)
    assert stage(detail, "extract_audio")["status"] == "done"
    with wave.open(str(app_env / "sources" / sid / "audio.wav")) as wav:
        assert (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) == (16000, 1, 2)
    assert not (app_env / "sources" / sid / "audio.tmp.wav").exists()


def test_transcript_404s(client: TestClient, tiny_mp4: bytes) -> None:
    assert (
        client.get("/api/sources/00000000-0000-0000-0000-000000000000/transcript").status_code
        == 404
    )
    sid = upload(client, tiny_mp4)
    assert client.get(f"/api/sources/{sid}/transcript").status_code == 404


def test_deleting_source_cascades_transcript(client: TestClient, tiny_mp4: bytes) -> None:
    sid, _ = _process(client, tiny_mp4)
    assert _counts()[0] > 0
    assert client.delete(f"/api/sources/{sid}").status_code == 204
    assert _counts() == (0, 0)
    with Session(get_engine()) as session:
        assert session.get(Source, UUID(sid)) is None


def test_fr_trn_04_media_supports_range(client: TestClient, tiny_mp4: bytes) -> None:
    missing = "00000000-0000-0000-0000-000000000000"
    sid = upload(client, tiny_mp4)
    assert client.post(f"/api/sources/{sid}/upload/complete").status_code == 200
    ranged = client.get(f"/api/sources/{sid}/media", headers={"Range": "bytes=0-99"})
    assert ranged.status_code == 206
    assert len(ranged.content) == 100
    assert ranged.content == tiny_mp4[:100]
    assert ranged.headers["content-range"] == f"bytes 0-99/{len(tiny_mp4)}"
    assert ranged.headers["content-type"] == "video/mp4"
    assert ranged.headers["accept-ranges"] == "bytes"
    assert "attachment" not in ranged.headers.get("content-disposition", "")
    tail = client.get(f"/api/sources/{sid}/media", headers={"Range": "bytes=-50"})
    assert tail.status_code == 206 and tail.content == tiny_mp4[-50:]
    full = client.get(f"/api/sources/{sid}/media")
    assert full.status_code == 200 and full.content == tiny_mp4
    assert client.get(f"/api/sources/{missing}/media").status_code == 404
