"""Health checks for database, Redis and Ollama."""

from collections.abc import Callable
from typing import Any

from pydantic import BaseModel
from redis import Redis
from sqlalchemy import Engine, text

from app.adapters.llm.base import LLMProvider


class CheckResult(BaseModel):
    ok: bool
    detail: str | None = None


class HealthResponse(BaseModel):
    status: str
    version: str
    checks: dict[str, CheckResult]


def check_database(engine: Engine) -> CheckResult:
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:
        return CheckResult(ok=False, detail=f"{type(exc).__name__}: {exc}"[:200])
    return CheckResult(ok=True)


def check_redis(client: Redis) -> CheckResult:
    try:
        client.ping()
    except Exception as exc:
        return CheckResult(ok=False, detail=f"{type(exc).__name__}: {exc}"[:200])
    return CheckResult(ok=True)


def check_ollama(provider: LLMProvider, model: str) -> CheckResult:
    try:
        models = provider.list_models()
    except Exception as exc:
        return CheckResult(ok=False, detail=f"{type(exc).__name__}: {exc}"[:200])
    if model not in models:
        return CheckResult(ok=False, detail=f"Ollama reachable but model '{model}' is not pulled")
    return CheckResult(ok=True, detail=f"model '{model}' available")


def build_report(version: str, checks: dict[str, Callable[[], CheckResult]]) -> HealthResponse:
    results = {name: fn() for name, fn in checks.items()}
    status = "ok" if all(r.ok for r in results.values()) else "degraded"
    return HealthResponse(status=status, version=version, checks=results)


class QueueInfo(BaseModel):
    name: str
    queued: int
    running: int
    workers: int  # workers listening on this queue; 0 means nothing will pick up its jobs


class OllamaInfo(BaseModel):
    reachable: bool
    url: str
    model: str
    model_present: bool
    detail: str | None = None


class DiskFree(BaseModel):
    path: str
    total_bytes: int
    free_bytes: int


class SystemStatus(BaseModel):
    status: str
    version: str
    checks: dict[str, CheckResult]
    queues: list[QueueInfo]
    disk: DiskFree
    ollama: OllamaInfo
    warnings: list[str]


def queue_info(name: str, queue: Any) -> QueueInfo:
    """Depth and worker presence of one RQ queue. Never raises (Redis may be down)."""
    from rq.registry import StartedJobRegistry
    from rq.worker import Worker

    try:
        return QueueInfo(
            name=name,
            queued=int(queue.count),
            running=int(StartedJobRegistry(queue=queue).count),
            workers=len(Worker.all(queue=queue)),
        )
    except Exception:  # noqa: BLE001
        return QueueInfo(name=name, queued=0, running=0, workers=0)


def ollama_info(provider: LLMProvider, url: str, model: str) -> OllamaInfo:
    try:
        models = provider.list_models()
    except Exception as exc:  # noqa: BLE001
        return OllamaInfo(
            reachable=False,
            url=url,
            model=model,
            model_present=False,
            detail=f"{type(exc).__name__}: {exc}"[:200],
        )
    return OllamaInfo(reachable=True, url=url, model=model, model_present=model in models)


def system_warnings(
    queues: list[QueueInfo], ollama: OllamaInfo, disk: DiskFree, low_disk_bytes: int
) -> list[str]:
    out: list[str] = []
    for q in queues:
        if q.queued and not q.workers:
            out.append(
                f"{q.queued} job(s) wait on the '{q.name}' queue but no worker is running for it. "
                "Start the stack with `make up` and check `make logs`."
            )
    if not ollama.reachable:
        out.append(
            "Ollama is not reachable. Highlight detection and hook alternatives need it; start "
            "Ollama on the host and check the URL in Settings."
        )
    elif not ollama.model_present:
        out.append(f"Ollama does not have '{ollama.model}'. Run `ollama pull {ollama.model}`.")
    if disk.total_bytes and disk.free_bytes < low_disk_bytes:
        out.append(
            f"Only {disk.free_bytes / 1024**3:.1f} GiB free on the media volume. Clean up "
            "intermediates in Disk usage, or free space on the drive that holds the Docker data."
        )
    return out
