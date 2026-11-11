"""RQ entrypoint for the campaign checklist draft (queue `gpu`, FR-HLT-13)."""

from typing import Any
from uuid import UUID

from app.pipeline.campaign_checklist import execute_checklist_draft


def run_checklist_draft_job(campaign_id: str) -> dict[str, Any]:
    return execute_checklist_draft(UUID(campaign_id))
