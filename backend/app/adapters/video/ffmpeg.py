"""Single wrapper around the ffmpeg CLI. Always argument lists, never shell strings."""

import contextlib
import json
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

_PROGRESS_KV = re.compile(r"^[a-z_0-9]+=")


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


def build_extract_audio_args(src: str | Path, dst: str | Path) -> list[str]:
    """16 kHz mono 16-bit PCM WAV (FR-TRN-01). `-f wav` lets dst carry a temp name."""
    return [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-y",
        "-v",
        "error",
        "-i",
        str(src),
        "-map",
        "0:a:0",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        "-f",
        "wav",
        "-progress",
        "pipe:1",
        "-nostats",
        str(dst),
    ]


def parse_progress_line(line: str, duration_s: float | None) -> float | None:
    """Fraction done from an `out_time_us=` line of `-progress` output, else None."""
    key, _, value = line.strip().partition("=")
    if key not in ("out_time_us", "out_time_ms") or not duration_s or duration_s <= 0:
        return None
    try:
        # ffmpeg reports both keys in microseconds despite the name of out_time_ms.
        seconds = int(value) / 1_000_000
    except ValueError:
        return None
    return min(1.0, max(0.0, seconds / duration_s))


def run_ffmpeg_progress(
    args: list[str],
    *,
    duration_s: float | None = None,
    on_progress: Callable[[float], None] | None = None,
    timeout: float = 3600,
    cwd: str | Path | None = None,
) -> str | None:
    """Run ffmpeg (args must include `-progress pipe:1`), reporting the fraction done.

    Returns None on success, else the last error line ffmpeg printed. Raises MediaToolError
    when ffmpeg is missing or the timeout passes (the process is killed first)."""
    try:
        proc = subprocess.Popen(  # noqa: S603
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=cwd,
        )
    except OSError as exc:  # FileNotFoundError, or PermissionError when PATH has a bad entry
        raise MediaToolError("ffmpeg is not installed on this worker") from exc
    deadline = time.monotonic() + timeout
    errors: list[str] = []
    assert proc.stdout is not None  # noqa: S101 - PIPE was requested above
    try:
        for line in proc.stdout:
            if time.monotonic() > deadline:
                proc.kill()
                raise MediaToolError(f"ffmpeg timed out after {timeout:.0f}s")
            fraction = parse_progress_line(line, duration_s)
            if fraction is not None:
                if on_progress:
                    on_progress(fraction)
            elif line.strip() and not _PROGRESS_KV.match(line):
                errors.append(line.strip())
        returncode = proc.wait(timeout=30)
    except BaseException:
        with contextlib.suppress(OSError):
            proc.kill()
        proc.wait()
        raise
    if returncode != 0:
        return (errors or ["unknown error"])[-1]
    return None


def run_extract_audio(
    src: str | Path,
    dst: str | Path,
    *,
    duration_s: float | None = None,
    on_progress: Callable[[float], None] | None = None,
    timeout: float = 3600,
) -> None:
    """Extract the first audio stream to `dst`. Raises MediaToolError on any failure."""
    detail = run_ffmpeg_progress(
        build_extract_audio_args(src, dst),
        duration_s=duration_s,
        on_progress=on_progress,
        timeout=timeout,
    )
    if detail is not None:
        raise MediaToolError(
            f"ffmpeg could not extract the audio: {detail.replace(str(src), 'the file')}"
        )


def build_loudness_args(src: str | Path) -> list[str]:
    """Per-second RMS level (dBFS) printed to stdout (FR-HLT-04). `asetnsamples` cuts the audio
    into exactly one-second frames at 16 kHz and `astats reset=1` measures each frame alone."""
    return [
        "ffmpeg",
        "-hide_banner",
        "-nostdin",
        "-v",
        "error",
        "-i",
        str(src),
        "-vn",
        "-af",
        "asetnsamples=n=16000:p=0,astats=metadata=1:reset=1,"
        "ametadata=mode=print:key=lavfi.astats.Overall.RMS_level:file=-",
        "-f",
        "null",
        "-",
    ]


def run_loudness_analysis(src: str | Path, *, timeout: float = 3600) -> list[float]:
    """Return the per-second RMS series of a 16 kHz audio file. Raises MediaToolError."""
    from app.core.loudness import parse_rms_series

    try:
        result = subprocess.run(  # noqa: S603
            build_loudness_args(src), capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        raise MediaToolError("ffmpeg is not installed on this worker") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError(f"ffmpeg timed out after {timeout:.0f}s") from exc
    if result.returncode != 0:
        detail = (result.stderr.strip().splitlines() or ["unknown error"])[-1]
        raise MediaToolError(
            f"ffmpeg could not measure the loudness: {detail.replace(str(src), 'the file')}"
        )
    return parse_rms_series(result.stdout)
