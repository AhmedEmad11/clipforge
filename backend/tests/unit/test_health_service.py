from unittest.mock import MagicMock

from app.services import health as h


class FakeLLM:
    def __init__(self, models: list[str] | None = None, fail: bool = False) -> None:
        self.models = models or []
        self.fail = fail

    def list_models(self) -> list[str]:
        if self.fail:
            raise ConnectionError("refused")
        return self.models


def test_ollama_ok() -> None:
    assert h.check_ollama(FakeLLM(["gemma4:12b"]), "gemma4:12b").ok


def test_ollama_model_missing() -> None:
    r = h.check_ollama(FakeLLM(["x"]), "gemma4:12b")
    assert not r.ok
    assert r.detail is not None and "not pulled" in r.detail


def test_ollama_unreachable() -> None:
    r = h.check_ollama(FakeLLM(fail=True), "m")
    assert not r.ok
    assert r.detail is not None and "ConnectionError" in r.detail


def test_redis_checks() -> None:
    good = MagicMock()
    assert h.check_redis(good).ok
    bad = MagicMock()
    bad.ping.side_effect = OSError("down")
    assert not h.check_redis(bad).ok


def test_database_failure() -> None:
    engine = MagicMock()
    engine.connect.side_effect = OSError("down")
    assert not h.check_database(engine).ok


def test_report_status() -> None:
    ok = h.CheckResult(ok=True)
    bad = h.CheckResult(ok=False, detail="x")
    assert h.build_report("1", {"a": lambda: ok}).status == "ok"
    assert h.build_report("1", {"a": lambda: ok, "b": lambda: bad}).status == "degraded"
