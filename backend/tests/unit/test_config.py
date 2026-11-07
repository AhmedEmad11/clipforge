import pytest

from app.config import Settings


def test_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    for key in ("OLLAMA_URL", "OLLAMA_MODEL", "MEDIA_DIR"):
        monkeypatch.delenv(f"CLIPFORGE_{key}", raising=False)
    s = Settings(_env_file=None)
    assert s.ollama_url == "http://localhost:11434"
    assert s.ollama_model == "gemma4:12b"
    assert s.media_dir == "/data/media"
    assert s.cors_origins == ["http://localhost:3000"]


def test_env_override(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLIPFORGE_OLLAMA_MODEL", "other:1b")
    assert Settings(_env_file=None).ollama_model == "other:1b"
