"""Clips: listing, re-cut, retry, version deletion, media files (FR-RND-09/10)."""

import contextlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core.captions import PRESETS
from app.core.render_plan import (
    LAYOUT_INFO,
    Layout,
    RenderStatus,
    VersionView,
    pick_current,
)
from app.core.review import MIN_CLIP_S, output_state, round_time
from app.models.campaign import Campaign
from app.models.candidate import Candidate
from app.models.clip import Clip, ClipVersion
from app.models.post_link import PostLink
from app.models.source import Source
from app.pipeline.clips import create_version, enqueue_render
from app.pipeline.output import sync_output
from app.schemas.campaigns import RuleChecksOut, WatermarkSnapshot
from app.schemas.clips import (
    CaptionStyleOption,
    ClipDetail,
    ClipOut,
    ClipVersionOut,
    LayoutOption,
    PostLinkOut,
    RecutRequest,
    RenderOptions,
    RenderWarning,
)
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

MEDIA_TOLERANCE_S = 0.05


def version_out(v: ClipVersion) -> ClipVersionOut:
    done = v.render_status == RenderStatus.DONE and v.output_path is not None
    return ClipVersionOut(
        id=v.id,
        clip_id=v.clip_id,
        version=v.version,
        start_s=v.start_s,
        end_s=v.end_s,
        layout=v.layout,
        caption_style=v.caption_style,
        hook_text=v.hook_text,
        caption_overrides=v.caption_overrides,
        thumbnail_time_s=v.thumbnail_time_s,
        render_status=v.render_status,
        progress=v.progress,
        attempts=v.attempts,
        error=v.error,
        width=v.width,
        height=v.height,
        fps=v.fps,
        duration_s=v.duration_s,
        warnings=[RenderWarning.model_validate(w) for w in (v.warnings or [])],
        render_seconds=v.render_seconds,
        created_at=v.created_at,
        finished_at=v.finished_at,
        video_url=f"/api/clip-versions/{v.id}/video" if done else None,
        thumbnail_url=f"/api/clip-versions/{v.id}/thumbnail" if done and v.thumbnail_path else None,
        watermark=WatermarkSnapshot.model_validate(v.watermark) if v.watermark else None,
        rule_results=RuleChecksOut.model_validate(v.rule_results) if v.rule_results else None,
        manual_checks={k: bool(x) for k, x in (v.manual_checks or {}).items()},
        rules_override_reason=v.rules_override_reason,
    )


def post_link_out(link: PostLink) -> PostLinkOut:
    return PostLinkOut(
        id=link.id,
        clip_id=link.clip_id,
        platform=link.platform,
        url=link.url,
        posted_at=link.posted_at,
        created_at=link.created_at,
    )


def clip_fields(clip: Clip, cand: Candidate | None) -> dict[str, Any]:
    """Fields shared by every clip response (the caller adds version info)."""
    return {
        "id": clip.id,
        "source_id": clip.source_id,
        "candidate_id": clip.candidate_id,
        "origin": clip.origin,
        "status": clip.status,
        "notes": clip.notes,
        "reject_reason": clip.reject_reason,
        "created_at": clip.created_at,
        "title": clip.title or (cand.title if cand else None),
        "score": cand.score if cand else None,
        "rank": cand.rank if cand else None,
        "output_path": clip.output_path,
        "output_state": output_state(clip.status, clip.output_path),
    }


def current_version(clip: Clip) -> ClipVersion | None:
    picked = pick_current([VersionView(v.version, v.render_status) for v in clip.versions])
    return next((v for v in clip.versions if picked and v.version == picked.version), None)


@dataclass
class ClipService:
    session: Session
    settings: Settings
    storage: StorageBackend

    def _clip(self, clip_id: UUID) -> Clip:
        clip = self.session.scalars(
            select(Clip).where(Clip.id == clip_id).options(selectinload(Clip.versions))
        ).one_or_none()
        if clip is None:
            raise NotFoundError("Clip not found. It may have been deleted; reload the page.")
        return clip

    def _version(self, version_id: UUID) -> ClipVersion:
        version = self.session.get(ClipVersion, version_id)
        if version is None:
            raise NotFoundError(
                "Clip version not found. It may have been deleted; reload the clip."
            )
        return version

    def _out(self, clip: Clip, cand: Candidate | None) -> dict[str, Any]:
        cur = current_version(clip)
        return {
            **clip_fields(clip, cand),
            "version_count": len(clip.versions),
            "current_version": version_out(cur) if cur else None,
        }

    def _candidate(self, clip: Clip) -> Candidate | None:
        return self.session.get(Candidate, clip.candidate_id) if clip.candidate_id else None

    def list_clips(self, source_id: UUID) -> list[ClipOut]:
        if self.session.get(Source, source_id) is None:
            raise NotFoundError("Source not found. It may have been deleted; reload the list.")
        clips = list(
            self.session.scalars(
                select(Clip).where(Clip.source_id == source_id).options(selectinload(Clip.versions))
            )
        )
        cands = {
            c.id: c
            for c in self.session.scalars(select(Candidate).where(Candidate.source_id == source_id))
        }
        rows = [
            (clip, cands.get(clip.candidate_id) if clip.candidate_id else None) for clip in clips
        ]
        # Ranked clips first (best rank first), then clips whose candidate is gone, oldest first.
        rows.sort(
            key=lambda r: (
                r[1] is None or r[1].rank is None,
                r[1].rank if r[1] and r[1].rank is not None else 0,
                r[0].created_at,
            )
        )
        return [ClipOut(**self._out(clip, cand)) for clip, cand in rows]

    def get_clip(self, clip_id: UUID, *, output_error: str | None = None) -> ClipDetail:
        clip = self._clip(clip_id)
        links = self.session.scalars(
            select(PostLink).where(PostLink.clip_id == clip_id).order_by(PostLink.posted_at)
        )
        source = self.session.get(Source, clip.source_id)
        campaign = (
            self.session.get(Campaign, source.campaign_id)
            if source and source.campaign_id
            else None
        )
        return ClipDetail(
            **self._out(clip, self._candidate(clip)),
            campaign_id=campaign.id if campaign else None,
            campaign_name=campaign.name if campaign else None,
            versions=[version_out(v) for v in sorted(clip.versions, key=lambda v: -v.version)],
            post_links=[post_link_out(link) for link in links],
            output_error=output_error,
        )

    def recut(self, clip_id: UUID, req: RecutRequest) -> ClipVersionOut:
        clip = self._clip(clip_id)
        source = self.session.get(Source, clip.source_id)
        if source is None:
            raise NotFoundError("Source not found. It may have been deleted; reload the list.")
        base = max(clip.versions, key=lambda v: v.version, default=None)
        if base is None:  # cannot happen: a clip is created with version 1
            raise ConflictError(
                "This clip has no versions to copy settings from. "
                "Add a manual clip from the transcript instead."
            )
        sent = req.model_fields_set
        # Times are kept to the millisecond. The UI steps by 0.1 s or one word; word edges are
        # not multiples of 0.1 s, so no coarser grid is enforced (ADR 0009).
        start_s = round_time(req.start_s if req.start_s is not None else base.start_s)
        end_s = round_time(req.end_s if req.end_s is not None else base.end_s)
        if end_s <= start_s:
            raise InvalidRequestError(
                "The end time must be after the start time. Pick a later end time."
            )
        if end_s - start_s < MIN_CLIP_S:
            raise InvalidRequestError(
                f"A clip must be at least {MIN_CLIP_S:g} second long. Make the range longer."
            )
        if source.duration_s is not None and end_s > source.duration_s + MEDIA_TOLERANCE_S:
            raise InvalidRequestError(
                f"The end time is past the end of the video ({source.duration_s:.1f}s). "
                "Choose an earlier end."
            )
        layout = req.layout or base.layout
        style = req.caption_style or base.caption_style
        if style not in PRESETS:
            raise InvalidRequestError(
                f"Unknown caption style '{style}'. Choose one of: {', '.join(PRESETS)}."
            )
        duration = end_s - start_s
        thumb = req.thumbnail_time_s if "thumbnail_time_s" in sent else base.thumbnail_time_s
        if thumb is not None and thumb > duration:
            raise InvalidRequestError(
                "The thumbnail time is outside the clip. "
                "Choose a time between 0 and the clip length."
            )
        hook = req.hook_text if req.hook_text is not None else base.hook_text
        overrides: dict[str, Any] | None = base.caption_overrides
        if req.caption_overrides is not None:
            overrides = req.caption_overrides.model_dump(exclude_none=True) or None
        version = create_version(
            self.session,
            clip,
            self.settings,
            start_s=start_s,
            end_s=end_s,
            layout=layout,
            caption_style=style,
            hook_text=hook,
            caption_overrides=overrides,
            thumbnail_time_s=thumb,
        )
        enqueue_render(self.session, version)
        return version_out(version)

    def retry(self, version_id: UUID) -> ClipVersionOut:
        version = self._version(version_id)
        if version.render_status != RenderStatus.FAILED:
            raise ConflictError(
                "Only a failed render can be retried. Use Re-cut to render this clip again."
            )
        enqueue_render(self.session, version)
        return version_out(version)

    def delete_version(self, version_id: UUID) -> None:
        version = self._version(version_id)
        clip = self._clip(version.clip_id)
        if len(clip.versions) <= 1:
            raise ConflictError(
                "This is the only version of the clip, so it cannot be deleted. "
                "Re-cut the clip first, then delete the old version."
            )
        if version.render_status in (RenderStatus.RUNNING, RenderStatus.QUEUED):
            raise ConflictError("This version is still rendering. Wait for it to finish.")
        paths = [version.output_path, version.thumbnail_path]
        self.session.delete(version)
        self.session.flush()
        self.session.refresh(clip)
        sync_output(self.session, clip, self.settings, self.storage)  # file follows the newest
        self.session.commit()
        for rel in paths:
            if rel:
                with contextlib.suppress(OSError, ValueError):
                    self.storage.resolve(rel).unlink()

    def media_file(self, version_id: UUID, kind: Literal["video", "thumbnail"]) -> tuple[Path, str]:
        version = self._version(version_id)
        rel = version.output_path if kind == "video" else version.thumbnail_path
        if version.render_status != RenderStatus.DONE or not rel:
            raise NotFoundError(
                "This version has not finished rendering. "
                "Wait for the render, or retry it if it failed."
            )
        try:
            path = self.storage.resolve(rel)
        except ValueError as exc:
            raise NotFoundError(
                "The file is missing on disk. Re-cut the clip to render it again."
            ) from exc
        if not path.is_file():
            raise NotFoundError("The file is missing on disk. Re-cut the clip to render it again.")
        return path, "video/mp4" if kind == "video" else "image/jpeg"

    def options(self) -> RenderOptions:
        s = self.settings
        return RenderOptions(
            layouts=[
                LayoutOption(
                    id=layout.value,
                    label=LAYOUT_INFO[layout][0],
                    description=LAYOUT_INFO[layout][1],
                )
                for layout in Layout
            ],
            caption_styles=[
                CaptionStyleOption(
                    id=p.id,
                    label=p.label,
                    font=p.font,
                    size=p.size,
                    uppercase=p.uppercase,
                    primary_colour=p.primary,
                    highlight_colour=p.highlight,
                )
                for p in PRESETS.values()
            ],
            default_layout=s.render_default_layout,
            hook_seconds=s.hook_seconds,
            platform_limits_s=s.platform_limits,
            clip_min_s=s.clip_min_s,
            clip_max_s=s.clip_max_s,
        )
