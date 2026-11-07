"""LLM provider interface (Phase 0: health only)."""

from typing import Protocol


class LLMProvider(Protocol):
    def list_models(self) -> list[str]:
        """Return the names of models available on the provider. Raises on failure."""
        ...
