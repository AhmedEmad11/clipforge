"""Single wrapper around the ffmpeg CLI. Always argument lists, never shell strings."""

import json
import subprocess
from pathlib import Path
from typing import Any


def build_version_args() -> list[str]:
    return ["ffmpeg", "-hide_banner", "-version"]


def ffmpeg_version() -> str | None:
    """Return the first line of `ffmpeg -version`, or None if ffmpeg is unavailable."""
    try:
        result = subprocess.run(  # noqa: S603
            build_version_args(), capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = result.stdout.splitlines()
    return lines[0] if lines else None


class MediaToolError(RuntimeError):
    """ffmpeg/ffprobe is missing, failed, or produced unusable output."""


def build_ffprobe_args(path: str | Path) -> list[str]:
    return [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]


def run_ffprobe(path: str | Path, timeout: float = 120) -> dict[str, Any]:
    """Run ffprobe and return its parsed JSON document."""
    try:
        result = subprocess.run(  # noqa: S603
            build_ffprobe_args(path), capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        raise MediaToolError("ffprobe is not installed on this worker") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError(f"ffprobe timed out after {timeout:.0f}s") from exc
    if result.returncode != 0:
        detail = (result.stderr.strip().splitlines() or ["unknown error"])[-1]
        # ffprobe prefixes errors with the container path, which means nothing to the owner.
        detail = detail.replace(f"{path}: ", "").replace(str(path), "the file")
        raise MediaToolError(f"ffprobe could not read the file: {detail}")
    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MediaToolError("ffprobe returned invalid JSON") from exc
    if not isinstance(data, dict):
        raise MediaToolError("ffprobe returned an unexpected document")
    return data
