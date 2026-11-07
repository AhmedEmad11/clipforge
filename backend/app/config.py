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


@lru_cache
def get_settings() -> Settings:
    return Settings()
