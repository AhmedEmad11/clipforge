"""Idempotent stage runner (FR-SRC-05, NFR-R1, NFR-R2).

enqueue_stage(): upsert the StageRun row as `queued` and put an RQ job on the stage's queue.
execute_stage(): what the worker runs: claim the row, run the stage function, then either mark
it done (and enqueue successors), re-queue it with backoff, or mark it failed.
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session
from sqlalchemy.orm.exc import StaleDataError

from app.adapters.storage import StorageBackend, get_storage
from app.config import Settings
from app.core.enums import SourceStatus, StageStatus
from app.db import get_session_factory
from app.models.base import utcnow
from app.models.source import Source
from app.models.stage_run import StageRun
from app.pipeline.context import StageContext
from app.pipeline.errors import SourceDeletedError, StageError
from app.pipeline.registry import StageDef, StageRegistry
from app.pipeline.stages import get_registry
from app.queue import discard_rq_job, get_queue
from app.services.app_settings import effective_settings

log = logging.getLogger(__name__)

WORKER_ENTRYPOINT = "app.workers.stages.run_stage"
GENERIC_HINT = "Check the worker logs, then retry the stage or delete this source."


@dataclass
class RunnerDeps:
    session_factory: Callable[[], Session] = field(default_factory=get_session_factory)
    registry: StageRegistry = field(default_factory=get_registry)
    settings: Settings = field(default_factory=effective_settings)
    storage: StorageBackend = field(default_factory=get_storage)


def job_id_for(source_id: UUID, stage: str, attempt: int) -> str:
    """Deterministic RQ job id. The attempt number keeps a running job's id distinct from the
    job that it re-queues for its own retry."""
    return f"stage-{source_id}-{stage}-{attempt}"


def _dispatch(stage: StageDef, source_id: UUID, job_id: str, delay_s: int = 0) -> None:
    """Put the RQ job on the queue, replacing a stale job with the same id."""
    discard_rq_job(job_id)
    queue = get_queue(stage.queue)
    kwargs: dict[str, Any] = {
        "job_id": job_id,
        "job_timeout": stage.timeout_s,
        "result_ttl": 3600,
        "failure_ttl": 7 * 86400,
    }
    if delay_s > 0:
        # Needs `rq worker --with-scheduler`.
        queue.enqueue_in(
            timedelta(seconds=delay_s), WORKER_ENTRYPOINT, str(source_id), stage.name, **kwargs
        )
    else:
        queue.enqueue(WORKER_ENTRYPOINT, str(source_id), stage.name, **kwargs)


def enqueue_stage(
    session: Session,
    source_id: UUID,
    stage_name: str,
    *,
    deps: RunnerDeps | None = None,
) -> StageRun:
    """Create or reset the StageRun to `queued` (fresh attempt budget) and enqueue its job."""
    deps = deps or RunnerDeps()
    stage = deps.registry.get(stage_name)
    source = session.get(Source, source_id)
    if source is None:
        raise SourceDeletedError
    run = session.execute(
        select(StageRun).where(StageRun.source_id == source_id, StageRun.stage == stage_name)
    ).scalar_one_or_none()
    if run is None:
        run = StageRun(source_id=source_id, stage=stage_name)
        session.add(run)
    job_id = job_id_for(source_id, stage_name, 1)
    run.status = StageStatus.QUEUED
    run.attempts = 0
    run.max_attempts = stage.max_attempts
    run.progress = None
    run.started_at = None
    run.finished_at = None
    run.error = None
    run.output_ref = None
    run.rq_job_id = job_id
    source.status = stage.running_source_status
    session.commit()
    try:
        _dispatch(stage, source_id, job_id)
    except Exception as exc:  # noqa: BLE001 - e.g. Redis down; surface it on the stage
        log.exception("could not enqueue %s for %s", stage_name, source_id)
        run.status = StageStatus.FAILED
        run.finished_at = utcnow()
        run.error = (
            f"{stage.label} could not be queued: {_last_line(exc)}. "
            "Check that Redis is running, then retry the stage."
        )
        source.status = SourceStatus.FAILED
        session.commit()
    return run


def _last_line(exc: BaseException) -> str:
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    return lines[-1] if lines else exc.__class__.__name__


def _find_run(session: Session, source_id: UUID, stage: str) -> StageRun | None:
    return session.execute(
        select(StageRun).where(StageRun.source_id == source_id, StageRun.stage == stage)
    ).scalar_one_or_none()


def _make_progress_reporter(
    deps: RunnerDeps, source_id: UUID, stage: str
) -> Callable[[float], None]:
    def report(value: float) -> None:
        with deps.session_factory() as session:
            result = session.execute(
                update(StageRun)
                .where(StageRun.source_id == source_id, StageRun.stage == stage)
                .values(progress=min(1.0, max(0.0, value)))
            )
            session.commit()
            if getattr(result, "rowcount", 1) == 0:
                raise SourceDeletedError

    return report


def _cleanup_if_deleted(deps: RunnerDeps, source_id: UUID) -> None:
    """The source vanished while we ran: remove any files this run (re)created."""
    with deps.session_factory() as session:
        if session.get(Source, source_id) is not None:
            return  # still exists: never delete files of a live source
    deps.storage.delete_source(source_id)


def execute_stage(
    source_id: UUID, stage_name: str, deps: RunnerDeps | None = None
) -> dict[str, Any]:
    """Worker body. Never raises for stage failures: they are recorded on the StageRun."""
    deps = deps or RunnerDeps()
    stage = deps.registry.get(stage_name)

    with deps.session_factory() as session:
        run = _find_run(session, source_id, stage_name)
        source = session.get(Source, source_id)
        if run is None or source is None:
            _cleanup_if_deleted(deps, source_id)
            return {"skipped": "source was deleted"}
        if run.status not in (StageStatus.QUEUED, StageStatus.RUNNING):
            return {"skipped": f"stage is already {run.status}"}
        run.status = StageStatus.RUNNING
        run.attempts += 1
        run.started_at = utcnow()
        run.finished_at = None
        run.progress = 0.0
        run.error = None
        source.status = stage.running_source_status
        session.commit()

    successors: tuple[str, ...] = ()
    try:
        with deps.session_factory() as work:
            ctx = StageContext(
                source_id=source_id,
                session=work,
                settings=deps.settings,
                storage=deps.storage,
                report_progress=_make_progress_reporter(deps, source_id, stage_name),
            )
            try:
                output = stage.func(ctx)
                run = _find_run(work, source_id, stage_name)
                source = work.get(Source, source_id)
                if run is None or source is None:
                    raise SourceDeletedError
                run.status = StageStatus.DONE
                run.progress = 1.0
                run.finished_at = utcnow()
                run.error = None
                run.output_ref = output
                if stage.next:
                    source.status = SourceStatus.PROCESSING
                else:
                    source.status = SourceStatus.READY
                work.commit()
                successors = stage.next
            except (SourceDeletedError, StaleDataError):
                work.rollback()
                _cleanup_if_deleted(deps, source_id)
                return {"skipped": "source was deleted"}
            except Exception as exc:  # noqa: BLE001 - every failure is recorded on the StageRun
                work.rollback()
                if work.get(Source, source_id) is None:
                    _cleanup_if_deleted(deps, source_id)
                    return {"skipped": "source was deleted"}
                _handle_failure(deps, stage, source_id, exc)
                return {"failed": _last_line(exc)}
    except SourceDeletedError:
        _cleanup_if_deleted(deps, source_id)
        return {"skipped": "source was deleted"}

    for name in successors:
        try:
            with deps.session_factory() as session:
                enqueue_stage(session, source_id, name, deps=deps)
        except SourceDeletedError:
            _cleanup_if_deleted(deps, source_id)
            break
    return {"done": stage_name}


def _classify(stage: StageDef, exc: Exception) -> tuple[str, str, bool]:
    if isinstance(exc, StageError):
        return exc.reason, exc.hint, exc.retryable
    log.exception("stage %s crashed", stage.name, exc_info=exc)
    return _last_line(exc), GENERIC_HINT, True


def _handle_failure(deps: RunnerDeps, stage: StageDef, source_id: UUID, exc: Exception) -> None:
    reason, hint, retryable = _classify(stage, exc)
    with deps.session_factory() as session:
        run = _find_run(session, source_id, stage.name)
        source = session.get(Source, source_id)
        if run is None or source is None:
            return
        if retryable and run.attempts < run.max_attempts:
            delay = stage.retry_delay_s(run.attempts, deps.settings.retry_backoff_scale)
            run.status = StageStatus.QUEUED
            run.finished_at = None
            run.error = (
                f"{stage.label} failed on attempt {run.attempts} of {run.max_attempts}: "
                f"{reason}. Retrying automatically" + (f" in {delay}s." if delay else ".")
            )
            job_id = job_id_for(source_id, stage.name, run.attempts + 1)
            run.rq_job_id = job_id
            session.commit()
            try:
                _dispatch(stage, source_id, job_id, delay)
            except Exception as dispatch_exc:  # noqa: BLE001
                log.exception("could not re-queue %s for %s", stage.name, source_id)
                run.status = StageStatus.FAILED
                run.finished_at = utcnow()
                run.error = (
                    f"{stage.label} failed: {reason}, and the retry could not be queued "
                    f"({_last_line(dispatch_exc)}). Check that Redis is running, then retry."
                )
                source.status = SourceStatus.FAILED
                session.commit()
            return
        run.status = StageStatus.FAILED
        run.finished_at = utcnow()
        attempts = f" after {run.attempts} attempts" if run.attempts > 1 else ""
        run.error = f"{stage.label} failed{attempts}: {reason}. {hint}"
        source.status = SourceStatus.FAILED
        session.commit()


__all__ = ["RunnerDeps", "enqueue_stage", "execute_stage", "job_id_for"]
