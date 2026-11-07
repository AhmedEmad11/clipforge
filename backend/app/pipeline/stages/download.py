"""Download stage (FR-SRC-02): fetch a URL with yt-dlp into the source directory."""

import contextlib
import os
import shutil
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlsplit

import yt_dlp

from app.adapters.network import validate_public_url
from app.core.progress import ProgressThrottle
from app.core.urls import UrlError, normalize_source_url
from app.pipeline.context import StageContext
from app.pipeline.errors import StageError

# Prefer a merged mp4 at most 1080p; fall back progressively. Merging needs ffmpeg (worker has it).
FORMAT_SELECTOR = (
    "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080][ext=mp4]/"
    "bv*[height<=1080]+ba/b[height<=1080]/b"
)
ALLOWED_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm")
_PERMANENT_MARKERS = (
    "unsupported url",
    "http error 400",
    "http error 401",
    "http error 403",
    "http error 404",
    "http error 410",
    "private video",
    "video unavailable",
    "this video is not available",
    "no video formats",
)


class _TooLargeError(Exception):
    pass


def _fraction(info: dict[str, Any]) -> float | None:
    done = info.get("downloaded_bytes")
    total = info.get("total_bytes") or info.get("total_bytes_estimate")
    if isinstance(done, int | float) and isinstance(total, int | float) and total > 0:
        return min(1.0, float(done) / float(total))
    return None


def _translate(exc: Exception) -> StageError:
    text = str(exc)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    detail = lines[-1] if lines else exc.__class__.__name__
    lowered = text.lower()
    if "sign in" in lowered or "javascript" in lowered or "js runtime" in lowered:
        return StageError(
            f"the site refused the download ({detail})",
            "YouTube may need a newer yt-dlp or a JavaScript runtime in the worker image. "
            "Download the video yourself and upload the file instead.",
            retryable=False,
        )
    permanent = any(marker in lowered for marker in _PERMANENT_MARKERS)
    return StageError(
        f"the download failed ({detail})",
        "Check the link is public and still available, then retry the stage."
        if not permanent
        else "Check the link is public and points to a video, or upload the file instead.",
        retryable=not permanent,
    )


def _filename_from_url(url: str, fallback_ext: str) -> str:
    name = Path(unquote(urlsplit(url).path)).name
    return name or f"download{fallback_ext}"


def run(ctx: StageContext) -> dict[str, Any]:
    source = ctx.load_source()
    if not source.url:
        raise StageError(
            "the source has no URL", "Delete this source and add it again.", retryable=False
        )
    settings = ctx.settings
    try:
        url = normalize_source_url(
            validate_public_url(source.url, allow_private=settings.allow_private_urls)
        )
    except UrlError as exc:
        raise StageError(
            f"the URL was rejected ({exc})",
            "Use a public http(s) link, or upload the file instead.",
            retryable=False,
        ) from exc

    final_dir = ctx.storage.ensure_source_dir(ctx.source_id)
    work_dir = final_dir / "download.tmp"
    shutil.rmtree(work_dir, ignore_errors=True)  # idempotent: always start from a clean workdir
    work_dir.mkdir(parents=True)

    throttle = ProgressThrottle(min_interval_s=1.0, min_delta=0.01)
    max_bytes = settings.max_source_bytes

    def hook(info: dict[str, Any]) -> None:
        done = info.get("downloaded_bytes")
        total = info.get("total_bytes") or info.get("total_bytes_estimate")
        if isinstance(done, int | float) and done > max_bytes:
            raise _TooLargeError
        if isinstance(total, int | float) and total > max_bytes:
            raise _TooLargeError
        fraction = _fraction(info)
        if fraction is not None and throttle.should_report(fraction):
            ctx.report_progress(fraction)

    options: dict[str, Any] = {
        "outtmpl": str(work_dir / "media.%(ext)s"),
        "format": FORMAT_SELECTOR,
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,
        "retries": 3,
        "progress_hooks": [hook],
    }
    try:
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=True)
    except _TooLargeError as exc:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise _too_large(max_bytes) from exc
    except yt_dlp.utils.DownloadError as exc:
        shutil.rmtree(work_dir, ignore_errors=True)
        if isinstance(exc.exc_info, tuple) and exc.exc_info[0] is _TooLargeError:
            raise _too_large(max_bytes) from exc
        raise _translate(exc) from exc
    except Exception as exc:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise _translate(exc) from exc

    files = sorted(p for p in work_dir.iterdir() if p.is_file() and p.suffix != ".part")
    if not files:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise StageError(
            "the download finished but produced no file (it may exceed the size limit)",
            "Check the link points to a video, or upload the file instead.",
            retryable=False,
        )
    downloaded = max(files, key=lambda p: p.stat().st_size)
    size = downloaded.stat().st_size
    if size > max_bytes:
        shutil.rmtree(work_dir, ignore_errors=True)
        raise _too_large(max_bytes)
    ext = downloaded.suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        ext = ".mp4"

    destination = ctx.storage.original_path(ctx.source_id, ext)
    for old in final_dir.glob("original.*"):
        if old != destination:
            with contextlib.suppress(OSError):
                old.unlink()
    os.replace(downloaded, destination)
    shutil.rmtree(work_dir, ignore_errors=True)

    title = info.get("title") if isinstance(info, dict) else None
    filename = f"{title}{ext}" if isinstance(title, str) and title else _filename_from_url(url, ext)
    source.file_path = ctx.storage.relative(destination)
    source.size_bytes = size
    source.original_filename = filename
    return {"file_path": source.file_path, "size_bytes": size, "original_filename": filename}


def _too_large(max_bytes: int) -> StageError:
    return StageError(
        f"the file is larger than the {max_bytes} byte limit",
        "Pick a smaller or lower-quality video, or raise CLIPFORGE_MAX_SOURCE_BYTES.",
        retryable=False,
    )
