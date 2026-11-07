"""Integration defaults: highlight stages never touch ffmpeg or Ollama (the LLM is always
mocked). Tests that exercise them override these fakes."""

from typing import Any

import pytest

from app.adapters.llm.base import GenerationResult


class EmptyLLM:
    """Answers every window with no candidates."""

    def __init__(self) -> None:
        self.prompts: list[str] = []
        self.unloaded = 0

    def list_models(self) -> list[str]:
        return ["fake"]

    def generate_structured(self, prompt: str, schema: dict[str, Any]) -> GenerationResult:
        self.prompts.append(prompt)
        return GenerationResult('{"candidates": []}', "fake-llm", 0.01)

    def unload_all(self) -> list[str]:
        self.unloaded += 1
        return []


@pytest.fixture(autouse=True)
def highlight_fakes(monkeypatch: pytest.MonkeyPatch) -> EmptyLLM:
    llm = EmptyLLM()
    monkeypatch.setattr("app.pipeline.stages.detect_highlights.create_provider", lambda s: llm)
    monkeypatch.setattr(
        "app.pipeline.stages.analyze_audio.run_loudness_analysis",
        lambda path, **kw: [-30.0, -20.0, -25.0],
    )
    return llm
