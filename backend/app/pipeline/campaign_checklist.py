"""Checklist draft (FR-CMP-03): ask the local LLM to turn a campaign's rules into a checklist.

Runs as a job on the gpu queue (it shares the GPU with Whisper, detection and hook alternatives).
The reply is validated against the schema in prompts/campaign_checklist and retried like the
other LLM calls (FR-HLT-08). Nothing is saved: the result goes back to the caller through the RQ
job result and the owner saves the checklist with a normal campaign PATCH.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.adapters.llm.base import LLMError, StructuredLLMProvider
from app.config import Settings
from app.core.campaigns import rules_block
from app.db import get_session_factory
from app.models.campaign import Campaign
from app.pipeline.stages import detect_highlights
from app.prompts.loader import (
    CHECKLIST_PROMPT_VERSION,
    load_checklist_schema,
    render_checklist_prompt,
)
from app.queue import QUEUE_GPU, get_queue
from app.schemas.campaigns import ChecklistOutputError, parse_checklist_draft
from app.services.app_settings import effective_settings

log = logging.getLogger(__name__)

WORKER_ENTRYPOINT = "app.workers.campaigns.run_checklist_draft_job"
JOB_PREFIX = "checklist-draft-"


def create_provider(settings: Settings) -> StructuredLLMProvider:
    """Seam for tests (same model and fixed num_ctx as detection)."""
    return detect_highlights.create_provider(settings)


@dataclass
class DraftDeps:
    session_factory: Callable[[], Session] = field(default_factory=get_session_factory)
    settings: Settings = field(default_factory=effective_settings)
    provider_factory: Callable[[Settings], StructuredLLMProvider] = field(
        default=lambda settings: create_provider(settings)  # looked up late, so tests can patch
    )


def enqueue_draft(campaign_id: UUID, job_id: str, settings: Settings) -> None:
    get_queue(QUEUE_GPU).enqueue(
        WORKER_ENTRYPOINT,
        str(campaign_id),
        job_id=job_id,
        job_timeout=settings.hook_alternatives_timeout_s,
        result_ttl=24 * 3600,
        failure_ttl=24 * 3600,
    )


def execute_checklist_draft(campaign_id: UUID, deps: DraftDeps | None = None) -> dict[str, Any]:
    """Worker body. Never raises for model problems: returns {"failed": message} or
    {"draft": {...}, "model": str, "prompt_version": str}."""
    deps = deps or DraftDeps()
    settings = deps.settings
    with deps.session_factory() as session:
        campaign = session.get(Campaign, campaign_id)
        if campaign is None:
            return {"failed": "The campaign was deleted. Reload the campaigns list."}
        rules = rules_block(
            campaign.name,
            campaign.rules_text,
            [(f.filename, f.extracted_text or "") for f in campaign.files],
            settings.campaign_rules_max_chars,
        )
        has_rules = bool((campaign.rules_text or "").strip()) or any(
            (f.extracted_text or "").strip() for f in campaign.files
        )
    if not has_rules:
        return {
            "failed": "The campaign has no rules text and no TXT or MD file to read. "
            "Paste the rules into the rules field, save, then ask for a draft again."
        }
    base_prompt = render_checklist_prompt(rules=rules)
    schema = load_checklist_schema()
    attempts = 1 + max(0, settings.llm_max_retries)
    prompt = base_prompt
    problems: list[str] = []
    provider = deps.provider_factory(settings)
    try:
        for _attempt in range(attempts):
            try:
                result = provider.generate_structured(prompt, schema)
            except LLMError as exc:
                return {
                    "failed": f"The language model call failed: {exc.reason}. Check that Ollama "
                    f"is running on the host and has the model '{settings.ollama_model}', then "
                    "ask for the draft again."
                }
            try:
                draft = parse_checklist_draft(result.text)
            except ChecklistOutputError as exc:
                problems = exc.errors
                prompt = (
                    f"{base_prompt}\n\nYour previous answer was rejected: "
                    f"{'; '.join(problems[:5])}. Answer again with valid JSON that follows the "
                    "schema exactly."
                )
                continue
            return {
                "draft": draft.model_dump(),
                "model": result.model,
                "prompt_version": CHECKLIST_PROMPT_VERSION,
            }
        return {
            "failed": f"The language model gave invalid output after {attempts} tries "
            f"({'; '.join(problems[:3])}). Try again, or fill in the checklist by hand."
        }
    finally:
        provider.unload_all()  # give Whisper the VRAM back (FR-HLT-13)
