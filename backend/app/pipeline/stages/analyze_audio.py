"""Analyze-audio stage (FR-HLT-04): per-second loudness, stored as signals.json (ADR 0007)."""

from typing import Any

from app.adapters.video.ffmpeg import MediaToolError, run_loudness_analysis
from app.pipeline.context import StageContext
from app.pipeline.errors import StageError
from app.pipeline.highlights import write_signals
from app.pipeline.stages.extract_audio import AUDIO_NAME


def run(ctx: StageContext) -> dict[str, Any]:
    ctx.load_source()
    audio = ctx.storage.source_dir(ctx.source_id) / AUDIO_NAME
    if not audio.is_file():
        raise StageError(
            "the extracted audio is missing",
            "Retry the Extract audio stage first, then retry this one.",
            retryable=False,
        )
    try:
        series = run_loudness_analysis(audio, timeout=ctx.settings.analyze_audio_timeout_s)
    except MediaToolError as exc:
        message = str(exc)
        if "not installed" in message:
            raise StageError(
                message, "Check the worker image includes ffmpeg, then retry the stage."
            ) from exc
        raise StageError(
            message,
            "Retry the stage. If it keeps failing, retry Extract audio first.",
            retryable="timed out" in message or "could not measure" in message,
        ) from exc
    write_signals(ctx.storage, ctx.source_id, series)
    return {
        "seconds": len(series),
        "max_rms_db": round(max(series), 2) if series else None,
        "mean_rms_db": round(sum(series) / len(series), 2) if series else None,
    }
