"""Use-cases for sources: upload, URL ingest, listing, retry, delete (FR-SRC-01..06)."""

import os
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.network import validate_public_url
from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core.enums import SourceLanguage, SourceOrigin, SourceStatus, StageStatus
from app.core.uploads import (
    OffsetMismatchError,
    UploadError,
    check_chunk_start,
    max_chunk_length,
    validate_filename,
    validate_total_size,
)
from app.core.urls import UrlError
from app.models.source import Source
from app.models.stage_run import StageRun
from app.pipeline.registry import ENTRY_STAGES, StageRegistry
from app.pipeline.runner import RunnerDeps, enqueue_stage
from app.queue import discard_rq_job, rq_job_is_alive
from app.schemas.sources import (
    SourceDetail,
    SourceSummary,
    StageRunOut,
    UploadCreate,
    UploadState,
    UrlSourceCreate,
)
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

TRANSCRIBE_STAGE = "transcribe"


@dataclass
class SourceService:
    session: Session
    settings: Settings
    storage: StorageBackend
    registry: StageRegistry

    # ---- helpers -------------------------------------------------------
    def _get(self, source_id: UUID) -> Source:
        source = self.session.get(Source, source_id)
        if source is None:
            raise NotFoundError("Source not found. It may have been deleted; reload the list.")
        return source

    def _deps(self) -> RunnerDeps:
        return RunnerDeps(
            session_factory=lambda: Session(bind=self.session.get_bind(), expire_on_commit=False),
            registry=self.registry,
            settings=self.settings,
            storage=self.storage,
        )

    def _upload_state(self, source: Source) -> UploadState:
        part = self.storage.part_path(source.id)
        received = part.stat().st_size if part.exists() else 0
        if source.status != SourceStatus.UPLOADING and source.size_bytes is not None:
            received = source.size_bytes
        return UploadState(
            source_id=source.id,
            status=SourceStatus(source.status),
            received_bytes=received,
            total_bytes=source.size_bytes or 0,
            chunk_bytes=self.settings.upload_chunk_bytes,
        )

    # ---- creation ------------------------------------------------------
    def create_upload(self, body: UploadCreate) -> UploadState:
        try:
            name, _ext = validate_filename(body.filename)
            validate_total_size(body.size_bytes, self.settings.max_source_bytes)
        except UploadError as exc:
            raise InvalidRequestError(str(exc)) from exc
        source = Source(
            origin=SourceOrigin.UPLOAD,
            original_filename=name,
            size_bytes=body.size_bytes,
            permission_type=body.permission_type,
            permission_note=body.permission_note,
            language=body.language or self.settings.default_language,
            status=SourceStatus.UPLOADING,
        )
        self.session.add(source)
        self.session.commit()
        self.storage.ensure_source_dir(source.id)
        return self._upload_state(source)

    def create_url_source(self, body: UrlSourceCreate) -> SourceDetail:
        try:
            url = validate_public_url(body.url, allow_private=self.settings.allow_private_urls)
        except UrlError as exc:
            raise InvalidRequestError(
                f"URL rejected: {exc}. Check the link and try again."
            ) from exc
        source = Source(
            origin=SourceOrigin.URL,
            url=url,
            permission_type=body.permission_type,
            permission_note=body.permission_note,
            language=body.language or self.settings.default_language,
            status=SourceStatus.DOWNLOADING,
        )
        self.session.add(source)
        self.session.commit()
        enqueue_stage(self.session, source.id, ENTRY_STAGES[SourceOrigin.URL], deps=self._deps())
        return self.get_detail(source.id)

    # ---- resumable upload ---------------------------------------------
    def get_upload_state(self, source_id: UUID) -> UploadState:
        source = self._get(source_id)
        if source.origin != SourceOrigin.UPLOAD:
            raise InvalidRequestError(
                "This source was not created by upload. "
                "Use the source page to retry its stages instead."
            )
        return self._upload_state(source)

    def prepare_chunk(self, source_id: UUID, offset: int) -> tuple[Path, int, int]:
        """Validate the offset. Returns (part_path, received_bytes, max_chunk_length)."""
        source = self._get(source_id)
        if source.origin != SourceOrigin.UPLOAD or source.status != SourceStatus.UPLOADING:
            raise ConflictError("This source is not accepting upload data. Start a new upload.")
        total = source.size_bytes or 0
        part = self.storage.part_path(source_id)
        received = part.stat().st_size if part.exists() else 0
        try:
            check_chunk_start(received, offset, total)
        except OffsetMismatchError as exc:
            raise ConflictError(str(exc), {"received_bytes": exc.received}) from exc
        except UploadError as exc:
            raise ConflictError(str(exc), {"received_bytes": received}) from exc
        self.storage.ensure_source_dir(source_id)
        return part, received, max_chunk_length(received, total, self.settings.max_chunk_bytes)

    def complete_upload(self, source_id: UUID) -> SourceDetail:
        source = self._get(source_id)
        if source.origin != SourceOrigin.UPLOAD:
            raise InvalidRequestError(
                "This source was not created by upload. "
                "Use the source page to retry its stages instead."
            )
        if source.status != SourceStatus.UPLOADING:
            raise ConflictError("Upload is already complete. Reload the page to see the source.")
        part = self.storage.part_path(source_id)
        received = part.stat().st_size if part.exists() else 0
        total = source.size_bytes or 0
        if received != total:
            raise ConflictError(
                f"Upload incomplete: received {received} of {total} bytes. "
                f"Resume from offset {received}.",
                {"received_bytes": received},
            )
        _, ext = validate_filename(source.original_filename or "")
        destination = self.storage.original_path(source_id, ext)
        self.storage.atomic_move(part, destination)
        source.file_path = self.storage.relative(destination)
        source.size_bytes = os.stat(destination).st_size
        source.status = SourceStatus.PROCESSING
        self.session.commit()
        enqueue_stage(self.session, source_id, ENTRY_STAGES[SourceOrigin.UPLOAD], deps=self._deps())
        return self.get_detail(source_id)

    # ---- reading -------------------------------------------------------
    def _ordered_runs(self, runs: list[StageRun]) -> list[StageRun]:
        return sorted(runs, key=lambda r: self.registry.order_index(r.stage))

    def _summary_fields(self, source: Source, runs: list[StageRun]) -> dict[str, object]:
        current: StageRun | None = None
        ordered = self._ordered_runs(runs)
        for run in ordered:
            if run.status != StageStatus.DONE:
                current = run
                break
        if current is None and ordered:
            current = ordered[-1]
        return {
            "id": source.id,
            "origin": source.origin,
            "url": source.url,
            "original_filename": source.original_filename,
            "status": source.status,
            "permission_type": source.permission_type,
            "language": source.language,
            "size_bytes": source.size_bytes,
            "duration_s": source.duration_s,
            "width": source.width,
            "height": source.height,
            "created_at": source.created_at,
            "current_stage": current.stage if current else None,
            "current_stage_status": current.status if current else None,
            "current_stage_progress": current.progress if current else None,
            "error": current.error if current and current.status != StageStatus.DONE else None,
            "disk_usage_bytes": self.storage.disk_usage(source.id),
        }

    def list_sources(self) -> list[SourceSummary]:
        sources = self.session.execute(select(Source).order_by(Source.created_at.desc())).scalars()
        return [
            SourceSummary.model_validate(self._summary_fields(s, list(s.stage_runs)))
            for s in sources
        ]

    def get_detail(self, source_id: UUID) -> SourceDetail:
        source = self._get(source_id)
        self.session.refresh(source)
        runs = list(source.stage_runs)
        for run in runs:
            self.session.refresh(run)
        fields = self._summary_fields(source, runs)
        fields.update(
            permission_note=source.permission_note,
            file_path=source.file_path,
            fps=source.fps,
            video_codec=source.video_codec,
            audio_codec=source.audio_codec,
            updated_at=source.updated_at,
            stages=[StageRunOut.model_validate(r) for r in self._ordered_runs(runs)],
        )
        return SourceDetail.model_validate(fields)

    # ---- retry / delete ------------------------------------------------
    def retry_stage(self, source_id: UUID, stage: str) -> SourceDetail:
        source = self._get(source_id)
        if stage not in self.registry or stage not in self.registry.stages_for(source.origin):
            raise InvalidRequestError(
                f"Stage '{stage}' does not apply to this source. "
                "Choose a stage listed on the source page."
            )
        run = self.session.execute(
            select(StageRun).where(StageRun.source_id == source_id, StageRun.stage == stage)
        ).scalar_one_or_none()
        if run is None:
            raise ConflictError(
                f"Stage '{stage}' has not started yet, so it cannot be retried. "
                "Wait for the earlier stages to finish."
            )
        if run.status == StageStatus.DONE:
            raise ConflictError(
                f"Stage '{stage}' already finished successfully. Retry an earlier stage to redo it."
            )
        if run.status in (StageStatus.QUEUED, StageStatus.RUNNING) and rq_job_is_alive(
            run.rq_job_id
        ):
            raise ConflictError(f"Stage '{stage}' is still in progress. Wait for it to finish.")
        # failed, or queued/running with a dead job (worker crashed, Redis flushed): re-run it
        discard_rq_job(run.rq_job_id)
        enqueue_stage(self.session, source_id, stage, deps=self._deps())
        return self.get_detail(source_id)

    def set_language(self, source_id: UUID, language: SourceLanguage) -> SourceDetail:
        """Change the spoken language (FR-TRN-07). Re-runs transcription when it already ran."""
        source = self._get(source_id)
        running = [
            run.stage
            for run in source.stage_runs
            if run.status == StageStatus.RUNNING and rq_job_is_alive(run.rq_job_id)
        ]
        if running:
            raise ConflictError(
                f"Stage '{running[0]}' is running, so the language cannot change now. "
                "Wait for it to finish, then try again."
            )
        run = next((r for r in source.stage_runs if r.stage == TRANSCRIBE_STAGE), None)
        if source.language == language and (run is None or run.status == StageStatus.DONE):
            return self.get_detail(source_id)  # nothing to change
        source.language = language
        self.session.commit()
        queued = (
            run is not None and run.status == StageStatus.QUEUED and rq_job_is_alive(run.rq_job_id)
        )
        if run is not None and not queued:
            # done or failed (or a dead job): replace the transcript using the new language.
            # A queued transcribe reads the language when it starts, so saving is enough.
            discard_rq_job(run.rq_job_id)
            enqueue_stage(self.session, source_id, TRANSCRIBE_STAGE, deps=self._deps())
        return self.get_detail(source_id)

    def delete_source(self, source_id: UUID) -> None:
        source = self._get(source_id)
        job_ids = [run.rq_job_id for run in source.stage_runs]
        self.session.delete(source)
        self.session.commit()
        for job_id in job_ids:
            discard_rq_job(job_id)
        self.storage.delete_source(source_id)
