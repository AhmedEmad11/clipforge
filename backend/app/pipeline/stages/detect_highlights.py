"""Detect-highlights stage (FR-HLT-01..09, FR-HLT-12, FR-HLT-13).

Runs on the gpu queue, so it never overlaps Whisper (one GPU worker). For each transcript
window the local LLM proposes candidates; each reply is validated against the shared schema and
retried on failure. Proposals are snapped, scored and merged. Re-running replaces only this
source's `gemma` candidates.
"""

import logging
from dataclasses import dataclass
from typing import Any

from app.adapters.llm.base import GenerationResult, LLMError, StructuredLLMProvider
from app.adapters.llm.ollama import OllamaClient
from app.config import Settings
from app.core.highlights import Window, build_windows
from app.models.candidate import Candidate
from app.pipeline.campaign_checks import CampaignContext, campaign_context, default_limits
from app.pipeline.context import StageContext
from app.pipeline.errors import StageError
from app.pipeline.highlights import (
    ScoringContext,
    build_candidate,
    load_segments,
    load_signals,
    merge_source,
    on_candidates_changed,
    render_new_clips,
    replace_origin,
)
from app.prompts.loader import (
    PROMPT_VERSION,
    PROMPT_VERSION_CAMPAIGN,
    load_schema,
    render_window_prompt,
)
from app.schemas.highlights import (
    CandidateBatch,
    CandidateOutputError,
    parse_candidates,
)

log = logging.getLogger(__name__)

ORIGIN = "gemma"


def create_provider(settings: Settings) -> StructuredLLMProvider:
    """Seam for tests: the real provider needs a running Ollama."""
    keep_alive: str | int = settings.llm_keep_alive
    return OllamaClient(
        settings.ollama_url,
        timeout=settings.llm_timeout_s,
        model=settings.ollama_model,
        num_ctx=settings.llm_num_ctx,
        temperature=settings.llm_temperature,
        keep_alive=keep_alive,
    )


@dataclass
class WindowResult:
    batch: CandidateBatch
    model: str
    retries: int
    llm_seconds: float


def propose_for_window(
    provider: StructuredLLMProvider,
    window: Window,
    settings: Settings,
    schema: dict[str, Any],
    campaign: CampaignContext | None = None,
) -> WindowResult:
    """Ask the LLM for candidates in one window; invalid output is retried (FR-HLT-08). For a
    campaign video the prompt carries the campaign rules and length limits (FR-CMP-08)."""
    limits = campaign.limits if campaign else default_limits(settings)
    base_prompt = render_window_prompt(
        transcript=window.transcript,
        first_word=window.first_word,
        last_word=window.last_word,
        start_s=window.start_s,
        end_s=window.end_s,
        min_s=limits.min_s,
        max_s=limits.max_s,
        max_candidates=settings.highlight_max_per_window,
        campaign_rules=campaign.rules if campaign else None,
        overrun_s=limits.overrun_s,
    )
    attempts = 1 + max(0, settings.llm_max_retries)
    prompt = base_prompt
    problems: list[str] = []
    seconds = 0.0
    for attempt in range(1, attempts + 1):
        try:
            result: GenerationResult = provider.generate_structured(prompt, schema)
        except LLMError as exc:
            raise StageError(
                f"the language model call failed on window {window.index + 1}: {exc.reason}",
                "Check that Ollama is running on the host and has the model "
                f"'{settings.ollama_model}', then retry the stage.",
                retryable=exc.retryable,
            ) from exc
        seconds += result.duration_s
        try:
            batch = parse_candidates(result.text)
        except CandidateOutputError as exc:
            problems = exc.errors
            log.warning(
                "window %d attempt %d/%d gave invalid output: %s",
                window.index + 1,
                attempt,
                attempts,
                "; ".join(problems[:3]),
            )
            prompt = (
                f"{base_prompt}\n\nYour previous answer was rejected: {'; '.join(problems[:5])}. "
                "Answer again with valid JSON that follows the schema exactly."
            )
            continue
        return WindowResult(
            batch=CandidateBatch(candidates=batch.candidates[: settings.highlight_max_per_window]),
            model=result.model,
            retries=attempt - 1,
            llm_seconds=seconds,
        )
    raise StageError(
        f"the language model gave invalid output for window {window.index + 1} after "
        f"{attempts} tries ({'; '.join(problems[:3])})",
        "Retry the stage. If it keeps failing, try another model with CLIPFORGE_OLLAMA_MODEL "
        "or use Ask Claude on the source page.",
        retryable=False,
    )


def run(ctx: StageContext) -> dict[str, Any]:
    settings = ctx.settings
    ctx.load_source()
    campaign = campaign_context(ctx.session, ctx.source_id, settings)
    prompt_version = PROMPT_VERSION_CAMPAIGN if campaign else PROMPT_VERSION
    segments = load_segments(ctx.session, ctx.source_id)
    scoring = ScoringContext.build(
        segments,
        load_signals(ctx.storage, ctx.source_id),
        settings,
        campaign.limits if campaign else None,
    )
    windows = build_windows(segments, settings.highlight_window_s, settings.highlight_overlap_s)
    schema = load_schema()
    provider = create_provider(settings)

    rows: list[Candidate] = []
    proposals = retries = 0
    llm_seconds = 0.0
    model = settings.ollama_model
    try:
        for window in windows:
            result = propose_for_window(provider, window, settings, schema, campaign)
            model = result.model
            retries += result.retries
            llm_seconds += result.llm_seconds
            for proposal in result.batch.candidates:
                proposals += 1
                rows.append(
                    build_candidate(
                        scoring,
                        proposal,
                        source_id=ctx.source_id,
                        origin=ORIGIN,
                        model=result.model,
                        prompt_version=prompt_version,
                        window_words=(window.first_word, window.last_word),
                    )
                )
            ctx.report_progress(0.95 * (window.index + 1) / len(windows))
    finally:
        provider.unload_all()  # give Whisper the VRAM back for the next job (FR-HLT-13)

    replace_origin(ctx.session, ctx.source_id, ORIGIN, rows)
    merged = merge_source(ctx.session, ctx.source_id, settings)
    # Auto-render (FR-RND-01): commit first so the render worker can see the new rows.
    new_versions = on_candidates_changed(ctx.session, ctx.source_id, settings)
    ctx.session.commit()
    render_new_clips(ctx.session, new_versions)
    return {
        "clips_queued": len(new_versions),
        "windows": len(windows),
        "windows_done": len(windows),
        "proposals": proposals,
        "dropped_while_snapping": sum(1 for r in rows if not r.eligible),
        "kept": sum(1 for c in merged if c.kept),
        "model": model,
        "prompt_version": prompt_version,
        "campaign": campaign.name if campaign else None,
        "invalid_reply_retries": retries,
        "llm_seconds": round(llm_seconds, 1),
    }
