"""Review queue, keep/reject, trimming context, manual clips and downloads (FR-REV-01..09)."""

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import ScalarSelect, case, func, select
from sqlalchemy.orm import Session, aliased

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core.captions import PRESETS
from app.core.render_plan import ClipStatus, RenderStatus, rotate_style
from app.core.review import (
    MIN_CLIP_S,
    apply_status,
    output_filename,
    parse_clip_number,
    round_time,
    sanitize_filename,
    snap_selection_to_words,
    snap_word_range,
    source_display_name,
    title_from_text,
    unique_names,
)
from app.models.campaign import Campaign
from app.models.candidate import Candidate
from app.models.clip import Clip, ClipVersion
from app.models.post_link import PostLink
from app.models.source import Source
from app.models.transcript import TranscriptWord
from app.pipeline.clips import create_version, enqueue_render
from app.pipeline.output import sync_output
from app.schemas.clips import ClipDetail, RenderStatusT
from app.schemas.review import (
    ClipContext,
    ClipPage,
    ClipPatch,
    ContextWord,
    ManualClipRequest,
    QueueClip,
)
from app.services.campaign_checks import CampaignCheckService
from app.services.clips import ClipService, clip_fields, current_version, version_out
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

SortT = Literal["score", "rank", "newest", "oldest"]
MEDIA_TOLERANCE_S = 0.05


def current_version_id_expr() -> ScalarSelect[Any]:
    """SQL for the version a clip shows: the latest finished one, else the latest (same rule as
    core.render_plan.pick_current). Correlated to `clips`."""
    inner = aliased(ClipVersion)
    return (
        select(inner.id)
        .where(inner.clip_id == Clip.id)
        .order_by(
            case((inner.render_status == RenderStatus.DONE, 0), else_=1), inner.version.desc()
        )
        .limit(1)
        .correlate(Clip)
        .scalar_subquery()
    )


def version_count_expr() -> ScalarSelect[Any]:
    inner = aliased(ClipVersion)
    return (
        select(func.count(inner.id))
        .where(inner.clip_id == Clip.id)
        .correlate(Clip)
        .scalar_subquery()
    )


def link_count_expr() -> ScalarSelect[Any]:
    return (
        select(func.count(PostLink.id))
        .where(PostLink.clip_id == Clip.id)
        .correlate(Clip)
        .scalar_subquery()
    )


@dataclass
class DownloadItem:
    path: Path
    arcname: str


@dataclass
class ReviewService:
    session: Session
    settings: Settings
    storage: StorageBackend

    # ---- queue (FR-REV-01, NFR-P3) -----------------------------------------------------------

    def queue(
        self,
        *,
        source_id: UUID | None,
        campaign_id: UUID | None = None,
        statuses: list[str],
        render_states: list[RenderStatusT],
        sort: SortT,
        limit: int | None,
        offset: int,
    ) -> ClipPage:
        limit = min(limit or self.settings.review_page_size, self.settings.review_max_page_size)
        cur_id = current_version_id_expr()
        cv = aliased(ClipVersion)
        conditions = []
        if source_id is not None:
            conditions.append(Clip.source_id == source_id)
        if campaign_id is not None:
            conditions.append(Source.campaign_id == campaign_id)
        if statuses:
            conditions.append(Clip.status.in_(statuses))
        if render_states:
            conditions.append(cv.render_status.in_(render_states))

        stmt = (
            select(
                Clip,
                Candidate,
                Source.original_filename,
                Source.url,
                cv,
                version_count_expr(),
                link_count_expr(),
                Source.campaign_id,
                Campaign.name,
            )
            .join(Source, Source.id == Clip.source_id)
            .outerjoin(Campaign, Campaign.id == Source.campaign_id)
            .outerjoin(Candidate, Candidate.id == Clip.candidate_id)
            .outerjoin(cv, cv.id == cur_id)
            .where(*conditions)
        )
        orders: dict[str, list[Any]] = {
            "score": [Candidate.score.desc().nulls_last(), Clip.created_at.asc()],
            "rank": [Candidate.rank.asc().nulls_last(), Clip.created_at.asc()],
            "newest": [Clip.created_at.desc()],
            "oldest": [Clip.created_at.asc()],
        }
        order = orders[sort]
        rows = self.session.execute(
            stmt.order_by(*order, Clip.id).limit(limit).offset(offset)
        ).all()

        count_stmt = select(func.count(Clip.id)).select_from(Clip)
        if campaign_id is not None:
            count_stmt = count_stmt.join(Source, Source.id == Clip.source_id)
        if render_states:
            count_stmt = count_stmt.outerjoin(cv, cv.id == cur_id)
        count_stmt = count_stmt.where(*conditions)
        total = int(self.session.scalar(count_stmt) or 0)

        items = [
            QueueClip(
                **clip_fields(clip, cand),
                source_name=source_display_name(filename, url),
                hook=cand.hook if cand else None,
                reason=cand.reason if cand else None,
                campaign_id=camp_id,
                campaign_name=camp_name,
                post_link_count=links,
                version_count=versions,
                current_version=version_out(version) if version else None,
            )
            for clip, cand, filename, url, version, versions, links, camp_id, camp_name in rows
        ]
        return ClipPage(items=items, total=total, limit=limit, offset=offset)

    # ---- keep / reject / notes (FR-REV-02, FR-LOG-02, FR-REV-09) -----------------------------

    def patch(self, clip_id: UUID, body: ClipPatch) -> ClipDetail:
        clips = ClipService(self.session, self.settings, self.storage)
        clip = clips._clip(clip_id)  # noqa: SLF001
        sent = body.model_fields_set
        output_error: str | None = None
        if "status" in sent and body.status is not None:
            if body.status == "kept" and clip.status != ClipStatus.KEPT:
                # One guard for the button, the shortcut and the API (FR-CMP-10).
                CampaignCheckService(self.session).guard_keep(clip, body.override_reason)
            change = apply_status(clip.status, body.status, body.reject_reason)
            clip.status = change.status
            clip.reject_reason = change.reject_reason
            output_error = sync_output(self.session, clip, self.settings, self.storage)
        elif "reject_reason" in sent and clip.status == "rejected":
            clip.reject_reason = (body.reject_reason or "").strip() or None
        if "notes" in sent:
            clip.notes = (body.notes or "").strip() or None
        if "title" in sent:
            clip.title = (body.title or "").strip() or None
        self.session.commit()
        return clips.get_clip(clip_id, output_error=output_error)

    # ---- trimming context (FR-REV-03) --------------------------------------------------------

    def context(
        self, clip_id: UUID, *, version_id: UUID | None, margin_s: float | None
    ) -> ClipContext:
        clips = ClipService(self.session, self.settings, self.storage)
        clip = clips._clip(clip_id)  # noqa: SLF001
        if version_id is not None:
            version = next((v for v in clip.versions if v.id == version_id), None)
            if version is None:
                raise NotFoundError(
                    "Clip version not found. It may have been deleted; reload the clip."
                )
        else:
            version = max(clip.versions, key=lambda v: v.version, default=None)
        if version is None:
            raise NotFoundError("This clip has no versions. Cut it again from the source.")
        source = self.session.get(Source, clip.source_id)
        margin = self.settings.context_margin_s if margin_s is None else margin_s
        rows = self.session.scalars(
            select(TranscriptWord)
            .where(
                TranscriptWord.source_id == clip.source_id,
                TranscriptWord.end_s >= version.start_s - margin,
                TranscriptWord.start_s <= version.end_s + margin,
            )
            .order_by(TranscriptWord.idx)
        )
        words = [
            ContextWord(
                idx=w.idx,
                start_s=w.start_s,
                end_s=w.end_s,
                text=w.text,
                in_clip=w.end_s > version.start_s and w.start_s < version.end_s,
            )
            for w in rows
        ]
        return ClipContext(
            clip_id=clip.id,
            version_id=version.id,
            start_s=version.start_s,
            end_s=version.end_s,
            source_duration_s=source.duration_s if source else None,
            words=words,
        )

    # ---- manual clip (FR-REV-07) -------------------------------------------------------------

    def create_manual(self, source_id: UUID, body: ManualClipRequest) -> ClipDetail:
        source = self.session.get(Source, source_id)
        if source is None:
            raise NotFoundError("Source not found. It may have been deleted; reload the list.")
        if not source.file_path or not source.width:
            raise ConflictError(
                "The video has not finished processing, so a clip cannot be cut yet. "
                "Wait for the source to become ready."
            )
        by_words = body.start_word is not None and body.end_word is not None
        by_time = body.start_s is not None and body.end_s is not None
        if by_words == by_time or (
            (body.start_word is None) != (body.end_word is None)
            or (body.start_s is None) != (body.end_s is None)
        ):
            raise InvalidRequestError("Give either start_word and end_word, or start_s and end_s.")
        if by_words:
            assert body.start_word is not None and body.end_word is not None  # noqa: S101
            lo, hi = sorted((body.start_word, body.end_word))
            rows = self.session.execute(
                select(
                    TranscriptWord.idx,
                    TranscriptWord.start_s,
                    TranscriptWord.end_s,
                    TranscriptWord.text,
                )
                .where(
                    TranscriptWord.source_id == source_id,
                    TranscriptWord.idx >= lo,
                    TranscriptWord.idx <= hi,
                )
                .order_by(TranscriptWord.idx)
            ).all()
            snapped = snap_word_range([(r[0], r[1], r[2]) for r in rows], lo, hi)
            if snapped is None:
                raise InvalidRequestError(
                    "Those word numbers are not in this video's transcript. "
                    "Select words in the transcript again."
                )
        else:
            assert body.start_s is not None and body.end_s is not None  # noqa: S101
            if body.end_s <= body.start_s:
                raise InvalidRequestError(
                    "The end time must be after the start time. Pick a later end time."
                )
            rows = self.session.execute(
                select(
                    TranscriptWord.idx,
                    TranscriptWord.start_s,
                    TranscriptWord.end_s,
                    TranscriptWord.text,
                )
                .where(
                    TranscriptWord.source_id == source_id,
                    TranscriptWord.end_s >= body.start_s - 5.0,
                    TranscriptWord.start_s <= body.end_s + 5.0,
                )
                .order_by(TranscriptWord.idx)
            ).all()
            snapped = snap_selection_to_words(
                [(r[0], r[1], r[2]) for r in rows], body.start_s, body.end_s
            )
            if snapped is None:
                raise InvalidRequestError(
                    "There are no transcript words near that time range. Pick a range with speech."
                )
        start_s, end_s = round_time(snapped.start_s), round_time(snapped.end_s)
        if source.duration_s is not None and end_s > source.duration_s + MEDIA_TOLERANCE_S:
            raise InvalidRequestError(
                f"The end time is past the end of the video ({source.duration_s:.1f}s). "
                "Choose an earlier end."
            )
        if end_s - start_s < MIN_CLIP_S:
            raise InvalidRequestError(
                f"A clip must be at least {MIN_CLIP_S:g} second long. Make the range longer."
            )
        style = body.caption_style
        if style is not None and style not in PRESETS:
            raise InvalidRequestError(
                f"Unknown caption style '{style}'. Choose one of: {', '.join(PRESETS)}."
            )
        existing = int(
            self.session.scalar(select(func.count(Clip.id)).where(Clip.source_id == source_id)) or 0
        )
        text = " ".join(r[3] for r in rows if snapped.start_word <= r[0] <= snapped.end_word)
        clip = Clip(
            source_id=source_id,
            candidate_id=None,
            origin="manual",
            status="to_review",
            title=(body.title or "").strip() or title_from_text(text),
        )
        self.session.add(clip)
        self.session.flush()
        version = create_version(
            self.session,
            clip,
            self.settings,
            start_s=start_s,
            end_s=end_s,
            layout=body.layout or self.settings.render_default_layout,
            caption_style=style
            or rotate_style(str(source_id), existing, self.settings.caption_styles_enabled),
            hook_text=body.hook_text,
            caption_overrides=None,
            thumbnail_time_s=None,
        )
        enqueue_render(self.session, version)
        return ClipService(self.session, self.settings, self.storage).get_clip(clip.id)

    # ---- downloads (FR-REV-08) ---------------------------------------------------------------

    def _file_for(self, version: ClipVersion) -> Path | None:
        if version.render_status != RenderStatus.DONE or not version.output_path:
            return None
        try:
            path = self.storage.resolve(version.output_path)
        except ValueError:
            return None
        return path if path.is_file() else None

    def download_one(self, clip_id: UUID, version_id: UUID | None) -> tuple[Path, str]:
        clips = ClipService(self.session, self.settings, self.storage)
        clip = clips._clip(clip_id)  # noqa: SLF001
        if version_id is not None:
            version = next((v for v in clip.versions if v.id == version_id), None)
            if version is None:
                raise NotFoundError(
                    "Clip version not found. It may have been deleted; reload the clip."
                )
        else:
            version = current_version(clip)
        path = self._file_for(version) if version else None
        if version is None or path is None:
            raise ConflictError(
                "This clip has not finished rendering, so there is no MP4 to download yet. "
                "Wait for the render, or retry it if it failed."
            )
        cand = self.session.get(Candidate, clip.candidate_id) if clip.candidate_id else None
        source = self.session.get(Source, clip.source_id)
        title = clip.title or (cand.title if cand else None) or "clip"
        source_name = source_display_name(
            source.original_filename if source else None, source.url if source else None
        )
        name = (
            f"{sanitize_filename(source_name, max_len=40)} - "
            f"{sanitize_filename(title, max_len=60)} (v{version.version}).mp4"
        )
        return path, name

    def zip_items(
        self, *, clip_ids: list[UUID], source_id: UUID | None, status: str | None
    ) -> tuple[list[DownloadItem], int]:
        """Files for a ZIP: the chosen clips, or every `status` clip of a source. Clips without
        a finished render are skipped (their count is returned)."""
        if not clip_ids and source_id is None:
            raise InvalidRequestError(
                "Choose clips to download: clip_id (repeatable) or source_id."
            )
        cur_id = current_version_id_expr()
        cv = aliased(ClipVersion)
        stmt = (
            select(Clip, Candidate, Source.original_filename, Source.url, cv)
            .join(Source, Source.id == Clip.source_id)
            .outerjoin(Candidate, Candidate.id == Clip.candidate_id)
            .outerjoin(cv, cv.id == cur_id)
        )
        if clip_ids:
            stmt = stmt.where(Clip.id.in_(clip_ids))
        else:
            stmt = stmt.where(Clip.source_id == source_id)
            if status:
                stmt = stmt.where(Clip.status == status)
        rows = self.session.execute(
            stmt.order_by(Source.created_at, Candidate.rank.asc().nulls_last(), Clip.created_at)
        ).all()
        if clip_ids and len(rows) < len(set(clip_ids)):
            raise NotFoundError(
                "Some of the selected clips do not exist any more. "
                "Reload the list and select again."
            )
        multi_source = len({r[0].source_id for r in rows}) > 1
        entries: list[tuple[str, Path]] = []
        skipped = 0
        counters: dict[UUID, int] = {}
        for clip, cand, filename, url, version in rows:
            path = self._file_for(version) if version else None
            if path is None:
                skipped += 1
                continue
            number = parse_clip_number((clip.output_path or "").rsplit("/", 1)[-1])
            if number is None:
                counters[clip.source_id] = counters.get(clip.source_id, 0) + 1
                number = counters[clip.source_id]
            title = clip.title or (cand.title if cand else None) or "clip"
            name = output_filename(number, title)
            if multi_source:
                folder = sanitize_filename(source_display_name(filename, url), max_len=80)
                name = f"{folder}/{name}"
            entries.append((name, path))
        if not entries:
            raise ConflictError(
                "None of these clips has a finished render, so there is nothing to download yet. "
                "Wait for the renders to finish."
            )
        names = unique_names([e[0] for e in entries])
        return [
            DownloadItem(path, name) for (_n, path), name in zip(entries, names, strict=True)
        ], skipped
