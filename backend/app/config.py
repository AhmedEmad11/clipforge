"""Application settings (environment prefix CLIPFORGE_)."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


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


@lru_cache
def get_settings() -> Settings:
    return Settings()
