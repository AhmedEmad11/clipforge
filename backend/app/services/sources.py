"""Use-cases for sources: upload, URL ingest, listing, retry, delete (FR-SRC-01..06)."""

import contextlib
import os
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.network import validate_public_url
from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core import campaigns as cr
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
from app.models.campaign import Campaign
from app.models.source import Source
from app.models.stage_run import StageRun
from app.pipeline.registry import ENTRY_STAGES, StageRegistry
from app.pipeline.runner import RunnerDeps, enqueue_stage
from app.queue import discard_rq_job, rq_job_is_alive
from app.schemas.campaigns import WatermarkOut, WatermarkSettingsIn, WatermarkSettingsOut
from app.schemas.sources import (
    SourceDetail,
    SourcePatch,
    SourceSummary,
    StageRunOut,
    UploadCreate,
    UploadState,
    UrlSourceCreate,
)
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

TRANSCRIBE_STAGE = "transcribe"


_NewSource = UploadCreate | UrlSourceCreate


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

    # ---- campaign link (FR-CMP-04, FR-CMP-06) -----------------------------
    def _campaign(self, campaign_id: UUID) -> Campaign:
        campaign = self.session.get(Campaign, campaign_id)
        if campaign is None:
            raise InvalidRequestError(
                "That campaign does not exist. Reload the campaign list and pick one."
            )
        return campaign

    def _new_campaign_fields(self, body: _NewSource) -> dict[str, object]:
        """Campaign, note and watermark fields shared by upload and URL creation."""
        campaign = self._campaign(body.campaign_id) if body.campaign_id else None
        note = body.permission_note or (campaign.name if campaign else None)
        if note is None:
            raise InvalidRequestError(
                "A permission note is required. Say where you got the right to use this video."
            )
        mode = body.watermark_mode or "campaign"
        fields: dict[str, object] = {
            "campaign_id": campaign.id if campaign else None,
            "permission_note": note,
            "watermark_mode": mode,
        }
        if body.watermark_settings is not None:
            fields["custom_watermark_settings"] = self._merge_settings(
                None, body.watermark_settings
            )
        return fields

    @staticmethod
    def _merge_settings(
        current: dict[str, object] | None, patch: WatermarkSettingsIn
    ) -> dict[str, object]:
        base = cr.WatermarkSettings()
        cur = current or {}
        merged = cr.WatermarkSettings(
            position=patch.position or str(cur.get("position", base.position)),
            width_pct=patch.width_pct
            if patch.width_pct is not None
            else float(cur.get("width_pct", base.width_pct)),  # type: ignore[arg-type]
            opacity=patch.opacity
            if patch.opacity is not None
            else float(cur.get("opacity", base.opacity)),  # type: ignore[arg-type]
            margin_px=patch.margin_px
            if patch.margin_px is not None
            else int(cur.get("margin_px", base.margin_px)),  # type: ignore[call-overload]
        )
        try:
            merged.validate()
        except cr.CampaignError as exc:
            raise InvalidRequestError(str(exc)) from exc
        return {
            "position": merged.position,
            "width_pct": merged.width_pct,
            "opacity": merged.opacity,
            "margin_px": merged.margin_px,
        }

    def update_source(self, source_id: UUID, body: SourcePatch) -> SourceDetail:
        source = self._get(source_id)
        sent = body.model_fields_set
        if "campaign_id" in sent:
            source.campaign_id = self._campaign(body.campaign_id).id if body.campaign_id else None
        if "watermark_mode" in sent and body.watermark_mode is not None:
            source.watermark_mode = body.watermark_mode
        if "watermark_settings" in sent and body.watermark_settings is not None:
            source.custom_watermark_settings = self._merge_settings(
                source.custom_watermark_settings, body.watermark_settings
            )
        if "permission_note" in sent and body.permission_note is not None:
            source.permission_note = body.permission_note
        self.session.commit()
        return self.get_detail(source_id)

    def set_custom_watermark(self, source_id: UUID, filename: str, data: bytes) -> SourceDetail:
        source = self._get(source_id)
        try:
            name, ext = validate_filename(filename, cr.WATERMARK_EXTENSIONS)
            cr.validate_size(len(data), cr.MAX_WATERMARK_BYTES, "watermark image")
            cr.check_file_signature(ext, data)
        except (UploadError, cr.CampaignError) as exc:
            raise InvalidRequestError(str(exc)) from exc
        path = self.storage.ensure_source_dir(source_id) / f"watermark{ext}"
        old = source.custom_watermark_path
        self.storage.atomic_write_bytes(path, data)
        source.custom_watermark_path = self.storage.relative(path)
        source.custom_watermark_filename = name
        source.watermark_mode = "custom"
        self.session.commit()
        if old and old != source.custom_watermark_path:
            with contextlib.suppress(OSError, ValueError):
                self.storage.resolve(old).unlink()
        return self.get_detail(source_id)

    def delete_custom_watermark(self, source_id: UUID) -> SourceDetail:
        source = self._get(source_id)
        old = source.custom_watermark_path
        source.custom_watermark_path = None
        source.custom_watermark_filename = None
        if source.watermark_mode == "custom":
            source.watermark_mode = "campaign"
        self.session.commit()
        if old:
            with contextlib.suppress(OSError, ValueError):
                self.storage.resolve(old).unlink()
        return self.get_detail(source_id)

    def custom_watermark_file(self, source_id: UUID) -> tuple[Path, str]:
        source = self._get(source_id)
        if not source.custom_watermark_path:
            raise NotFoundError("This video has no watermark of its own. Upload one first.")
        try:
            path = self.storage.resolve(source.custom_watermark_path)
        except ValueError as exc:
            raise NotFoundError("The watermark file is missing. Upload it again.") from exc
        if not path.is_file():
            raise NotFoundError("The watermark file is missing. Upload it again.")
        return path, cr.content_type_for(path.suffix)

    def _custom_watermark_out(self, source: Source) -> WatermarkOut:
        s = source.custom_watermark_settings or {}
        base = WatermarkSettingsOut()
        return WatermarkOut(
            present=source.custom_watermark_path is not None,
            filename=source.custom_watermark_filename,
            url=f"/api/sources/{source.id}/watermark/image"
            if source.custom_watermark_path
            else None,
            settings=WatermarkSettingsOut(
                position=s.get("position", base.position),
                width_pct=s.get("width_pct", base.width_pct),
                opacity=s.get("opacity", base.opacity),
                margin_px=s.get("margin_px", base.margin_px),
            ),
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
            language=body.language or self.settings.default_language,
            status=SourceStatus.UPLOADING,
            **self._new_campaign_fields(body),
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
            language=body.language or self.settings.default_language,
            status=SourceStatus.DOWNLOADING,
            **self._new_campaign_fields(body),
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

    def _summary_fields(
        self, source: Source, runs: list[StageRun], campaign_name: str | None = None
    ) -> dict[str, object]:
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
            "campaign_id": source.campaign_id,
            "campaign_name": campaign_name,
            "watermark_mode": source.watermark_mode,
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
        sources = list(
            self.session.execute(select(Source).order_by(Source.created_at.desc())).scalars()
        )
        names = {row[0]: row[1] for row in self.session.execute(select(Campaign.id, Campaign.name))}
        return [
            SourceSummary.model_validate(
                self._summary_fields(
                    s, list(s.stage_runs), names.get(s.campaign_id) if s.campaign_id else None
                )
            )
            for s in sources
        ]

    def get_detail(self, source_id: UUID) -> SourceDetail:
        source = self._get(source_id)
        self.session.refresh(source)
        runs = list(source.stage_runs)
        for run in runs:
            self.session.refresh(run)
        campaign = self.session.get(Campaign, source.campaign_id) if source.campaign_id else None
        fields = self._summary_fields(source, runs, campaign.name if campaign else None)
        fields.update(
            permission_note=source.permission_note,
            custom_watermark=self._custom_watermark_out(source),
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
