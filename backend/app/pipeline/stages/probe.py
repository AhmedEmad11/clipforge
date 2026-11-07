"""Probe stage (FR-SRC-04): ffprobe the media file and store its metadata."""

from typing import Any

from app.adapters.video.ffmpeg import MediaToolError, run_ffprobe
from app.core.probe import ProbeError, parse_probe_output
from app.pipeline.context import StageContext
from app.pipeline.errors import StageError


def run(ctx: StageContext) -> dict[str, Any]:
    source = ctx.load_source()
    if not source.file_path:
        raise StageError(
            "the source has no media file yet",
            "Wait for the upload or download to finish, or delete this source and add it again.",
            retryable=False,
        )
    path = ctx.storage.resolve(source.file_path)
    if not path.is_file():
        raise StageError(
            "the media file is missing on disk",
            "Delete this source and add it again.",
            retryable=False,
        )
    try:
        data = run_ffprobe(path)
    except MediaToolError as exc:
        message = str(exc)
        if "not installed" in message:
            raise StageError(
                message, "Check the worker image includes ffmpeg, then retry the stage."
            ) from exc
        raise StageError(
            message,
            "Check the file is a valid, complete video and retry, or delete this source.",
            retryable="timed out" in message,
        ) from exc
    try:
        result = parse_probe_output(data)
    except ProbeError as exc:
        raise StageError(
            str(exc),
            "Check the file is a valid video and retry, or delete this source.",
            retryable=False,
        ) from exc

    source.duration_s = result.duration_s
    source.width = result.width
    source.height = result.height
    source.fps = result.fps
    source.video_codec = result.video_codec
    source.audio_codec = result.audio_codec
    source.size_bytes = path.stat().st_size
    return {
        "duration_s": result.duration_s,
        "width": result.width,
        "height": result.height,
        "fps": result.fps,
        "video_codec": result.video_codec,
        "audio_codec": result.audio_codec,
    }
