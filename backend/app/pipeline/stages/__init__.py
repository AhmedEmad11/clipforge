"""Stage definitions. The order of `register` calls defines the display order."""

from functools import lru_cache

from app.config import Settings, get_settings
from app.core.enums import SourceStatus
from app.pipeline.registry import StageDef, StageRegistry
from app.pipeline.stages import download, extract_audio, probe, transcribe


def build_registry(settings: Settings) -> StageRegistry:
    registry = StageRegistry()
    registry.register(
        StageDef(
            name="download",
            label="Download",
            func=download.run,
            queue="default",
            timeout_s=settings.download_timeout_s,
            max_attempts=3,
            backoff_s=(30, 120),
            next=("probe",),
            running_source_status=SourceStatus.DOWNLOADING,
        )
    )
    registry.register(
        StageDef(
            name="probe",
            label="Probe",
            func=probe.run,
            queue="default",
            timeout_s=settings.probe_timeout_s,
            max_attempts=3,
            backoff_s=(10, 60),
            next=("extract_audio",),
        )
    )
    registry.register(
        StageDef(
            name="extract_audio",
            label="Extract audio",
            func=extract_audio.run,
            queue="default",
            timeout_s=settings.extract_audio_timeout_s,
            max_attempts=3,
            backoff_s=(10, 60),
            next=("transcribe",),
        )
    )
    registry.register(
        StageDef(
            name="transcribe",
            label="Transcribe",
            func=transcribe.run,
            queue="gpu",
            timeout_s=settings.transcribe_timeout_s,
            max_attempts=2,
            backoff_s=(60,),
            # Extension point (Phase 3): next=("detect_highlights",).
            next=(),
        )
    )
    registry.validate()
    return registry


@lru_cache
def get_registry() -> StageRegistry:
    return build_registry(get_settings())
