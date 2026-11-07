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

    def unload_all(self, timeout: float = 3.0) -> list[str]:
        """Ask Ollama to drop every loaded model from VRAM (FR-HLT-13). Best effort: returns the
        names it asked to unload and never raises (Ollama may be down)."""
        unloaded: list[str] = []
        try:
            response = httpx.get(f"{self._base_url}/api/ps", timeout=timeout)
            response.raise_for_status()
            models = response.json().get("models", [])
        except (httpx.HTTPError, ValueError, AttributeError):
            return unloaded
        for entry in models if isinstance(models, list) else []:
            name = entry.get("name") or entry.get("model") if isinstance(entry, dict) else None
            if not name:
                continue
            try:
                httpx.post(
                    f"{self._base_url}/api/generate",
                    json={"model": name, "keep_alive": 0},
                    timeout=timeout,
                ).raise_for_status()
                unloaded.append(str(name))
            except httpx.HTTPError:
                continue
        return unloaded
