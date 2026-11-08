from uuid import UUID

from pydantic import BaseModel


class DiskBreakdown(BaseModel):
    original_bytes: int = 0
    audio_bytes: int = 0
    signals_bytes: int = 0
    renders_bytes: int = 0
    other_bytes: int = 0
    total_bytes: int = 0


class SourceDisk(DiskBreakdown):
    source_id: UUID
    name: str
    old_versions_bytes: int  # renders of versions that are not the clip's current one
    reclaimable_bytes: int  # what a plain cleanup frees (the extracted audio)


class VolumeInfo(BaseModel):
    path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int


class DiskReport(BaseModel):
    volume: VolumeInfo
    totals: DiskBreakdown
    output_bytes: int  # kept clips copied to the output folder (never touched by cleanup)
    sources: list[SourceDisk]


class CleanupRequest(BaseModel):
    include_old_versions: bool = False


class CleanupResult(BaseModel):
    source_id: UUID
    freed_bytes: int
    removed_audio: bool
    removed_versions: int
    notes: list[str]
