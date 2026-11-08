"""Extract-audio stage (FR-TRN-01): 16 kHz mono WAV for Whisper at sources/{id}/audio.wav."""

import contextlib
from pathlib import Path
from typing import Any

from app.adapters.video.ffmpeg import MediaToolError, run_extract_audio
from app.core.progress import ProgressThrottle
from app.pipeline.context import StageContext
from app.pipeline.errors import StageError

AUDIO_NAME = "audio.wav"


def run(ctx: StageContext) -> dict[str, Any]:
    source = ctx.load_source()
    if not source.file_path:
        raise StageError(
            "the source has no media file yet",
            "Wait for the upload or download to finish, or delete this source and add it again.",
            retryable=False,
        )
    if not source.audio_codec:
        raise StageError(
            "the video has no audio stream",
            "ClipForge needs speech to find highlights. Delete this source and add a video "
            "with audio.",
            retryable=False,
        )
    media = ctx.storage.resolve(source.file_path)
    if not media.is_file():
        raise StageError(
            "the media file is missing on disk",
            "Delete this source and add it again.",
            retryable=False,
        )

    directory = ctx.storage.ensure_source_dir(ctx.source_id)
    destination = directory / AUDIO_NAME
    temp = directory / "audio.tmp.wav"
    throttle = ProgressThrottle(min_interval_s=1.0, min_delta=0.01)

    def on_progress(fraction: float) -> None:
        if throttle.should_report(fraction):
            ctx.report_progress(fraction)

    try:
        run_extract_audio(
            media,
            temp,
            duration_s=source.duration_s,
            on_progress=on_progress,
            timeout=ctx.settings.extract_audio_timeout_s,
        )
    except MediaToolError as exc:
        with contextlib.suppress(OSError):
            temp.unlink()
        message = str(exc)
        if "not installed" in message:
            raise StageError(
                message, "Check the worker image includes ffmpeg, then retry the stage."
            ) from exc
        raise StageError(
            message,
            "Check the file is a valid video with an audio track and retry, or delete this source.",
            retryable="timed out" in message,
        ) from exc
    ctx.storage.atomic_move(temp, destination)
    size = destination.stat().st_size
    return {"audio_path": ctx.storage.relative(destination), "size_bytes": size}


def ensure_audio(ctx: StageContext) -> Path:
    """The extracted WAV, re-created when cleanup removed it (NFR-R3). Extraction is
    idempotent and writes atomically, so running it inside Transcribe or Analyze audio is safe."""
    path = ctx.storage.source_dir(ctx.source_id) / AUDIO_NAME
    if not path.is_file():
        run(ctx)
    return path
