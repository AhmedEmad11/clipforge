"""FR-TRN-02: the real FasterWhisperEngine end to end. Slow: loads a Whisper model.

Run inside the worker-gpu image (it has faster-whisper and ffmpeg):
  docker compose ... run --rm worker-gpu pytest -m slow tests/unit/test_whisper_slow.py
The first run downloads the model into CLIPFORGE_MODELS_DIR/whisper (needs internet).
"""

import importlib.util
import shutil
from pathlib import Path

import pytest

from app.adapters.transcription.faster_whisper import FasterWhisperEngine
from app.adapters.video.ffmpeg import run_extract_audio
from app.config import Settings
from app.core.transcript import normalize_segments

pytestmark = pytest.mark.slow


@pytest.mark.skipif(
    importlib.util.find_spec("faster_whisper") is None, reason="faster-whisper is not installed"
)
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed")
def test_real_engine_on_fixture_audio(fixture_dir: Path, tmp_path: Path) -> None:
    wav = tmp_path / "audio.wav"
    run_extract_audio(fixture_dir / "tiny.mp4", wav, duration_s=2.0)
    settings = Settings()  # honors CLIPFORGE_MODELS_DIR / CLIPFORGE_WHISPER_* from the env
    engine = FasterWhisperEngine(settings)
    output = engine.transcribe(wav, "en")
    raw = list(output.segments)  # the fixture is a tone: zero segments is a valid transcript
    segments = normalize_segments(raw, output.duration_s)
    assert output.language
    assert 0.0 <= output.language_probability <= 1.0
    assert output.duration_s == pytest.approx(2.0, abs=0.2)
    for segment in segments:
        assert segment.end_s >= segment.start_s
        assert [w.idx for w in segment.words] == sorted(w.idx for w in segment.words)
