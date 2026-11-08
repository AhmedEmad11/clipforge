"""Disk usage per source and cleanup of regenerable intermediates (NFR-R3)."""

import contextlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core.diskusage import CATEGORIES, classify
from app.core.render_plan import RenderStatus
from app.models.clip import Clip, ClipVersion
from app.models.source import Source
from app.models.stage_run import StageRun
from app.schemas.system import (
    CleanupResult,
    DiskBreakdown,
    DiskReport,
    SourceDisk,
    VolumeInfo,
)
from app.services.clips import current_version
from app.services.errors import ConflictError, NotFoundError

AUDIO_NAME = "audio.wav"


def tree_size(path: Path) -> int:
    total = 0
    for dirpath, _dirs, files in os.walk(path):
        for name in files:
            with contextlib.suppress(OSError):
                total += (Path(dirpath) / name).stat().st_size
    return total


def breakdown(source_dir: Path) -> dict[str, int]:
    sizes = dict.fromkeys(CATEGORIES, 0)
    for dirpath, _dirs, files in os.walk(source_dir):
        rel_dir = Path(dirpath).relative_to(source_dir).parts
        for name in files:
            with contextlib.suppress(OSError):
                size = (Path(dirpath) / name).stat().st_size
                sizes[classify((*rel_dir, name))] += size
    return sizes


def _fields(sizes: dict[str, int]) -> dict[str, int]:
    return {
        "original_bytes": sizes["original"],
        "audio_bytes": sizes["audio"],
        "signals_bytes": sizes["signals"],
        "renders_bytes": sizes["renders"],
        "other_bytes": sizes["other"],
        "total_bytes": sum(sizes.values()),
    }


def source_label(source: Source) -> str:
    return source.original_filename or source.url or str(source.id)


@dataclass
class DiskService:
    session: Session
    settings: Settings
    storage: StorageBackend

    def _old_versions(self, source_id: UUID) -> list[ClipVersion]:
        """Versions that are not the clip's current one and are not rendering."""
        out: list[ClipVersion] = []
        clips = self.session.scalars(select(Clip).where(Clip.source_id == source_id))
        for clip in clips:
            current = current_version(clip)
            out.extend(
                v
                for v in clip.versions
                if v is not current
                and v.render_status not in (RenderStatus.QUEUED, RenderStatus.RUNNING)
            )
        return out

    def _version_bytes(self, versions: list[ClipVersion]) -> int:
        total = 0
        for v in versions:
            for rel in (v.output_path, v.thumbnail_path):
                if rel:
                    with contextlib.suppress(OSError, ValueError):
                        total += self.storage.resolve(rel).stat().st_size
        return total

    def report(self) -> DiskReport:
        rows: list[SourceDisk] = []
        totals = dict.fromkeys(CATEGORIES, 0)
        for source in self.session.scalars(select(Source).order_by(Source.created_at.desc())):
            sizes = breakdown(self.storage.source_dir(source.id))
            for key, value in sizes.items():
                totals[key] += value
            rows.append(
                SourceDisk(
                    source_id=source.id,
                    name=source_label(source),
                    old_versions_bytes=self._version_bytes(self._old_versions(source.id)),
                    reclaimable_bytes=sizes["audio"],
                    **_fields(sizes),
                )
            )
        media = Path(self.settings.media_dir)
        probe = media if media.exists() else Path(self.settings.media_dir).parent
        try:
            usage = shutil.disk_usage(probe)
            volume = VolumeInfo(
                path=str(media),
                total_bytes=usage.total,
                used_bytes=usage.used,
                free_bytes=usage.free,
            )
        except OSError:
            volume = VolumeInfo(path=str(media), total_bytes=0, used_bytes=0, free_bytes=0)
        return DiskReport(
            volume=volume,
            totals=DiskBreakdown(**_fields(totals)),
            output_bytes=tree_size(Path(self.settings.output_dir)),
            sources=rows,
        )

    def _busy_reason(self, source_id: UUID) -> str | None:
        runs = self.session.scalars(
            select(StageRun).where(
                StageRun.source_id == source_id, StageRun.status.in_(("queued", "running"))
            )
        ).all()
        if runs:
            return f"the {runs[0].stage.replace('_', ' ')} stage is {runs[0].status}"
        busy = self.session.scalars(
            select(ClipVersion)
            .join(Clip, Clip.id == ClipVersion.clip_id)
            .where(
                Clip.source_id == source_id,
                ClipVersion.render_status.in_((RenderStatus.QUEUED, RenderStatus.RUNNING)),
            )
        ).first()
        if busy:
            return f"a clip render is {busy.render_status}"
        return None

    def cleanup(self, source_id: UUID, *, include_old_versions: bool) -> CleanupResult:
        if self.session.get(Source, source_id) is None:
            raise NotFoundError("This source no longer exists. Reload the list.")
        reason = self._busy_reason(source_id)
        if reason:
            raise ConflictError(
                f"Cleanup refused: {reason}. Wait for it to finish, then run Clean up again."
            )
        freed = 0
        notes: list[str] = []
        removed_audio = False
        directory = self.storage.source_dir(source_id)
        for name in (AUDIO_NAME, "audio.tmp.wav"):
            path = directory / name
            if path.is_file():
                with contextlib.suppress(OSError):
                    size = path.stat().st_size
                    path.unlink()
                    freed += size
                    removed_audio = removed_audio or name == AUDIO_NAME
        if removed_audio:
            notes.append(
                "The extracted audio was removed. Transcribe or Analyze audio recreate it "
                "automatically when needed."
            )
        removed_versions = 0
        if include_old_versions:
            for version in self._old_versions(source_id):
                freed += self._version_bytes([version])
                paths = [version.output_path, version.thumbnail_path]
                self.session.delete(version)
                removed_versions += 1
                self.session.flush()
                for rel in paths:
                    if rel:
                        with contextlib.suppress(OSError, ValueError):
                            self.storage.resolve(rel).unlink()
            self.session.commit()
            if removed_versions:
                notes.append(
                    f"{removed_versions} older render version(s) were deleted. The current "
                    "render of every clip and the files in the output folder were kept."
                )
        return CleanupResult(
            source_id=source_id,
            freed_bytes=freed,
            removed_audio=removed_audio,
            removed_versions=removed_versions,
            notes=notes,
        )
