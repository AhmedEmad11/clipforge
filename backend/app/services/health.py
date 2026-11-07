"""Health checks for database, Redis and Ollama."""

from collections.abc import Callable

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
