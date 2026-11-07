"""Transcribe stage (FR-TRN-02/03/06): faster-whisper with word timestamps and VAD.

The engine is created per job. RQ forks a work-horse per job, so the model and its VRAM are
released when the job ends and Gemma can load next (FR-HLT-13).
"""

import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, insert
from sqlalchemy.orm import Session

from app.adapters.llm.ollama import OllamaClient
from app.adapters.transcription import FasterWhisperEngine, TranscriptionEngine
from app.config import Settings
from app.core.progress import ProgressThrottle
from app.core.transcript import (
    LanguageError,
    RawSegment,
    Segment,
    check_language,
    normalize_segments,
)
from app.models.transcript import TranscriptSegment, TranscriptWord
from app.pipeline.context import StageContext
from app.pipeline.errors import StageError
from app.pipeline.stages.extract_audio import AUDIO_NAME

log = logging.getLogger(__name__)

WORD_BATCH = 5000


def create_engine(settings: Settings) -> TranscriptionEngine:
    """Seam for tests: the real engine needs faster-whisper, which only the GPU image has."""
    return FasterWhisperEngine(settings)


def persist_transcript(session: Session, source_id: UUID, segments: list[Segment]) -> None:
    """Replace the source's transcript in the caller's transaction (idempotent re-runs)."""
    session.execute(delete(TranscriptSegment).where(TranscriptSegment.source_id == source_id))
    segment_rows: list[dict[str, Any]] = []
    word_rows: list[dict[str, Any]] = []
    for seg in segments:
        seg_id = uuid4()
        segment_rows.append(
            {
                "id": seg_id,
                "source_id": source_id,
                "idx": seg.idx,
                "start_s": seg.start_s,
                "end_s": seg.end_s,
                "text": seg.text,
                "speaker": None,
                "avg_logprob": seg.avg_logprob,
                "no_speech_prob": seg.no_speech_prob,
            }
        )
        word_rows.extend(
            {
                "segment_id": seg_id,
                "source_id": source_id,
                "idx": w.idx,
                "start_s": w.start_s,
                "end_s": w.end_s,
                "text": w.text,
                "prob": w.prob,
            }
            for w in seg.words
        )
    if segment_rows:
        session.execute(insert(TranscriptSegment), segment_rows)
    for start in range(0, len(word_rows), WORD_BATCH):
        session.execute(insert(TranscriptWord), word_rows[start : start + WORD_BATCH])


def run(ctx: StageContext) -> dict[str, Any]:
    source = ctx.load_source()
    audio = ctx.storage.source_dir(ctx.source_id) / AUDIO_NAME
    if not audio.is_file():
        raise StageError(
            "the extracted audio is missing",
            "Retry the Extract audio stage first, then retry this one.",
            retryable=False,
        )
    settings = ctx.settings
    engine = create_engine(settings)
    choice = engine.resolve()
    if choice.device == "cuda":
        unloaded = OllamaClient(settings.ollama_url).unload_all()  # FR-HLT-13, best effort
        if unloaded:
            log.info("asked Ollama to unload %s before loading Whisper", ", ".join(unloaded))

    try:
        output = engine.transcribe(audio)
    except StageError:
        raise
    except Exception as exc:
        raise _engine_error(exc, choice.device) from exc

    try:
        check_language(
            output.language,
            output.language_probability,
            require_english=settings.require_english,
            threshold=settings.language_reject_probability,
        )
    except LanguageError as exc:
        raise StageError(
            f"the audio was detected as {exc.language} (p={exc.probability:.2f}). "
            "ClipForge only supports English sources",
            "Delete this source, or disable CLIPFORGE_REQUIRE_ENGLISH to process it anyway.",
            retryable=False,
        ) from exc

    duration = source.duration_s or output.duration_s
    throttle = ProgressThrottle(min_interval_s=1.0, min_delta=0.01)
    raw: list[RawSegment] = []
    try:
        for segment in output.segments:
            raw.append(segment)
            if duration and duration > 0:
                fraction = segment.end_s / duration
                if throttle.should_report(fraction):
                    ctx.report_progress(min(fraction, 0.99))
    except Exception as exc:
        raise _engine_error(exc, choice.device) from exc

    segments = normalize_segments(raw, duration)
    persist_transcript(ctx.session, ctx.source_id, segments)
    source.language = output.language
    source.transcript_model = f"{choice.model} ({choice.device})"
    word_count = sum(len(s.words) for s in segments)
    return {
        "language": output.language,
        "language_probability": round(output.language_probability, 4),
        "model": choice.model,
        "device": choice.device,
        "compute_type": choice.compute_type,
        "segments": len(segments),
        "words": word_count,
    }


def _engine_error(exc: Exception, device: str) -> StageError:
    text = str(exc) or exc.__class__.__name__
    lowered = text.lower()
    if "out of memory" in lowered:
        return StageError(
            "the GPU ran out of memory",
            "Close other GPU programs (Ollama unloads itself) and retry the stage, or set "
            "CLIPFORGE_WHISPER_DEVICE=cpu.",
        )
    if isinstance(exc, ModuleNotFoundError | ImportError):
        return StageError(
            f"the transcription library is not available in this worker ({text})",
            "Run the gpu queue from the worker-gpu image (it includes faster-whisper).",
            retryable=False,
        )
    if "libcudnn" in lowered or "libcublas" in lowered or "cuda" in lowered:
        return StageError(
            f"Whisper could not use the GPU ({text})",
            "Check the NVIDIA runtime is available to the worker-gpu container, or set "
            "CLIPFORGE_WHISPER_DEVICE=cpu.",
            retryable=False,
        )
    return StageError(
        f"Whisper failed on {device} ({text})",
        "Check the worker-gpu logs (the first run downloads the model, so it needs internet), "
        "then retry the stage.",
    )
