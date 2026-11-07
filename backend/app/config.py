"""Application settings (environment prefix CLIPFORGE_)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.enums import SourceLanguage


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CLIPFORGE_", env_file=".env", extra="ignore")

    env: str = "dev"
    log_level: str = "INFO"
    database_url: str = "postgresql+psycopg://clipforge:clipforge@postgres:5432/clipforge"
    redis_url: str = "redis://redis:6379/0"
    ollama_url: str = "http://localhost:11434"
    ollama_model: str = "gemma4:12b"
    media_dir: str = "/data/media"
    cors_origins: list[str] = ["http://localhost:3000"]

    # Sources (FR-SRC-01/02, NFR-S3)
    max_source_bytes: int = 10 * 1024**3
    upload_chunk_bytes: int = 8 * 1024**2
    max_chunk_bytes: int = 64 * 1024**2
    allow_private_urls: bool = False  # tests only: lets the downloader reach localhost

    # Inbox and output folders (FR-SRC-07..09, FR-REV-09). Inbox must be on the same mount as
    # media_dir (not just the same disk) so import is a rename, not a copy.
    inbox_dir: str = "/data/inbox"
    output_dir: str = "/data/output"
    inbox_poll_s: float = 5.0
    inbox_stable_s: float = 10.0  # size and mtime unchanged for this long before import
    inbox_host_hint: str = "~/ClipForge/inbox"  # shown in the UI only

    # Pipeline (NFR-R2)
    queue_prefix: str = ""  # tests use a unique prefix so they never share queues with workers
    retry_backoff_scale: float = 1.0  # multiplies every retry delay; 0 retries immediately
    download_timeout_s: int = 4 * 3600
    probe_timeout_s: int = 300
    extract_audio_timeout_s: int = 3600
    transcribe_timeout_s: int = 3 * 3600

    # Transcription (FR-TRN-02/03/06/09). Models are cached under models_dir/whisper so the
    # ~1.6 GB large-v3-turbo download happens once.
    models_dir: str = "/data/models"
    whisper_device: str = "auto"  # auto | cuda | cpu
    whisper_model: str = "large-v3-turbo"
    whisper_cpu_model: str = "small"  # used when auto falls back to CPU
    whisper_compute_type: str = "auto"  # auto: float16 on cuda, int8 on cpu
    whisper_beam_size: int = 5
    whisper_vad: bool = True
    # Language is chosen per source, never auto-detected (FR-TRN-06); used when none is given.
    default_language: SourceLanguage = SourceLanguage.EN


@lru_cache
def get_settings() -> Settings:
    return Settings()
