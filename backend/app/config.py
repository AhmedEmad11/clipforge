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

    # Pipeline (NFR-R2)
    queue_prefix: str = ""  # tests use a unique prefix so they never share queues with workers
    retry_backoff_scale: float = 1.0  # multiplies every retry delay; 0 retries immediately
    download_timeout_s: int = 4 * 3600
    probe_timeout_s: int = 300


@lru_cache
def get_settings() -> Settings:
    return Settings()
