from pathlib import Path
from types import SimpleNamespace
from typing import Any
from uuid import uuid4

import pytest

from app.adapters.storage.local import LocalStorage
from app.core.diskusage import classify
from app.pipeline.stages import analyze_audio, extract_audio, transcribe
from app.services.disk import breakdown


@pytest.mark.parametrize(
    ("parts", "expected"),
    [
        (("original.mp4",), "original"),
        (("audio.wav",), "audio"),
        (("audio.tmp.wav",), "audio"),
        (("signals.json",), "signals"),
        (("clips", "abc", "v1.mp4"), "renders"),
        (("clips", "abc", "v1.jpg"), "renders"),
        (("upload.part",), "other"),
        (("misc", "x.bin"), "other"),
    ],
)
def test_nfr_r3_classify(parts: tuple[str, ...], expected: str) -> None:
    assert classify(parts) == expected


def test_nfr_r3_breakdown_sums_per_category(tmp_path: Path) -> None:
    (tmp_path / "clips" / "c1").mkdir(parents=True)
    (tmp_path / "original.mp4").write_bytes(b"x" * 1000)
    (tmp_path / "audio.wav").write_bytes(b"x" * 300)
    (tmp_path / "signals.json").write_bytes(b"x" * 20)
    (tmp_path / "clips" / "c1" / "v1.mp4").write_bytes(b"x" * 70)
    (tmp_path / "clips" / "c1" / "v1.jpg").write_bytes(b"x" * 5)
    (tmp_path / "stray.txt").write_bytes(b"x" * 2)
    assert breakdown(tmp_path) == {
        "original": 1000,
        "audio": 300,
        "signals": 20,
        "renders": 75,
        "other": 2,
    }
    assert breakdown(tmp_path / "missing") == dict.fromkeys(
        ("original", "audio", "signals", "renders", "other"), 0
    )


def test_nfr_r3_missing_audio_is_re_extracted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = LocalStorage(tmp_path)
    source_id = uuid4()
    ctx: Any = SimpleNamespace(storage=storage, source_id=source_id)
    calls: list[int] = []

    def fake_run(c: Any) -> dict[str, Any]:
        calls.append(1)
        (storage.ensure_source_dir(source_id) / "audio.wav").write_bytes(b"wav")
        return {}

    monkeypatch.setattr(extract_audio, "run", fake_run)
    path = extract_audio.ensure_audio(ctx)
    assert path.read_bytes() == b"wav" and calls == [1]
    extract_audio.ensure_audio(ctx)  # present now: no second extraction
    assert calls == [1]
    # Both downstream stages use the same helper instead of failing.
    assert getattr(transcribe, "ensure_audio") is extract_audio.ensure_audio  # noqa: B009
    assert getattr(analyze_audio, "ensure_audio") is extract_audio.ensure_audio  # noqa: B009
