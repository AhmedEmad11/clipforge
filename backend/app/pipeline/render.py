"""Render runner (FR-RND-01, NFR-R1, NFR-R2): the worker body for one clip version.

Same contract as the stage runner (ADR 0004): claim the row, do the work, then mark it done,
re-queue it with backoff, or mark it failed with a message that says what to do. The renderer
writes to temp names beside the final files; they are renamed into place only after the render
is verified, and the row is marked done only after that, so a crash never leaves a file that is
marked done (NFR-R1).
"""

import contextlib
import logging
import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend, get_storage
from app.config import Settings
from app.core.captions import CaptionWord
from app.core.render_plan import RenderStatus
from app.db import get_session_factory
from app.models.base import utcnow
from app.models.clip import Clip, ClipVersion
from app.models.source import Source
from app.models.transcript import TranscriptWord
from app.pipeline.campaign_checks import evaluate_version
from app.pipeline.clips import RENDER_HINT, dispatch, render_job_id
from app.pipeline.errors import SourceDeletedError, StageError
from app.pipeline.output import sync_after_render
from app.pipeline.render_clip import ProgressFn, RenderJob, RenderOutput, render_clip
from app.pipeline.watermark import resolve_watermark
from app.services.app_settings import effective_settings

log = logging.getLogger(__name__)

Renderer = Callable[[RenderJob, Settings, ProgressFn], RenderOutput]


def _default_renderer(job: RenderJob, settings: Settings, report: ProgressFn) -> RenderOutput:
    return render_clip(job, settings, report)


@dataclass
class RenderDeps:
    session_factory: Callable[[], Session] = field(default_factory=get_session_factory)
    settings: Settings = field(default_factory=effective_settings)
    storage: StorageBackend = field(default_factory=get_storage)
    renderer: Renderer = _default_renderer


def _last_line(exc: BaseException) -> str:
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    return lines[-1] if lines else exc.__class__.__name__


def _make_reporter(deps: RenderDeps, version_id: UUID) -> ProgressFn:
    state = {"value": -1.0, "at": 0.0}

    def report(value: float) -> None:
        value = min(1.0, max(0.0, value))
        now = time.monotonic()
        if value < 1.0 and (value - state["value"] < 0.01 or now - state["at"] < 0.5):
            return
        state["value"], state["at"] = value, now
        with deps.session_factory() as session:
            result = session.execute(
                update(ClipVersion).where(ClipVersion.id == version_id).values(progress=value)
            )
            session.commit()
            if getattr(result, "rowcount", 1) == 0:
                raise SourceDeletedError

    return report


def _load_words(
    session: Session, source_id: UUID, start_s: float, end_s: float
) -> list[CaptionWord]:
    rows = session.scalars(
        select(TranscriptWord)
        .where(
            TranscriptWord.source_id == source_id,
            TranscriptWord.end_s >= start_s,
            TranscriptWord.start_s <= end_s,
        )
        .order_by(TranscriptWord.idx)
    )
    return [CaptionWord(w.idx, w.start_s, w.end_s, w.text) for w in rows]


def _build_job(
    session: Session, deps: RenderDeps, version: ClipVersion, clip: Clip, source: Source
) -> RenderJob:
    if not source.file_path or not source.width or not source.height:
        raise StageError(
            "the source video has not been analysed yet",
            "Wait for the source to finish processing, then retry the render.",
            retryable=False,
        )
    path = deps.storage.resolve(source.file_path)
    if not path.is_file():
        raise StageError(
            "the source video file is missing",
            "Re-add the source video, then re-cut the clip.",
            retryable=False,
        )
    if version.end_s > (source.duration_s or version.end_s) + 0.5:
        raise StageError(
            f"the clip ends at {version.end_s:.1f}s, past the end of the source",
            "Re-cut the clip with an end time inside the video.",
            retryable=False,
        )
    clip_dir = deps.storage.clip_dir(source.id, clip.id)
    stem = f"v{version.version}"
    watermark, notes = resolve_watermark(session, deps.storage, source)
    return RenderJob(
        source_path=path,
        src_w=source.width,
        src_h=source.height,
        src_fps=source.fps,
        has_audio=source.audio_codec is not None,
        start_s=version.start_s,
        end_s=version.end_s,
        layout=version.layout,
        caption_style=version.caption_style,
        hook_text=version.hook_text,
        caption_overrides=version.caption_overrides,
        thumbnail_time_s=version.thumbnail_time_s,
        words=_load_words(session, source.id, version.start_s, version.end_s),
        workdir=clip_dir / f".work-{stem}",
        out_video=clip_dir / f"{stem}.mp4.part",
        out_thumbnail=clip_dir / f"{stem}.jpg.part",
        watermark_path=watermark.path if watermark else None,
        watermark=watermark.overlay if watermark else None,
        watermark_snapshot=watermark.snapshot if watermark else None,
        notes=tuple(notes),
    )


def _discard(job: RenderJob | None) -> None:
    if job is None:
        return
    shutil.rmtree(job.workdir, ignore_errors=True)
    for path in (job.out_video, job.out_thumbnail):
        with contextlib.suppress(OSError):
            path.unlink()


def execute_render(version_id: UUID, deps: RenderDeps | None = None) -> dict[str, Any]:
    """Worker body. Never raises for render failures: they are recorded on the version."""
    deps = deps or RenderDeps()
    job: RenderJob | None = None
    t0 = time.monotonic()
    try:
        with deps.session_factory() as session:
            version = session.get(ClipVersion, version_id)
            if version is None:
                return {"skipped": "clip version was deleted"}
            if version.render_status not in (RenderStatus.QUEUED, RenderStatus.RUNNING):
                return {"skipped": f"render is already {version.render_status}"}
            clip = session.get(Clip, version.clip_id)
            source = session.get(Source, clip.source_id) if clip else None
            if clip is None or source is None:
                return {"skipped": "source was deleted"}
            version.render_status = RenderStatus.RUNNING
            version.attempts += 1
            version.started_at = utcnow()
            version.finished_at = None
            version.progress = 0.0
            version.error = None
            session.commit()
            try:
                job = _build_job(session, deps, version, clip, source)
            except StageError as exc:
                _fail(deps, version_id, exc)
                return {"failed": exc.reason}
            final_video = job.out_video.with_name(f"v{version.version}.mp4")
            final_thumb = job.out_thumbnail.with_name(f"v{version.version}.jpg")

        try:
            output = deps.renderer(job, deps.settings, _make_reporter(deps, version_id))
            for tmp in (job.out_video, job.out_thumbnail):
                if not tmp.is_file() or tmp.stat().st_size == 0:
                    raise StageError(
                        "the render produced no output file", RENDER_HINT, retryable=True
                    )
            deps.storage.atomic_move(job.out_video, final_video)
            deps.storage.atomic_move(job.out_thumbnail, final_thumb)
        except SourceDeletedError:
            _discard(job)
            return {"skipped": "clip version was deleted"}
        except Exception as exc:  # noqa: BLE001 - every failure is recorded on the version
            _discard(job)
            return _handle_failure(deps, version_id, exc)

        with deps.session_factory() as session:
            version = session.get(ClipVersion, version_id)
            if version is None:  # deleted while rendering: drop the files we just made
                for path in (final_video, final_thumb):
                    with contextlib.suppress(OSError):
                        path.unlink()
                return {"skipped": "clip version was deleted"}
            version.render_status = RenderStatus.DONE
            version.progress = 1.0
            version.error = None
            version.output_path = deps.storage.relative(final_video)
            version.thumbnail_path = deps.storage.relative(final_thumb)
            version.width, version.height = output.width, output.height
            version.fps, version.duration_s = output.fps, output.duration_s
            version.thumbnail_time_s = output.thumbnail_time_s
            version.warnings = [*output.warnings, *job.notes]
            version.watermark = job.watermark_snapshot  # what this render used (FR-CMP-07)
            version.render_seconds = round(time.monotonic() - t0, 1)
            version.finished_at = utcnow()
            clip_id = version.clip_id
            _check_rules(session, version, clip_id)
            session.commit()
        shutil.rmtree(job.workdir, ignore_errors=True)
        _refresh_output_copy(deps, clip_id)
        seconds = round(time.monotonic() - t0, 1)
        log.info("rendered %s in %.1fs (loudness %s)", version_id, seconds, output.loudness_mode)
        return {"done": str(version_id), "render_seconds": seconds}
    except SourceDeletedError:
        _discard(job)
        return {"skipped": "clip version was deleted"}


def _check_rules(session: Session, version: ClipVersion, clip_id: UUID) -> None:
    """Run the campaign checks on a finished render (FR-CMP-09). A problem here must not fail the
    render: Keep re-runs the checks."""
    try:
        with session.begin_nested():
            clip = session.get(Clip, clip_id)
            source = session.get(Source, clip.source_id) if clip else None
            if source is not None and source.campaign_id is not None:
                evaluate_version(session, version, source)
    except Exception:  # noqa: BLE001
        log.exception("could not run the campaign checks for %s", version.id)


def _refresh_output_copy(deps: RenderDeps, clip_id: UUID) -> None:
    """A kept clip's file in the output folder follows its newest render (FR-REV-09). A failure
    here must not fail the render: the owner can mark the clip as kept again."""
    try:
        with deps.session_factory() as session:
            sync_after_render(session, clip_id, deps.settings, deps.storage)
    except Exception:  # noqa: BLE001
        log.exception("could not update the output folder for clip %s", clip_id)


def _fail(deps: RenderDeps, version_id: UUID, exc: StageError) -> None:
    with deps.session_factory() as session:
        version = session.get(ClipVersion, version_id)
        if version is None:
            return
        version.render_status = RenderStatus.FAILED
        version.finished_at = utcnow()
        version.error = f"Render failed: {exc.reason}. {exc.hint}"
        session.commit()


def _handle_failure(deps: RenderDeps, version_id: UUID, exc: Exception) -> dict[str, Any]:
    if isinstance(exc, StageError):
        reason, hint, retryable = exc.reason, exc.hint, exc.retryable
    else:
        log.exception("render %s crashed", version_id, exc_info=exc)
        reason, hint, retryable = _last_line(exc), RENDER_HINT, True
    with deps.session_factory() as session:
        version = session.get(ClipVersion, version_id)
        if version is None:
            return {"skipped": "clip version was deleted"}
        if retryable and version.attempts < version.max_attempts:
            delay = int(deps.settings.render_retry_delay_s * deps.settings.retry_backoff_scale)
            version.render_status = RenderStatus.QUEUED
            version.progress = 0.0
            version.error = (
                f"Render failed on attempt {version.attempts} of {version.max_attempts}: "
                f"{reason}. Retrying automatically" + (f" in {delay}s." if delay else ".")
            )
            job_id = render_job_id(version_id, version.attempts + 1)
            version.rq_job_id = job_id
            session.commit()
            try:
                dispatch(version_id, job_id, version_timeout=None, delay_s=delay)
            except Exception as dispatch_exc:  # noqa: BLE001
                log.exception("could not re-queue render %s", version_id)
                version.render_status = RenderStatus.FAILED
                version.finished_at = utcnow()
                version.error = (
                    f"Render failed: {reason}, and the retry could not be queued "
                    f"({_last_line(dispatch_exc)}). Check that Redis is running, then retry."
                )
                session.commit()
            return {"retrying": reason}
        version.render_status = RenderStatus.FAILED
        version.finished_at = utcnow()
        attempts = f" after {version.attempts} attempts" if version.attempts > 1 else ""
        version.error = f"Render failed{attempts}: {reason}. {hint}"
        session.commit()
        return {"failed": reason}


__all__ = ["RenderDeps", "execute_render"]
