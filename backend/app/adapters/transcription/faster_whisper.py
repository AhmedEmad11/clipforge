"""faster-whisper engine (FR-TRN-02/03). The library lives in the `gpu` extra and is only
imported when a job actually transcribes, so the API, CPU worker and host tests never need it."""

import wave
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from app.adapters.transcription.base import EngineOutput
from app.config import Settings
from app.core.transcript import EngineChoice, RawSegment, RawWord, choose_engine


def cuda_device_count() -> int:
    try:
        import ctranslate2  # type: ignore[import-not-found,unused-ignore]

        return int(ctranslate2.get_cuda_device_count())
    except Exception:  # noqa: BLE001 - missing lib or driver both mean "no GPU here"
        return 0


def _convert(segments: Any) -> Iterator[RawSegment]:
    for seg in segments:
        words = tuple(
            RawWord(float(w.start), float(w.end), str(w.word), float(w.probability))
            for w in (seg.words or ())
        )
        yield RawSegment(
            start_s=float(seg.start),
            end_s=float(seg.end),
            text=str(seg.text),
            words=words,
            avg_logprob=float(seg.avg_logprob),
            no_speech_prob=float(seg.no_speech_prob),
        )


WHISPER_SAMPLE_RATE = 16_000


def load_whisper_wav(path: Path) -> Any:
    """Read the extract_audio WAV (16 kHz mono s16le) into the float32 array Whisper takes.

    faster-whisper would otherwise decode the file with PyAV, and its call breaks on
    PyAV >= 16 (`metadata_errors` was removed). The audio is already in Whisper's format,
    so a plain WAV read is all that is needed.
    """
    import numpy as np  # ships with the gpu extra (ctranslate2 needs it)

    with wave.open(str(path), "rb") as wav:
        fmt = (wav.getnchannels(), wav.getsampwidth(), wav.getframerate())
        if fmt != (1, 2, WHISPER_SAMPLE_RATE):
            raise ValueError(
                f"expected 16 kHz mono 16-bit WAV, got {fmt[2]} Hz, {fmt[0]} channel(s), "
                f"{fmt[1] * 8}-bit; re-run the extract_audio stage"
            )
        frames = wav.readframes(wav.getnframes())
    return np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0


class FasterWhisperEngine:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._choice: EngineChoice | None = None

    def resolve(self) -> EngineChoice:
        if self._choice is None:
            s = self._settings
            self._choice = choose_engine(
                device_setting=s.whisper_device,
                cuda_device_count=cuda_device_count() if s.whisper_device != "cpu" else 0,
                model=s.whisper_model,
                cpu_model=s.whisper_cpu_model,
                compute_type=s.whisper_compute_type,
            )
        return self._choice

    def transcribe(self, audio_path: Path, language: str) -> EngineOutput:
        from faster_whisper import WhisperModel  # type: ignore[import-not-found,unused-ignore]

        s = self._settings
        choice = self.resolve()
        model = WhisperModel(
            choice.model,
            device=choice.device,
            compute_type=choice.compute_type,
            download_root=str(Path(s.models_dir) / "whisper"),
        )
        segments, info = model.transcribe(
            load_whisper_wav(audio_path),
            beam_size=s.whisper_beam_size,
            word_timestamps=True,
            vad_filter=s.whisper_vad,
            # Off: feeding earlier text back in is what makes Whisper loop on long audio.
            condition_on_previous_text=False,
            # Style hint for punctuation and capitals in every window (see config).
            hotwords=s.whisper_style_hint or None,
            language=language,  # chosen per source, never auto-detected (FR-TRN-06)
        )
        return EngineOutput(
            language=str(info.language),
            language_probability=float(info.language_probability),
            duration_s=float(info.duration),
            segments=_convert(segments),
        )
