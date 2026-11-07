"""Minimal Ollama HTTP client."""

import time
from typing import Any

import httpx

from app.adapters.llm.base import GenerationResult, LLMError


class OllamaClient:
    def __init__(
        self,
        base_url: str,
        timeout: float = 2.0,
        *,
        model: str = "gemma4:12b",
        num_ctx: int = 16384,
        temperature: float = 0.2,
        keep_alive: str | int = "5m",
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout
        self._model = model
        self._num_ctx = num_ctx
        self._temperature = temperature
        self._keep_alive = keep_alive

    def build_generate_payload(self, prompt: str, schema: dict[str, Any]) -> dict[str, Any]:
        """`think` must be false: Gemma 4 otherwise spends ~7k reasoning tokens per call. The
        options stay identical across calls because a different num_ctx reloads the model."""
        keep_alive: str | int = self._keep_alive
        if isinstance(keep_alive, str) and keep_alive.strip().lstrip("-").isdigit():
            keep_alive = int(keep_alive)
        return {
            "model": self._model,
            "prompt": prompt,
            "stream": False,
            "think": False,
            "format": schema,
            "options": {"num_ctx": self._num_ctx, "temperature": self._temperature},
            "keep_alive": keep_alive,
        }

    def generate_structured(self, prompt: str, schema: dict[str, Any]) -> GenerationResult:
        started = time.monotonic()
        try:
            response = httpx.post(
                f"{self._base_url}/api/generate",
                json=self.build_generate_payload(prompt, schema),
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise LLMError(f"Ollama did not answer within {self._timeout:.0f}s") from exc
        except httpx.HTTPError as exc:
            raise LLMError(f"Ollama is not reachable at {self._base_url} ({exc})") from exc
        if response.status_code == 404:
            raise LLMError(
                f"Ollama does not have the model '{self._model}' (run `ollama pull {self._model}`)",
                retryable=False,
            )
        if response.status_code >= 400:
            raise LLMError(
                f"Ollama answered HTTP {response.status_code}: {response.text[:200]}",
                retryable=response.status_code >= 500,
            )
        try:
            body = response.json()
            text = str(body["response"])
        except (ValueError, KeyError, TypeError) as exc:
            raise LLMError("Ollama returned an unexpected response") from exc
        return GenerationResult(
            text=text,
            model=str(body.get("model") or self._model),
            duration_s=round(time.monotonic() - started, 3),
            prompt_tokens=body.get("prompt_eval_count"),
            output_tokens=body.get("eval_count"),
        )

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
