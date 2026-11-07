import functools
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from redis import Redis
from rq import Queue, SimpleWorker

from app.config import get_settings
from app.main import create_app
from app.queue import get_redis

PERMISSION = {"permission_type": "own_content", "permission_note": "my own channel"}


def make_client() -> TestClient:
    return TestClient(create_app())


def run_worker() -> None:
    """Run every queued job (including ones enqueued meanwhile) in this process."""
    conn: Redis = get_redis()
    prefix = get_settings().queue_prefix
    queues = [Queue(prefix + name, connection=conn) for name in ("default", "gpu")]
    SimpleWorker(queues, connection=conn).work(burst=True)


def upload(client: TestClient, data: bytes, filename: str = "clip.mp4", chunk: int = 7000) -> str:
    body = {"filename": filename, "size_bytes": len(data), **PERMISSION}
    created = client.post("/api/sources/uploads", json=body)
    assert created.status_code == 201, created.text
    source_id: str = created.json()["source_id"]
    offset = 0
    while offset < len(data):
        part = data[offset : offset + chunk]
        res = client.put(
            f"/api/sources/{source_id}/upload",
            params={"offset": offset},
            content=part,
            headers={"content-type": "application/octet-stream"},
        )
        assert res.status_code == 200, res.text
        offset += len(part)
    return source_id


def stage(detail: dict[str, Any], name: str) -> dict[str, Any]:
    return next(s for s in detail["stages"] if s["stage"] == name)


@contextmanager
def serve_directory(directory: Path) -> Iterator[str]:
    class Quiet(SimpleHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            return

    handler = functools.partial(Quiet, directory=str(directory))
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}"
    finally:
        server.shutdown()
        server.server_close()
