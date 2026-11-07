"""Helpers for highlight-detection integration tests."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from app.adapters.llm.base import GenerationResult, LLMError
from app.adapters.storage import get_storage
from app.core.transcript import RawSegment, RawWord, normalize_segments
from app.db import get_engine
from app.models.source import Source
from app.pipeline.highlights import write_signals
from app.pipeline.runner import enqueue_stage
from app.pipeline.stages.transcribe import persist_transcript
from tests.conftest import FIXTURES, clear_caches
from tests.integration.helpers import run_worker


class ScriptedLLM:
    """Mock LLM: returns the next scripted reply per call (a str, or an LLMError to raise)."""

    def __init__(self, replies: Sequence[str | LLMError], model: str = "fake-gemma") -> None:
        self.replies = list(replies)
        self.model = model
        self.prompts: list[str] = []
        self.schemas: list[dict[str, Any]] = []
        self.unloaded = 0

    def list_models(self) -> list[str]:
        return [self.model]

    def generate_structured(self, prompt: str, schema: dict[str, Any]) -> GenerationResult:
        self.prompts.append(prompt)
        self.schemas.append(schema)
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, LLMError):
            raise reply
        return GenerationResult(reply, self.model, 0.5, 100, 50)

    def unload_all(self) -> list[str]:
        self.unloaded += 1
        return []


def window_replies() -> list[str]:
    data = json.loads((FIXTURES / "highlights_llm_replies.json").read_text())
    return [json.dumps(item) for item in data]


@pytest.fixture
def hl_env(app_env: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Two 200 s windows over the 360 s fixture transcript (words 0-119 and 96-215)."""
    monkeypatch.setenv("CLIPFORGE_HIGHLIGHT_WINDOW_S", "200")
    monkeypatch.setenv("CLIPFORGE_HIGHLIGHT_OVERLAP_S", "40")
    clear_caches()
    return app_env


def make_source(with_transcript: bool = True, loudness: list[float] | None = None) -> UUID:
    with Session(get_engine()) as session:
        source = Source(
            origin="upload",
            original_filename="talk.mp4",
            permission_type="own_content",
            permission_note="mine",
            duration_s=360.0,
            language="en",
            status="ready",
        )
        session.add(source)
        session.flush()
        if with_transcript:
            data = json.loads((FIXTURES / "highlights_transcript.json").read_text())
            raw = [
                RawSegment(
                    s["start_s"],
                    s["end_s"],
                    s["text"],
                    tuple(RawWord(w["start_s"], w["end_s"], w["text"], 0.9) for w in s["words"]),
                )
                for s in data["segments"]
            ]
            persist_transcript(session, source.id, normalize_segments(raw, 360.0))
            source.transcript_model = "fake (cpu)"
        session.commit()
        source_id = source.id
    if loudness is not None:
        write_signals(get_storage(), source_id, loudness)
    return source_id


def run_detect(source_id: UUID) -> None:
    with Session(get_engine()) as session:
        enqueue_stage(session, source_id, "detect_highlights")
    run_worker()


def normalized(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Candidate rows without volatile fields (ids, timestamps), for comparisons."""
    drop = {"id", "source_id", "created_at"}
    return [{k: v for k, v in row.items() if k not in drop} for row in rows]
