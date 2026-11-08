"""Phase 6: runtime settings (FR-SET-01), disk usage and cleanup (NFR-R3), system status."""

from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.config import get_settings
from app.db import get_engine
from app.models.clip import Clip, ClipVersion
from app.models.stage_run import StageRun
from app.pipeline.highlights import write_signals
from app.pipeline.render import RenderDeps
from app.pipeline.runner import RunnerDeps
from app.services.app_settings import effective_settings
from tests.conftest import clear_caches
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


@pytest.fixture
def client(hl_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> TestClient:
    monkeypatch.setenv("CLIPFORGE_MODELS_DIR", str(tmp_path / "models"))
    monkeypatch.setenv("CLIPFORGE_OUTPUT_DIR", str(tmp_path / "output"))
    clear_caches()
    return make_client()


def values(client: TestClient) -> dict[str, Any]:
    body = client.get("/api/settings").json()
    return {s["key"]: s for s in body["settings"]}


# ---- settings API -----------------------------------------------------------------------------


def test_fr_set_01_get_lists_defaults_and_nothing_overridden(client: TestClient) -> None:
    body = client.get("/api/settings").json()
    items = {s["key"]: s for s in body["settings"]}
    assert {"ollama_url", "whisper_model", "highlight_top_n", "auto_render"} <= set(items)
    assert not any(s["overridden"] for s in items.values())
    assert items["highlight_top_n"]["value"] == items["highlight_top_n"]["default"] == 15
    assert items["default_language"]["value"] == "en"
    assert body["models_cached"]["whisper"] == []  # empty temp models dir
    assert any("not downloaded" in w for w in body["warnings"])


def test_fr_set_01_patch_overrides_and_reset_restores(client: TestClient) -> None:
    res = client.patch(
        "/api/settings",
        json={"values": {"highlight_top_n": 5, "ollama_model": "gemma4:27b", "auto_render": False}},
    )
    assert res.status_code == 200, res.text
    items = {s["key"]: s for s in res.json()["settings"]}
    assert items["highlight_top_n"] == {**items["highlight_top_n"], "value": 5, "default": 15}
    assert items["highlight_top_n"]["overridden"] and items["ollama_model"]["overridden"]
    assert not items["clip_min_s"]["overridden"]
    assert get_settings().highlight_top_n == 15  # the cached env settings are never mutated
    assert effective_settings().highlight_top_n == 5

    one = client.post("/api/settings/reset", json={"key": "highlight_top_n"}).json()
    assert {s["key"]: s for s in one["settings"]}["highlight_top_n"]["value"] == 15
    assert values(client)["ollama_model"]["overridden"]

    client.post("/api/settings/reset")
    assert not any(s["overridden"] for s in values(client).values())
    assert client.post("/api/settings/reset", json={"key": "nope"}).status_code == 422


def test_fr_set_01_setting_back_to_default_drops_the_override(client: TestClient) -> None:
    client.patch("/api/settings", json={"values": {"highlight_top_n": 5}})
    client.patch("/api/settings", json={"values": {"highlight_top_n": 15}})
    assert not values(client)["highlight_top_n"]["overridden"]


def test_fr_set_01_invalid_patch_saves_nothing(client: TestClient) -> None:
    res = client.patch(
        "/api/settings",
        json={"values": {"highlight_top_n": 7, "ollama_url": "ftp://nope", "clip_min_s": 90}},
    )
    assert res.status_code == 422
    errors = res.json()["errors"]
    assert set(errors) == {"ollama_url", "clip_min_s"}
    assert "not saved" in res.json()["detail"]
    assert not values(client)["highlight_top_n"]["overridden"]  # all-or-nothing
    assert client.patch("/api/settings", json={"values": {}}).status_code == 422
    zero = {k: 0 for k in values(client) if k.startswith("highlight_weight_")}
    assert client.patch("/api/settings", json={"values": zero}).status_code == 422


def test_fr_set_01_whisper_model_cache_is_reported(client: TestClient, app_env: Path) -> None:
    models = Path(get_settings().models_dir) / "whisper"
    snap = models / "models--mobiuslabsgmbh--faster-whisper-large-v3-turbo" / "snapshots" / "abc"
    snap.mkdir(parents=True)
    (snap / "model.bin").write_bytes(b"x")
    (models / "models--Systran--faster-whisper-small").mkdir()  # incomplete: no model.bin
    body = client.get("/api/settings").json()
    assert body["models_cached"]["whisper"] == ["large-v3-turbo"]
    # The GPU model is cached: only the CPU fallback is mentioned, as a conditional note.
    assert not any("'large-v3-turbo'" in w for w in body["warnings"])
    assert any(
        "fallback" in w and "only if a transcription runs without a GPU" in w and "480 MB" in w
        for w in body["warnings"]
    )
    changed = client.patch("/api/settings", json={"values": {"whisper_model": "medium"}}).json()
    assert any("'medium' is not downloaded" in w and "1.5 GB" in w for w in changed["warnings"])


# ---- layering: jobs read the effective settings -----------------------------------------------


def test_fr_set_01_job_deps_read_the_override_at_start(client: TestClient) -> None:
    assert RunnerDeps().settings.highlight_top_n == 15
    client.patch("/api/settings", json={"values": {"highlight_top_n": 3, "default_language": "ar"}})
    # A new job builds fresh deps, so it sees the change without restarting anything.
    assert RunnerDeps().settings.highlight_top_n == 3
    assert RenderDeps().settings.highlight_top_n == 3
    assert RunnerDeps().settings.default_language.value == "ar"


def test_fr_set_01_detection_uses_the_overridden_top_n_and_auto_render(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "app.pipeline.stages.detect_highlights.create_provider",
        lambda s: ScriptedLLM(window_replies()),
    )
    client.patch("/api/settings", json={"values": {"highlight_top_n": 2, "auto_render": False}})
    source_id = make_source(loudness=[-30.0] * 360)
    run_detect(source_id)
    cands = client.get(f"/api/sources/{source_id}/candidates").json()
    assert len(cands) == 2
    assert client.get(f"/api/sources/{source_id}/clips").json() == []  # auto_render off


def test_fr_set_01_unreadable_settings_fall_back_to_env(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom() -> Any:
        raise RuntimeError("db down")

    monkeypatch.setattr("app.services.app_settings.get_session_factory", boom)
    assert effective_settings().highlight_top_n == 15


# ---- disk usage and cleanup -------------------------------------------------------------------


def seed_files(source_id: UUID) -> Path:
    storage = get_storage()
    folder = storage.ensure_source_dir(source_id)
    (folder / "original.mp4").write_bytes(b"o" * 1000)
    (folder / "audio.wav").write_bytes(b"a" * 400)
    write_signals(storage, source_id, [-30.0] * 5)
    return folder


def add_clip(source_id: UUID, versions: list[tuple[int, str, int]]) -> UUID:
    """versions: (number, render_status, bytes). Writes a file for each finished one."""
    storage = get_storage()
    with Session(get_engine()) as session:
        clip = Clip(source_id=source_id, status="to_review")
        session.add(clip)
        session.flush()
        folder = storage.clip_dir(source_id, clip.id)
        folder.mkdir(parents=True, exist_ok=True)
        for number, status, size in versions:
            rel = None
            if status == "done":
                path = folder / f"v{number}.mp4"
                path.write_bytes(b"v" * size)
                rel = storage.relative(path)
            session.add(
                ClipVersion(
                    clip_id=clip.id,
                    version=number,
                    start_s=1.0,
                    end_s=30.0,
                    layout="auto_crop",
                    caption_style="bold_yellow",
                    render_status=status,
                    output_path=rel,
                )
            )
        session.commit()
        return clip.id


def test_nfr_r3_disk_report_breaks_down_each_source(client: TestClient) -> None:
    source_id = make_source(loudness=None)
    seed_files(source_id)
    add_clip(source_id, [(1, "done", 50), (2, "done", 70)])
    output = Path(get_settings().output_dir)
    output.mkdir(parents=True, exist_ok=True)
    (output / "kept.mp4").write_bytes(b"k" * 33)

    body = client.get("/api/system/disk").json()
    row = next(r for r in body["sources"] if r["source_id"] == str(source_id))
    assert row["original_bytes"] == 1000 and row["audio_bytes"] == 400
    assert row["signals_bytes"] > 0 and row["renders_bytes"] == 120
    assert row["total_bytes"] == sum(
        row[k]
        for k in ("original_bytes", "audio_bytes", "signals_bytes", "renders_bytes", "other_bytes")
    )
    assert row["reclaimable_bytes"] == 400
    assert row["old_versions_bytes"] == 50  # v1 is superseded by v2
    assert body["totals"]["original_bytes"] >= 1000
    assert body["volume"]["free_bytes"] > 0
    assert body["output_bytes"] == 33


def test_nfr_r3_cleanup_removes_audio_only_by_default(client: TestClient) -> None:
    source_id = make_source(loudness=None)
    folder = seed_files(source_id)
    clip_id = add_clip(source_id, [(1, "done", 50), (2, "done", 70)])
    output = Path(get_settings().output_dir)
    output.mkdir(parents=True, exist_ok=True)
    (output / "kept.mp4").write_bytes(b"k")

    res = client.post(f"/api/sources/{source_id}/cleanup")
    assert res.status_code == 200, res.text
    assert res.json()["freed_bytes"] == 400 and res.json()["removed_audio"]
    assert not (folder / "audio.wav").exists()
    assert (folder / "original.mp4").exists() and (folder / "signals.json").exists()
    assert len(list((folder / "clips" / str(clip_id)).iterdir())) == 2
    assert (output / "kept.mp4").exists()
    assert client.post(f"/api/sources/{source_id}/cleanup").json()["freed_bytes"] == 0


def test_nfr_r3_cleanup_old_versions_keeps_current_and_busy(client: TestClient) -> None:
    source_id = make_source(loudness=None)
    folder = seed_files(source_id)
    clip_id = add_clip(source_id, [(1, "done", 50), (2, "failed", 0), (3, "done", 70)])
    res = client.post(f"/api/sources/{source_id}/cleanup", json={"include_old_versions": True})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["removed_versions"] == 2 and body["freed_bytes"] == 400 + 50
    left = sorted(p.name for p in (folder / "clips" / str(clip_id)).iterdir())
    assert left == ["v3.mp4"]
    clip = client.get(f"/api/clips/{clip_id}").json()
    assert [v["version"] for v in clip["versions"]] == [3]


def test_nfr_r3_cleanup_is_refused_while_work_is_queued_or_running(client: TestClient) -> None:
    source_id = make_source(loudness=None)
    folder = seed_files(source_id)
    with Session(get_engine()) as session:
        session.add(StageRun(source_id=source_id, stage="transcribe", status="running"))
        session.commit()
    res = client.post(f"/api/sources/{source_id}/cleanup")
    assert res.status_code == 409
    assert "transcribe stage is running" in res.json()["detail"]
    assert (folder / "audio.wav").exists()

    other = make_source(loudness=None)
    seed_files(other)
    add_clip(other, [(1, "done", 10), (2, "running", 0)])
    res = client.post(f"/api/sources/{other}/cleanup", json={"include_old_versions": True})
    assert res.status_code == 409 and "render is running" in res.json()["detail"]
    assert client.post(f"/api/sources/{UUID(int=1)}/cleanup").status_code == 404


# ---- system status ----------------------------------------------------------------------------


def test_system_status_shape(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    class Fake:
        def __init__(self, *_a: Any, **_k: Any) -> None: ...
        def list_models(self) -> list[str]:
            return ["gemma4:12b"]

    monkeypatch.setattr("app.api.system.OllamaClient", Fake)
    body = client.get("/api/system/status").json()
    assert body["status"] == "ok"
    assert [q["name"] for q in body["queues"]] == ["default", "gpu", "render"]
    assert all({"queued", "running", "workers"} <= set(q) for q in body["queues"])
    assert body["ollama"]["reachable"] and body["ollama"]["model_present"]
    assert body["disk"]["free_bytes"] > 0
    assert isinstance(body["warnings"], list)
