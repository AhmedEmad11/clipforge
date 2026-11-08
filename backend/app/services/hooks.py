"""Hook alternatives requests (FR-REV-05)."""

from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.base import utcnow
from app.models.clip import Clip
from app.models.post_link import HookAlternativeRun
from app.pipeline.hooks import enqueue_hooks
from app.schemas.review import HookAlternativesOut
from app.services.errors import NotFoundError


def hooks_out(run: HookAlternativeRun | None) -> HookAlternativesOut:
    if run is None:
        return HookAlternativesOut(
            status="none", hooks=[], error=None, model=None, requested_at=None, finished_at=None
        )
    return HookAlternativesOut(
        status=run.status,
        hooks=list(run.hooks or []),
        error=run.error,
        model=run.model,
        requested_at=run.created_at,
        finished_at=run.finished_at,
    )


@dataclass
class HookService:
    session: Session
    settings: Settings

    def _latest(self, clip_id: UUID) -> HookAlternativeRun | None:
        if self.session.get(Clip, clip_id) is None:
            raise NotFoundError("Clip not found. It may have been deleted; reload the page.")
        return self.session.scalars(
            select(HookAlternativeRun)
            .where(HookAlternativeRun.clip_id == clip_id)
            .order_by(HookAlternativeRun.created_at.desc())
            .limit(1)
        ).first()

    def get(self, clip_id: UUID) -> HookAlternativesOut:
        return hooks_out(self._latest(clip_id))

    def request(self, clip_id: UUID) -> HookAlternativesOut:
        """Start a request, or return the one already waiting or running (the GPU is shared and
        a cold model load takes minutes, so duplicates only queue behind each other)."""
        latest = self._latest(clip_id)
        stale = timedelta(seconds=self.settings.hook_stale_s)
        if (
            latest is not None
            and latest.status in ("queued", "running")
            and utcnow() - latest.created_at < stale
        ):
            return hooks_out(latest)
        run = HookAlternativeRun(clip_id=clip_id, status="queued", hooks=[])
        self.session.add(run)
        self.session.flush()
        enqueue_hooks(self.session, run, self.settings)
        return hooks_out(run)
