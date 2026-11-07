"""FR-TRN-02: the WAV loader that feeds Whisper without PyAV. Needs numpy (gpu extra),
so it runs in the worker-gpu image and is skipped on the host."""

import struct
import wave
from pathlib import Path

import pytest

np = pytest.importorskip("numpy")

from app.adapters.transcription.faster_whisper import load_whisper_wav  # noqa: E402


def _write_wav(path: Path, samples: list[int], rate: int = 16_000, channels: int = 1) -> None:
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(struct.pack(f"<{len(samples)}h", *samples))


def test_fr_trn_02_loads_16k_mono_as_float32(tmp_path: Path) -> None:
    path = tmp_path / "a.wav"
    _write_wav(path, [0, 16384, -32768, 32767])
    audio = load_whisper_wav(path)
    assert audio.dtype == np.float32
    assert audio.tolist() == pytest.approx([0.0, 0.5, -1.0, 32767 / 32768])


@pytest.mark.parametrize(("rate", "channels"), [(44_100, 1), (16_000, 2)])
def test_fr_trn_02_rejects_other_formats(tmp_path: Path, rate: int, channels: int) -> None:
    path = tmp_path / "b.wav"
    _write_wav(path, [0, 0], rate=rate, channels=channels)
    with pytest.raises(ValueError, match="extract_audio"):
        load_whisper_wav(path)
