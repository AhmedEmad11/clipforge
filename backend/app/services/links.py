"""Post links and the Log (FR-LOG-01..05). Links are typed in by the owner and only stored:
nothing here opens a URL or calls a platform."""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.orm import Session, aliased, selectinload

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core.render_plan import ClipStatus
from app.core.review import output_state, source_display_name, status_after_link, validate_post_url
from app.models.base import utcnow
from app.models.campaign import Campaign
from app.models.candidate import Candidate
from app.models.clip import Clip, ClipVersion
from app.models.post_link import PostLink
from app.models.source import Source
from app.pipeline.output import sync_output
from app.schemas.clips import PostLinkOut
from app.schemas.review import (
    LogClip,
    LogPage,
    LogSource,
    PostLinkCreated,
    PostLinkIn,
    PostLinkPatch,
)
from app.services.clips import post_link_out
from app.services.errors import InvalidRequestError, NotFoundError
from app.services.review import current_version_id_expr


def normalize_posted_at(value: datetime | date | None) -> datetime:
    """UTC datetime. A plain date means midnight UTC; a naive datetime is taken as UTC."""
    if value is None:
        return utcnow()
    if isinstance(value, datetime):
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
    return datetime(value.year, value.month, value.day, tzinfo=UTC)


def _clean_url(url: str) -> str:
    try:
        return validate_post_url(url)
    except ValueError as exc:
        raise InvalidRequestError(str(exc)) from exc


@dataclass
class LinkService:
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

    def list_links(self, clip_id: UUID) -> list[PostLinkOut]:
        self._clip(clip_id)
        rows = self.session.scalars(
            select(PostLink).where(PostLink.clip_id == clip_id).order_by(PostLink.posted_at)
        )
        return [post_link_out(r) for r in rows]

    def add(self, clip_id: UUID, body: PostLinkIn) -> PostLinkCreated:
        clip = self._clip(clip_id)
        url = _clean_url(body.url)
        existing = int(
            self.session.scalar(select(func.count(PostLink.id)).where(PostLink.clip_id == clip_id))
            or 0
        )
        link = PostLink(
            clip_id=clip_id,
            platform=body.platform,
            url=url,
            posted_at=normalize_posted_at(body.posted_at),
        )
        self.session.add(link)
        if existing == 0:  # the first link marks the clip posted (FR-LOG-05)
            clip.status = status_after_link(clip.status)
            clip.reject_reason = None
            sync_output(self.session, clip, self.settings, self.storage)
        self.session.commit()
        return PostLinkCreated(**post_link_out(link).model_dump(), clip_status=clip.status)

    def _link(self, link_id: UUID) -> PostLink:
        link = self.session.get(PostLink, link_id)
        if link is None:
            raise NotFoundError("Post link not found. It may have been deleted; reload the Log.")
        return link

    def update(self, link_id: UUID, body: PostLinkPatch) -> PostLinkOut:
        link = self._link(link_id)
        sent = body.model_fields_set
        if "platform" in sent and body.platform is not None:
            link.platform = body.platform
        if "url" in sent and body.url is not None:
            link.url = _clean_url(body.url)
        if "posted_at" in sent and body.posted_at is not None:
            link.posted_at = normalize_posted_at(body.posted_at)
        self.session.commit()
        return post_link_out(link)

    def delete(self, link_id: UUID) -> None:
        link = self._link(link_id)
        self.session.delete(link)  # the clip keeps its status: the owner may change it by hand
        self.session.commit()

    # ---- the Log (FR-LOG-01) -----------------------------------------------------------------

    def log(
        self,
        *,
        source_id: UUID | None,
        campaign_id: UUID | None = None,
        status: str | None,
        limit: int,
        offset: int,
    ) -> LogPage:
        limit = max(1, min(limit, 500))
        src_filter = []
        if source_id is not None:
            src_filter.append(Source.id == source_id)
        if campaign_id is not None:
            src_filter.append(Source.campaign_id == campaign_id)
        if status:
            src_filter.append(exists().where(Clip.source_id == Source.id, Clip.status == status))
        total = int(self.session.scalar(select(func.count(Source.id)).where(*src_filter)) or 0)
        source_rows = self.session.execute(
            select(Source, Campaign.name)
            .outerjoin(Campaign, Campaign.id == Source.campaign_id)
            .where(*src_filter)
            .order_by(Source.created_at.desc(), Source.id)
            .limit(limit)
            .offset(offset)
        ).all()
        sources = [row[0] for row in source_rows]
        campaign_names = {row[0].id: row[1] for row in source_rows}
        ids = [s.id for s in sources]
        cv = aliased(ClipVersion)
        clip_stmt = (
            select(Clip, Candidate, cv)
            .outerjoin(Candidate, Candidate.id == Clip.candidate_id)
            .outerjoin(cv, cv.id == current_version_id_expr())
            .where(Clip.source_id.in_(ids))
            .order_by(Candidate.rank.asc().nulls_last(), Clip.created_at, Clip.id)
        )
        rows = self.session.execute(clip_stmt).all()
        links_by_clip: dict[UUID, list[PostLinkOut]] = {}
        clip_ids = [r[0].id for r in rows]
        if clip_ids:
            for link in self.session.scalars(
                select(PostLink).where(PostLink.clip_id.in_(clip_ids)).order_by(PostLink.posted_at)
            ):
                links_by_clip.setdefault(link.clip_id, []).append(post_link_out(link))
        by_source: dict[UUID, list[LogClip]] = {sid: [] for sid in ids}
        counts: dict[UUID, dict[str, int]] = {sid: {s.value: 0 for s in ClipStatus} for sid in ids}
        for clip, cand, version in rows:
            counts[clip.source_id][clip.status] += 1
            if status and clip.status != status:
                continue
            done = version is not None and version.render_status == "done" and version.output_path
            by_source[clip.source_id].append(
                LogClip(
                    id=clip.id,
                    title=clip.title or (cand.title if cand else None),
                    origin=clip.origin,
                    status=clip.status,
                    notes=clip.notes,
                    reject_reason=clip.reject_reason,
                    score=cand.score if cand else None,
                    rank=cand.rank if cand else None,
                    duration_s=(version.duration_s or version.end_s - version.start_s)
                    if version
                    else None,
                    render_status=version.render_status if version else None,
                    thumbnail_url=f"/api/clip-versions/{version.id}/thumbnail"
                    if version and done and version.thumbnail_path
                    else None,
                    video_url=f"/api/clip-versions/{version.id}/video"
                    if version and done
                    else None,
                    output_state=output_state(clip.status, clip.output_path),
                    created_at=clip.created_at,
                    post_links=links_by_clip.get(clip.id, []),
                    rules_passed=(version.rule_results or {}).get("passed") if version else None,
                    rules_override_reason=version.rules_override_reason if version else None,
                )
            )
        items = [
            LogSource(
                id=s.id,
                name=source_display_name(s.original_filename, s.url),
                origin=s.origin,
                status=s.status,
                duration_s=s.duration_s,
                created_at=s.created_at,
                status_counts=counts[s.id],
                campaign_id=s.campaign_id,
                campaign_name=campaign_names.get(s.id),
                clips=by_source[s.id],
            )
            for s in sources
        ]
        return LogPage(items=items, total=total, limit=limit, offset=offset)
