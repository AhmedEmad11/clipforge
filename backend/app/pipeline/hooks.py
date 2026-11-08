"""Hook alternatives (FR-REV-05): ask the local LLM for three other opening lines for a clip.

Runs as a job on the gpu queue. Output is validated against the schema in prompts/hooks and
retried like highlight detection (FR-HLT-08). Models are unloaded at the end (FR-HLT-13). The
owner picks one by re-cutting the clip with that hook text.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.llm.base import LLMError, StructuredLLMProvider
from app.config import Settings
from app.db import get_session_factory
from app.models.base import utcnow
from app.models.clip import Clip, ClipVersion
from app.models.post_link import HookAlternativeRun
from app.models.source import Source
from app.models.transcript import TranscriptWord
from app.pipeline.stages import detect_highlights
from app.prompts.loader import (
    HOOKS_PROMPT_VERSION,
    load_hooks_schema,
    render_hooks_prompt,
)
from app.queue import QUEUE_GPU, get_queue
from app.schemas.hooks import HOOK_COUNT, MAX_HOOK_LENGTH, HookOutputError, parse_hooks
from app.services.app_settings import effective_settings

log = logging.getLogger(__name__)

WORKER_ENTRYPOINT = "app.workers.hooks.run_hook_alternatives_job"
LANGUAGES = {"en": "English", "ar": "Arabic"}


def create_provider(settings: Settings) -> StructuredLLMProvider:
    """Seam for tests (and shared with detection: same model, same fixed num_ctx)."""
    return detect_highlights.create_provider(settings)


@dataclass
class HookDeps:
    session_factory: Callable[[], Session] = field(default_factory=get_session_factory)
    settings: Settings = field(default_factory=effective_settings)
    provider_factory: Callable[[Settings], StructuredLLMProvider] = field(
        # Looked up at call time, so tests can patch `create_provider`.
        default=lambda settings: create_provider(settings)
    )


def enqueue_hooks(session: Session, run: HookAlternativeRun, settings: Settings) -> None:
    """Put the job on the gpu queue. Commits. A queue failure marks the run failed."""
    run.rq_job_id = f"hooks-{run.id}"
    session.commit()
    try:
        get_queue(QUEUE_GPU).enqueue(
            WORKER_ENTRYPOINT,
            str(run.id),
            job_id=run.rq_job_id,
            job_timeout=settings.hook_alternatives_timeout_s,
            result_ttl=3600,
            failure_ttl=7 * 86400,
        )
    except Exception as exc:  # noqa: BLE001 - e.g. Redis down
        log.exception("could not enqueue hook alternatives %s", run.id)
        run.status = "failed"
        run.finished_at = utcnow()
        lines = [ln.strip() for ln in str(exc).splitlines() if ln.strip()]
        run.error = (
            f"The request could not be queued: {lines[-1] if lines else exc.__class__.__name__}. "
            "Check that Redis is running, then try again."
        )
        session.commit()


def _fail(deps: HookDeps, run_id: UUID, message: str) -> dict[str, Any]:
    with deps.session_factory() as session:
        run = session.get(HookAlternativeRun, run_id)
        if run is not None:
            run.status = "failed"
            run.error = message
            run.finished_at = utcnow()
            session.commit()
    return {"failed": message}


def execute_hook_alternatives(run_id: UUID, deps: HookDeps | None = None) -> dict[str, Any]:
    """Worker body. Never raises: failures are recorded on the run with what to do next."""
    deps = deps or HookDeps()
    settings = deps.settings
    with deps.session_factory() as session:
        run = session.get(HookAlternativeRun, run_id)
        if run is None:
            return {"skipped": "request was deleted"}
        if run.status not in ("queued", "running"):
            return {"skipped": f"request is already {run.status}"}
        clip = session.get(Clip, run.clip_id)
        source = session.get(Source, clip.source_id) if clip else None
        version = (
            session.scalars(
                select(ClipVersion)
                .where(ClipVersion.clip_id == run.clip_id)
                .order_by(ClipVersion.version.desc())
                .limit(1)
            ).first()
            if clip
            else None
        )
        if clip is None or source is None or version is None:
            return {"skipped": "clip was deleted"}
        run.status = "running"
        run.started_at = utcnow()
        session.commit()
        words = [
            w.text
            for w in session.scalars(
                select(TranscriptWord)
                .where(
                    TranscriptWord.source_id == source.id,
                    TranscriptWord.start_s >= version.start_s - 0.05,
                    TranscriptWord.end_s <= version.end_s + 0.05,
                )
                .order_by(TranscriptWord.idx)
            )
        ]
        language = LANGUAGES.get(source.language, "the transcript's language")
        current_hook = version.hook_text

    if not words:
        return _fail(
            deps,
            run_id,
            "The clip has no transcript text to write hooks from. "
            "Check the source's transcript, then try again.",
        )
    base_prompt = render_hooks_prompt(
        transcript=" ".join(words),
        language=language,
        count=HOOK_COUNT,
        max_chars=MAX_HOOK_LENGTH,
        current_hook=current_hook,
    )
    schema = load_hooks_schema()
    attempts = 1 + max(0, settings.llm_max_retries)
    prompt = base_prompt
    problems: list[str] = []
    provider = deps.provider_factory(settings)
    try:
        for _attempt in range(attempts):
            try:
                result = provider.generate_structured(prompt, schema)
            except LLMError as exc:
                return _fail(
                    deps,
                    run_id,
                    f"The language model call failed: {exc.reason}. Check that Ollama is "
                    f"running on the host and has the model '{settings.ollama_model}', then try "
                    "again.",
                )
            try:
                batch = parse_hooks(result.text)
            except HookOutputError as exc:
                problems = exc.errors
                prompt = (
                    f"{base_prompt}\n\nYour previous answer was rejected: "
                    f"{'; '.join(problems[:5])}. Answer again with valid JSON that follows the "
                    "schema exactly."
                )
                continue
            with deps.session_factory() as session:
                run = session.get(HookAlternativeRun, run_id)
                if run is None:
                    return {"skipped": "request was deleted"}
                run.status = "done"
                run.hooks = list(batch.hooks)
                run.model = result.model
                run.prompt_version = HOOKS_PROMPT_VERSION
                run.error = None
                run.finished_at = utcnow()
                session.commit()
            return {"done": str(run_id), "model": result.model}
        return _fail(
            deps,
            run_id,
            f"The language model gave invalid output after {attempts} tries "
            f"({'; '.join(problems[:3])}). Try again, or write the hook yourself.",
        )
    finally:
        provider.unload_all()  # give Whisper the VRAM back (FR-HLT-13)
