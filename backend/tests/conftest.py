import os
import uuid
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.config import Settings

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def database_url() -> Iterator[str]:
    """URL of a throwaway database on the configured Postgres server (never the real one)."""
    base = os.environ.get("CLIPFORGE_TEST_DATABASE_URL") or Settings().database_url
    name = f"clipforge_test_{uuid.uuid4().hex[:10]}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(base).set(database=name).render_as_string(hide_password=False)
    yield url
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
def redis_url() -> str:
    return os.environ.get("CLIPFORGE_TEST_REDIS_URL") or Settings().redis_url


@pytest.fixture
def fixture_dir() -> Path:
    return FIXTURES


@pytest.fixture
def tiny_mp4() -> bytes:
    return (FIXTURES / "tiny.mp4").read_bytes()


@pytest.fixture
def ffprobe_json() -> str:
    return (FIXTURES / "tiny.ffprobe.json").read_text()


def clear_caches() -> None:
    from app.config import get_settings
    from app.db import get_engine
    from app.pipeline.stages import get_registry
    from app.queue import get_redis

    for fn in (get_settings, get_engine, get_redis, get_registry):
        fn.cache_clear()


@pytest.fixture
def app_env(
    monkeypatch: pytest.MonkeyPatch, database_url: str, redis_url: str, tmp_path: Path
) -> Iterator[Path]:
    """Point the app at a scratch DB, the test Redis (private queue prefix) and a temp media dir."""
    from alembic import command
    from alembic.config import Config

    prefix = f"t{uuid.uuid4().hex[:8]}-"
    media = tmp_path / "media"
    media.mkdir()
    monkeypatch.setenv("CLIPFORGE_DATABASE_URL", database_url)
    monkeypatch.setenv("CLIPFORGE_REDIS_URL", redis_url)
    monkeypatch.setenv("CLIPFORGE_MEDIA_DIR", str(media))
    monkeypatch.setenv("CLIPFORGE_QUEUE_PREFIX", prefix)
    monkeypatch.setenv("CLIPFORGE_RETRY_BACKOFF_SCALE", "0")
    clear_caches()

    backend = Path(__file__).resolve().parents[1]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    cfg.attributes["url"] = database_url
    command.upgrade(cfg, "head")

    yield media

    from rq import Queue

    from app.db import get_engine
    from app.queue import get_redis

    conn = get_redis()
    for name in ("default", "gpu", "render"):
        Queue(prefix + name, connection=conn).delete(delete_jobs=True)
    get_engine().dispose()
    clear_caches()
