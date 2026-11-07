"""LLM provider interface (FR-HLT-09). Providers return raw text; validation and retries are the
caller's job (FR-HLT-08)."""

from dataclasses import dataclass
from typing import Any, Protocol


class LLMError(RuntimeError):
    """The provider could not answer. `retryable` is False for problems a retry cannot fix
    (unknown model, bad request)."""

    def __init__(self, reason: str, *, retryable: bool = True) -> None:
        super().__init__(reason)
        self.reason = reason
        self.retryable = retryable


@dataclass(frozen=True)
class GenerationResult:
    text: str
    model: str
    duration_s: float  # wall time of the call
    prompt_tokens: int | None = None
    output_tokens: int | None = None


class LLMProvider(Protocol):
    def list_models(self) -> list[str]:
        """Return the names of models available on the provider. Raises on failure."""
        ...


class StructuredLLMProvider(LLMProvider, Protocol):
    """A provider that can also generate JSON-constrained text (highlight detection)."""

    def generate_structured(self, prompt: str, schema: dict[str, Any]) -> GenerationResult:
        """Generate text constrained to the JSON schema. Raises LLMError."""
        ...

    def unload_all(self) -> list[str]:
        """Free the provider's GPU memory (FR-HLT-13). Best effort, never raises."""
        ...
