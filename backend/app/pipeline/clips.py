"""Clips and versions: creation, numbering and enqueueing (FR-RND-01, FR-RND-09).

DB and queue orchestration around the pure rules in app.core.render_plan. Rendering itself is
in app.pipeline.render.
"""

import logging
from collections.abc import Mapping
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core.campaign_rules import DetectionLimits
from app.core.highlights import overlap_ratio
from app.core.render_plan import (
    RenderStatus,
    length_warning,
    next_version_number,
    platform_warnings,
    rotate_style,
)
from app.models.base import utcnow
from app.models.candidate import Candidate
from app.models.clip import Clip, ClipVersion
from app.pipeline.campaign_checks import campaign_context
from app.queue import QUEUE_RENDER, discard_rq_job, get_queue

log = logging.getLogger(__name__)

WORKER_ENTRYPOINT = "app.workers.render.run_render_job"
RENDER_HINT = (
    "Retry the render. If it keeps failing, re-cut the clip with the Fit with blur layout."
)


def render_job_id(version_id: UUID, attempt: int) -> str:
    return f"render-{version_id}-{attempt}"


def request_warnings(
    duration_s: float, settings: Settings, limits: DetectionLimits | None = None
) -> list[dict[str, Any]]:
    """Platform limits (FR-RND-08) and the usual length range, for a requested clip length. A
    campaign's limits replace the usual ones (FR-CMP-08)."""
    out = platform_warnings(duration_s, settings.platform_limits)
    lim = limits or DetectionLimits(
        settings.clip_min_s, settings.clip_max_s, settings.clip_overrun_s
    )
    # Running into the allowed overrun to finish a sentence is expected, not a warning.
    extra = length_warning(duration_s, lim.min_s, lim.max_s + lim.overrun_s)
    if extra:
        out.append(extra)
    return out


def _campaign_limits(session: Session, clip: Clip, settings: Settings) -> DetectionLimits | None:
    context = campaign_context(session, clip.source_id, settings)
    return context.limits if context else None


def create_version(
    session: Session,
    clip: Clip,
    settings: Settings,
    *,
    start_s: float,
    end_s: float,
    layout: str,
    caption_style: str,
    hook_text: str | None,
    caption_overrides: Mapping[str, Any] | None,
    thumbnail_time_s: float | None,
) -> ClipVersion:
    """Add the next version of `clip` in state `queued` (flushed, not committed, not enqueued).
    The clip row is locked so two simultaneous re-cuts get different numbers."""
    session.execute(select(Clip.id).where(Clip.id == clip.id).with_for_update())
    existing = list(
        session.scalars(select(ClipVersion.version).where(ClipVersion.clip_id == clip.id))
    )
    version = ClipVersion(
        clip_id=clip.id,
        version=next_version_number(existing),
        start_s=start_s,
        end_s=end_s,
        layout=layout,
        caption_style=caption_style,
        hook_text=hook_text,
        caption_overrides=dict(caption_overrides) if caption_overrides else None,
        thumbnail_time_s=thumbnail_time_s,
        render_status=RenderStatus.QUEUED,
        progress=0.0,
        attempts=0,
        max_attempts=settings.render_max_attempts,
        warnings=request_warnings(
            end_s - start_s, settings, _campaign_limits(session, clip, settings)
        ),
    )
    session.add(version)
    session.flush()
    return version


def relink_orphaned_clips(
    session: Session, clips: list[Clip], kept: list[Candidate], settings: Settings
) -> int:
    """Re-attach detected clips whose candidate was replaced by a detection re-run.

    Re-running detection rebuilds candidate rows, so `clips.candidate_id` is set to NULL and the
    clip loses its title and score in the review queue. Each orphaned detected clip is linked to
    the kept candidate its latest version overlaps most (at least the dedup threshold), one clip
    per candidate. The clip's renders are not changed. Returns how many clips were relinked."""
    taken = {c.candidate_id for c in clips if c.candidate_id}
    relinked = 0
    for clip in clips:
        if clip.candidate_id is not None or clip.origin != "detected":
            continue
        latest = max(clip.versions, key=lambda v: v.version, default=None)
        if latest is None:
            continue
        best: Candidate | None = None
        best_ratio = settings.highlight_dedup_threshold
        for cand in kept:
            if cand.id in taken:
                continue
            ratio = overlap_ratio(cand.start_s, cand.end_s, latest.start_s, latest.end_s)
            if ratio >= best_ratio and (best is None or ratio > best_ratio):
                best, best_ratio = cand, ratio
        if best is not None:
            clip.candidate_id = best.id
            taken.add(best.id)
            relinked += 1
    if relinked:
        session.flush()
    return relinked


def create_missing_clips(
    session: Session, source_id: UUID, settings: Settings
) -> list[ClipVersion]:
    """Give every kept candidate without a clip a clip with version 1 (FR-RND-01).

    Idempotent. A candidate counts as having a clip when a clip points at it, or when the latest
    version of any clip of this source overlaps it by at least the dedup threshold (detection
    re-runs rebuild candidate rows, so ids alone are not enough). Candidates that drop out of the
    kept list keep their clips. Returns the new versions, flushed but not enqueued."""
    kept = list(
        session.scalars(
            select(Candidate)
            .where(Candidate.source_id == source_id, Candidate.kept.is_(True))
            .order_by(Candidate.rank, Candidate.start_s)
        )
    )
    clips = list(session.scalars(select(Clip).where(Clip.source_id == source_id)))
    relink_orphaned_clips(session, clips, kept, settings)
    linked = {c.candidate_id for c in clips if c.candidate_id}
    ranges: list[tuple[float, float]] = []
    for clip in clips:
        latest = max(clip.versions, key=lambda v: v.version, default=None)
        if latest:
            ranges.append((latest.start_s, latest.end_s))
    created: list[ClipVersion] = []
    for position, cand in enumerate(kept):
        if cand.id in linked:
            continue
        if any(
            overlap_ratio(cand.start_s, cand.end_s, s, e) >= settings.highlight_dedup_threshold
            for s, e in ranges
        ):
            continue
        clip = Clip(source_id=source_id, candidate_id=cand.id, status="to_review")
        session.add(clip)
        session.flush()
        created.append(
            create_version(
                session,
                clip,
                settings,
                start_s=cand.start_s,
                end_s=cand.end_s,
                layout=settings.render_default_layout,
                caption_style=rotate_style(
                    str(source_id), position, settings.caption_styles_enabled
                ),
                # The big top text names the clip's subject (its title), not its first
                # sentence (owner feedback 2026-11-08). Fall back to the hook if untitled.
                hook_text=cand.title or cand.hook,
                caption_overrides=None,
                thumbnail_time_s=None,
            )
        )
        ranges.append((cand.start_s, cand.end_s))
    return created


def enqueue_render(session: Session, version: ClipVersion, *, delay_s: int = 0) -> None:
    """Mark the version `queued` with a fresh attempt budget and put its job on the render queue.
    Commits. If the queue is unreachable the version is marked failed with a message."""
    attempt = 1
    job_id = render_job_id(version.id, attempt)
    version.render_status = RenderStatus.QUEUED
    version.attempts = 0
    version.progress = 0.0
    version.error = None
    version.finished_at = None
    version.rq_job_id = job_id
    session.commit()
    try:
        dispatch(version.id, job_id, version_timeout=None, delay_s=delay_s)
    except Exception as exc:  # noqa: BLE001 - e.g. Redis down; surface it on the version
        log.exception("could not enqueue render %s", version.id)
        detail = str(exc).splitlines()[-1] if str(exc).strip() else exc.__class__.__name__
        version.render_status = RenderStatus.FAILED
        version.finished_at = utcnow()
        version.error = (
            f"The render could not be queued: {detail}. "
            "Check that Redis is running, then retry the render."
        )
        session.commit()


def dispatch(
    version_id: UUID, job_id: str, *, version_timeout: int | None, delay_s: int = 0
) -> None:
    from app.config import get_settings

    timeout = version_timeout or get_settings().render_timeout_s
    discard_rq_job(job_id)
    queue = get_queue(QUEUE_RENDER)
    kwargs: dict[str, Any] = {
        "job_id": job_id,
        "job_timeout": timeout,
        "result_ttl": 3600,
        "failure_ttl": 7 * 86400,
    }
    if delay_s > 0:
        queue.enqueue_in(timedelta(seconds=delay_s), WORKER_ENTRYPOINT, str(version_id), **kwargs)
    else:
        queue.enqueue(WORKER_ENTRYPOINT, str(version_id), **kwargs)
