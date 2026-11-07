"""FR-HLT-13: free VRAM by asking Ollama to unload before Whisper loads."""

import httpx
import pytest

from app.adapters.llm.ollama import OllamaClient


def test_unloads_every_loaded_model(monkeypatch: pytest.MonkeyPatch) -> None:
    posts: list[dict[str, object]] = []

    def fake_get(url: str, **kw: object) -> httpx.Response:
        assert url == "http://ollama:11434/api/ps"
        return httpx.Response(
            200,
            json={"models": [{"name": "gemma4:12b"}, {"model": "other:1b"}]},
            request=httpx.Request("GET", url),
        )

    def fake_post(url: str, **kw: object) -> httpx.Response:
        assert url == "http://ollama:11434/api/generate"
        assert isinstance(kw["json"], dict)
        posts.append(kw["json"])
        return httpx.Response(200, json={}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(httpx, "post", fake_post)
    assert OllamaClient("http://ollama:11434/").unload_all() == ["gemma4:12b", "other:1b"]
    assert posts == [
        {"model": "gemma4:12b", "keep_alive": 0},
        {"model": "other:1b", "keep_alive": 0},
    ]


def test_ollama_down_is_tolerated(monkeypatch: pytest.MonkeyPatch) -> None:
    def down(*a: object, **k: object) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "get", down)
    assert OllamaClient("http://ollama:11434").unload_all() == []


def test_one_failed_unload_does_not_stop_the_rest(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **kw: object) -> httpx.Response:
        return httpx.Response(
            200, json={"models": [{"name": "a"}, {"name": "b"}]}, request=httpx.Request("GET", url)
        )

    def flaky_post(url: str, **kw: object) -> httpx.Response:
        body = kw["json"]
        assert isinstance(body, dict)
        if body["model"] == "a":
            raise httpx.ReadTimeout("slow")
        return httpx.Response(200, json={}, request=httpx.Request("POST", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    monkeypatch.setattr(httpx, "post", flaky_post)
    assert OllamaClient("http://x").unload_all() == ["b"]


def test_garbage_response_is_tolerated(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_get(url: str, **kw: object) -> httpx.Response:
        return httpx.Response(200, json={"models": "nope"}, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", fake_get)
    assert OllamaClient("http://x").unload_all() == []
