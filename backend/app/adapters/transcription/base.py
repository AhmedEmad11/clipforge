"""Transcription port (NFR-M2). Implementations must not import heavy libs at module level."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from app.core.transcript import EngineChoice, RawSegment


@dataclass
class EngineOutput:
    language: str
    language_probability: float
    duration_s: float
    # Lazy: the engine does its work while this is consumed, so callers can report progress.
    segments: Iterator[RawSegment]


class TranscriptionEngine(Protocol):
    def resolve(self) -> EngineChoice:
        """Decide device/model/compute type without loading the model."""
        ...

    def transcribe(self, audio_path: Path, language: str) -> EngineOutput:
        """Load the model (once) and start transcribing in `language` (an ISO code such as
        "en" or "ar"; never auto-detected, FR-TRN-06). Word timestamps always on."""
        ...
