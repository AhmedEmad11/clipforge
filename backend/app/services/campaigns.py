"""Campaigns: CRUD, rules files, watermark and the Gemma checklist draft (FR-CMP-01..05, 12)."""

import contextlib
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core import campaigns as cr
from app.core.campaign_rules import Checklist as CoreChecklist
from app.core.campaign_rules import parse_checklist
from app.core.uploads import UploadError, validate_filename
from app.models.campaign import Campaign, CampaignFile
from app.models.source import Source
from app.schemas.campaigns import (
    CampaignCreate,
    CampaignFileOut,
    CampaignOut,
    CampaignPatch,
    CampaignSummary,
    Checklist,
    WatermarkOut,
    WatermarkSettingsIn,
    WatermarkSettingsOut,
)
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

NOT_FOUND = "Campaign not found. It may have been deleted; reload the list."


def _invalid(exc: Exception) -> InvalidRequestError:
    return InvalidRequestError(str(exc))


def find_by_name(session: Session, name: str) -> Campaign | None:
    return session.scalars(
        select(Campaign).where(func.lower(Campaign.name) == name.strip().lower())
    ).first()


def get_or_create_by_name(session: Session, name: str) -> Campaign:
    """The campaign called `name` (any case); created active with empty rules when missing
    (FR-CMP-04). Flushes, never commits. Safe against two scanners creating it at once."""
    cleaned = cr.clean_campaign_name(name)
    existing = find_by_name(session, cleaned)
    if existing is not None:
        return existing
    campaign = Campaign(name=cleaned, status="active", checklist={})
    try:
        with session.begin_nested():
            session.add(campaign)
            session.flush()
    except IntegrityError:
        found = find_by_name(session, cleaned)
        if found is None:
            raise
        return found
    return campaign


def watermark_settings_out(c: Campaign) -> WatermarkSettingsOut:
    return WatermarkSettingsOut(
        position=c.watermark_position,
        width_pct=c.watermark_width_pct,
        opacity=c.watermark_opacity,
        margin_px=c.watermark_margin_px,
    )


def campaign_checklist(c: Campaign | None) -> CoreChecklist | None:
    return parse_checklist(c.checklist) if c is not None else None


def file_out(f: CampaignFile) -> CampaignFileOut:
    return CampaignFileOut(
        id=f.id,
        campaign_id=f.campaign_id,
        filename=f.filename,
        content_type=f.content_type,
        size_bytes=f.size_bytes,
        has_text=f.extracted_text is not None,
        text_chars=len(f.extracted_text or ""),
        download_url=f"/api/campaigns/{f.campaign_id}/files/{f.id}/download",
        created_at=f.created_at,
    )


def prompt_rules(campaign: Campaign, max_chars: int) -> str:
    """Rules text plus extracted file text, cut to the prompt budget (FR-CMP-08)."""
    return cr.rules_block(
        campaign.name,
        campaign.rules_text,
        [(f.filename, f.extracted_text or "") for f in campaign.files],
        max_chars,
    )


@dataclass
class CampaignService:
    session: Session
    settings: Settings
    storage: StorageBackend

    # ---- helpers -------------------------------------------------------
    def _get(self, campaign_id: UUID) -> Campaign:
        campaign = self.session.get(Campaign, campaign_id)
        if campaign is None:
            raise NotFoundError(NOT_FOUND)
        return campaign

    def get(self, campaign_id: UUID) -> Campaign:
        return self._get(campaign_id)

    def _source_count(self, campaign_id: UUID) -> int:
        return int(
            self.session.scalar(
                select(func.count(Source.id)).where(Source.campaign_id == campaign_id)
            )
            or 0
        )

    def _summary_fields(self, c: Campaign, sources: int) -> dict[str, Any]:
        return {
            "id": c.id,
            "name": c.name,
            "link": c.link,
            "deadline": c.deadline,
            "status": c.status,
            "source_count": sources,
            "file_count": len(c.files),
            "has_watermark": c.watermark_path is not None,
            "created_at": c.created_at,
        }

    def _watermark_out(self, c: Campaign) -> WatermarkOut:
        return WatermarkOut(
            present=c.watermark_path is not None,
            filename=c.watermark_filename,
            url=f"/api/campaigns/{c.id}/watermark/image" if c.watermark_path else None,
            settings=watermark_settings_out(c),
        )

    def out(self, c: Campaign) -> CampaignOut:
        return CampaignOut(
            **self._summary_fields(c, self._source_count(c.id)),
            notes=c.notes,
            rules_text=c.rules_text,
            checklist=Checklist.model_validate(c.checklist or {}),
            watermark=self._watermark_out(c),
            files=[file_out(f) for f in c.files],
            updated_at=c.updated_at,
        )

    def _unique_name(self, name: str, *, except_id: UUID | None = None) -> str:
        try:
            cleaned = cr.clean_campaign_name(name)
        except cr.CampaignError as exc:
            raise _invalid(exc) from exc
        other = find_by_name(self.session, cleaned)
        if other is not None and other.id != except_id:
            raise ConflictError(
                f"A campaign named '{other.name}' already exists (names ignore capitals). "
                "Pick another name or open that campaign."
            )
        return cleaned

    @staticmethod
    def _link(value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        try:
            return cr.validate_campaign_link(value)
        except cr.CampaignError as exc:
            raise _invalid(exc) from exc

    # ---- CRUD (FR-CMP-01) ----------------------------------------------
    def list(self, status: str | None = None) -> list[CampaignSummary]:
        stmt = select(Campaign).order_by(Campaign.status, func.lower(Campaign.name))
        if status:
            stmt = stmt.where(Campaign.status == status)
        rows = list(self.session.scalars(stmt))
        counts = {
            row[0]: int(row[1])
            for row in self.session.execute(
                select(Source.campaign_id, func.count(Source.id))
                .where(Source.campaign_id.is_not(None))
                .group_by(Source.campaign_id)
            )
        }
        return [CampaignSummary(**self._summary_fields(c, counts.get(c.id, 0))) for c in rows]

    def get_out(self, campaign_id: UUID) -> CampaignOut:
        return self.out(self._get(campaign_id))

    def create(self, body: CampaignCreate) -> CampaignOut:
        campaign = Campaign(
            name=self._unique_name(body.name),
            link=self._link(body.link),
            deadline=body.deadline,
            status=body.status,
            notes=(body.notes or "").strip() or None,
            rules_text=(body.rules_text or "").strip() or None,
            checklist=body.checklist.model_dump() if body.checklist else {},
        )
        self.session.add(campaign)
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ConflictError(
                "A campaign with this name already exists (names ignore capitals). "
                "Pick another name."
            ) from exc
        return self.out(campaign)

    def update(self, campaign_id: UUID, body: CampaignPatch) -> CampaignOut:
        c = self._get(campaign_id)
        sent = body.model_fields_set
        if "name" in sent and body.name is not None:
            c.name = self._unique_name(body.name, except_id=c.id)
        if "link" in sent:
            c.link = self._link(body.link)
        if "deadline" in sent:
            c.deadline = body.deadline
        if "status" in sent and body.status is not None:
            c.status = body.status
        if "notes" in sent:
            c.notes = (body.notes or "").strip() or None
        if "rules_text" in sent:
            c.rules_text = (body.rules_text or "").strip() or None
        if "checklist" in sent:
            c.checklist = body.checklist.model_dump() if body.checklist else {}
        try:
            self.session.commit()
        except IntegrityError as exc:
            self.session.rollback()
            raise ConflictError(
                "A campaign with this name already exists (names ignore capitals). "
                "Pick another name."
            ) from exc
        return self.out(c)

    def delete(self, campaign_id: UUID) -> None:
        c = self._get(campaign_id)
        linked = self._source_count(c.id)
        if linked:
            raise ConflictError(
                f"{linked} video{'s are' if linked != 1 else ' is'} linked to this campaign, so "
                "it cannot be deleted. Set it to Ended instead, or move those videos to "
                "another campaign first."
            )
        self.session.delete(c)
        self.session.commit()
        self.storage.delete_campaign(campaign_id)

    # ---- rules files (FR-CMP-02) ----------------------------------------
    def add_file(self, campaign_id: UUID, filename: str, data: bytes) -> CampaignFileOut:
        c = self._get(campaign_id)
        try:
            name, ext = validate_filename(filename, cr.RULE_FILE_EXTENSIONS)
            cr.validate_size(len(data), cr.MAX_RULE_FILE_BYTES, "file")
            cr.check_file_signature(ext, data)
        except (UploadError, cr.CampaignError) as exc:
            raise _invalid(exc) from exc
        file_id = uuid.uuid4()
        path = self.storage.campaign_dir(c.id) / "files" / f"{file_id}{ext}"
        self.storage.atomic_write_bytes(path, data)
        row = CampaignFile(
            id=file_id,
            campaign_id=c.id,
            filename=name,
            content_type=cr.content_type_for(ext),
            size_bytes=len(data),
            path=self.storage.relative(path),
            extracted_text=cr.extract_text(data) if ext in cr.TEXT_EXTENSIONS else None,
        )
        self.session.add(row)
        try:
            self.session.commit()
        except BaseException:
            self.session.rollback()
            with contextlib.suppress(OSError):
                path.unlink()
            raise
        return file_out(row)

    def _file(self, campaign_id: UUID, file_id: UUID) -> CampaignFile:
        row = self.session.get(CampaignFile, file_id)
        if row is None or row.campaign_id != campaign_id:
            raise NotFoundError("File not found. It may have been removed; reload the campaign.")
        return row

    def file_path(self, campaign_id: UUID, file_id: UUID) -> tuple[Path, str, str]:
        row = self._file(campaign_id, file_id)
        try:
            path = self.storage.resolve(row.path)
        except ValueError as exc:
            raise NotFoundError("The file is missing on disk. Upload it again.") from exc
        if not path.is_file():
            raise NotFoundError("The file is missing on disk. Upload it again.")
        return path, row.filename, row.content_type

    def delete_file(self, campaign_id: UUID, file_id: UUID) -> None:
        row = self._file(campaign_id, file_id)
        rel = row.path
        self.session.delete(row)
        self.session.commit()
        with contextlib.suppress(OSError, ValueError):
            self.storage.resolve(rel).unlink()

    # ---- watermark (FR-CMP-05) ------------------------------------------
    def set_watermark(self, campaign_id: UUID, filename: str, data: bytes) -> CampaignOut:
        c = self._get(campaign_id)
        try:
            name, ext = validate_filename(filename, cr.WATERMARK_EXTENSIONS)
            cr.validate_size(len(data), cr.MAX_WATERMARK_BYTES, "watermark image")
            cr.check_file_signature(ext, data)
        except (UploadError, cr.CampaignError) as exc:
            raise _invalid(exc) from exc
        directory = self.storage.campaign_dir(c.id)
        path = directory / f"watermark{ext}"
        old = c.watermark_path
        self.storage.atomic_write_bytes(path, data)
        c.watermark_path = self.storage.relative(path)
        c.watermark_filename = name
        self.session.commit()
        if old and old != c.watermark_path:
            with contextlib.suppress(OSError, ValueError):
                self.storage.resolve(old).unlink()
        return self.out(c)

    def update_watermark(self, campaign_id: UUID, body: WatermarkSettingsIn) -> CampaignOut:
        c = self._get(campaign_id)
        merged = cr.WatermarkSettings(
            position=body.position or c.watermark_position,
            width_pct=body.width_pct if body.width_pct is not None else c.watermark_width_pct,
            opacity=body.opacity if body.opacity is not None else c.watermark_opacity,
            margin_px=body.margin_px if body.margin_px is not None else c.watermark_margin_px,
        )
        try:
            merged.validate()
        except cr.CampaignError as exc:
            raise _invalid(exc) from exc
        c.watermark_position = merged.position
        c.watermark_width_pct = merged.width_pct
        c.watermark_opacity = merged.opacity
        c.watermark_margin_px = merged.margin_px
        self.session.commit()
        return self.out(c)

    def delete_watermark(self, campaign_id: UUID) -> CampaignOut:
        c = self._get(campaign_id)
        old = c.watermark_path
        c.watermark_path = None
        c.watermark_filename = None
        self.session.commit()
        if old:
            with contextlib.suppress(OSError, ValueError):
                self.storage.resolve(old).unlink()
        return self.out(c)

    def watermark_file(self, campaign_id: UUID) -> tuple[Path, str]:
        c = self._get(campaign_id)
        if not c.watermark_path:
            raise NotFoundError("This campaign has no watermark. Upload one first.")
        try:
            path = self.storage.resolve(c.watermark_path)
        except ValueError as exc:
            raise NotFoundError("The watermark file is missing. Upload it again.") from exc
        if not path.is_file():
            raise NotFoundError("The watermark file is missing. Upload it again.")
        return path, cr.content_type_for(path.suffix)
