import shutil
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue, Worker
from sqlalchemy import create_engine, inspect

from app.main import create_app
from app.workers.jobs import ping

pytestmark = pytest.mark.integration

BACKEND = Path(__file__).resolve().parents[2]


def _alembic(url: str) -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    cfg.attributes["url"] = url
    return cfg


def test_alembic_up_down(database_url: str) -> None:
    cfg = _alembic(database_url)
    engine = create_engine(database_url)
    command.upgrade(cfg, "head")
    tables = set(inspect(engine).get_table_names())
    assert {"app_meta", "sources", "stage_runs"} <= tables
    assert {"transcript_segments", "transcript_words"} <= tables
    command.downgrade(cfg, "0003")
    tables = set(inspect(engine).get_table_names())
    assert not {"transcript_segments", "transcript_words"} & tables
    assert "transcript_model" not in {c["name"] for c in inspect(engine).get_columns("sources")}
    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0001")
    tables = set(inspect(engine).get_table_names())
    assert "app_meta" in tables
    assert not {"sources", "stage_runs"} & tables
    command.downgrade(cfg, "base")
    assert "app_meta" not in inspect(engine).get_table_names()
    command.upgrade(cfg, "head")
    engine.dispose()


def test_health_db_and_redis(
    monkeypatch: pytest.MonkeyPatch, database_url: str, redis_url: str
) -> None:
    monkeypatch.setenv("CLIPFORGE_DATABASE_URL", database_url)
    monkeypatch.setenv("CLIPFORGE_REDIS_URL", redis_url)
    monkeypatch.setenv("CLIPFORGE_OLLAMA_URL", "http://127.0.0.1:1")
    from app.config import get_settings
    from app.db import get_engine
    from app.queue import get_redis

    for fn in (get_settings, get_engine, get_redis):
        fn.cache_clear()
    body = TestClient(create_app()).get("/api/health").json()
    assert body["checks"]["database"]["ok"] is True
    assert body["checks"]["redis"]["ok"] is True
    assert body["checks"]["ollama"]["ok"] is False
    assert body["status"] == "degraded"


def test_ping_round_trip(redis_url: str) -> None:
    conn = Redis.from_url(redis_url)
    queue = Queue("test-ping", connection=conn)
    job = queue.enqueue(ping, "hello")
    Worker([queue], connection=conn).work(burst=True)
    result = job.latest_result()
    assert job.is_finished
    assert result is not None
    value = job.return_value()
    assert value is not None
    assert value["payload"] == "hello"
    assert value["worker"]
    if shutil.which("ffmpeg"):
        assert "ffmpeg version" in value["ffmpeg"]
