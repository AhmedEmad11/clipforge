"""Start and read Gemma checklist drafts (FR-CMP-03). The draft lives in the RQ job result and is
never saved by the server."""

import uuid
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from rq.exceptions import NoSuchJobError
from rq.job import Job
from sqlalchemy.orm import Session

from app.config import Settings
from app.models.campaign import Campaign
from app.pipeline.campaign_checklist import JOB_PREFIX, enqueue_draft
from app.queue import get_redis
from app.schemas.campaigns import Checklist, ChecklistDraftOut, ChecklistDraftStart
from app.services.campaigns import NOT_FOUND
from app.services.errors import InvalidRequestError, NotFoundError

_RUNNING = {"started"}
_DONE = {"finished"}
_FAILED = {"failed", "stopped", "canceled"}


@dataclass
class ChecklistDraftService:
    session: Session
    settings: Settings

    def request(self, campaign_id: UUID) -> ChecklistDraftStart:
        campaign = self.session.get(Campaign, campaign_id)
        if campaign is None:
            raise NotFoundError(NOT_FOUND)
        if not (campaign.rules_text or "").strip() and not any(
            (f.extracted_text or "").strip() for f in campaign.files
        ):
            raise InvalidRequestError(
                "There is nothing to read yet. Paste the rules into the rules field and save, "
                "or attach a TXT or MD file, then ask for a draft. PDFs are not read: paste "
                "their text instead."
            )
        job_id = f"{JOB_PREFIX}{campaign_id}-{uuid.uuid4().hex[:8]}"
        try:
            enqueue_draft(campaign_id, job_id, self.settings)
        except Exception as exc:  # noqa: BLE001 - e.g. Redis down
            raise InvalidRequestError(
                "The draft could not be queued. Check that Redis is running, then try again."
            ) from exc
        return ChecklistDraftStart(job_id=job_id)

    def status(self, campaign_id: UUID, job_id: str) -> ChecklistDraftOut:
        if not job_id.startswith(f"{JOB_PREFIX}{campaign_id}-"):
            raise NotFoundError("Draft not found. Ask for a new draft.")
        try:
            job = Job.fetch(job_id, connection=get_redis())
        except NoSuchJobError:
            raise NotFoundError(
                "Draft not found. It may have expired; ask for a new draft."
            ) from None
        status = str(getattr(job.get_status(), "value", job.get_status()))
        result: Any = job.result if isinstance(job.result, dict) else None
        if status in _FAILED:
            return ChecklistDraftOut(
                job_id=job_id,
                status="failed",
                error="The draft job stopped unexpectedly. Ask for the draft again.",
            )
        if status in _DONE and result is not None:
            if "draft" in result:
                return ChecklistDraftOut(
                    job_id=job_id,
                    status="done",
                    draft=Checklist.model_validate(result["draft"]),
                    model=result.get("model"),
                )
            return ChecklistDraftOut(
                job_id=job_id, status="failed", error=str(result.get("failed", "No draft."))
            )
        return ChecklistDraftOut(
            job_id=job_id, status="running" if status in _RUNNING else "queued"
        )
