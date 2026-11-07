"""Minimal Ollama HTTP client."""

import httpx


class OllamaClient:
    def __init__(self, base_url: str, timeout: float = 2.0) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout

    def list_models(self) -> list[str]:
        response = httpx.get(f"{self._base_url}/api/tags", timeout=self._timeout)
        response.raise_for_status()
        models = response.json().get("models", [])
        return [str(m.get("name", "")) for m in models]
