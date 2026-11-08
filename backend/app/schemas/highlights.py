"""Candidate contract shared by Gemma output and the Claude import (FR-HLT-07/08), and the
API shapes for candidates."""

import json
import re
from datetime import datetime
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

Rating = Annotated[int, Field(ge=1, le=10)]
MAX_CANDIDATES_PER_REPLY = 50


class CandidateProposal(BaseModel):
    """One highlight proposed by an LLM. Word indices are the global indices shown in the
    transcript lines; they are snapped to sentence boundaries afterwards (FR-HLT-02)."""

    model_config = ConfigDict(extra="forbid")

    start_word: int = Field(ge=0, description="Global index of the first word of the clip.")
    end_word: int = Field(ge=0, description="Global index of the last word of the clip.")
    title: str = Field(
        min_length=1,
        max_length=200,
        description="The clip's subject as a short on-screen headline (3 to 8 words).",
    )
    hook: str = Field(
        min_length=1,
        max_length=400,
        description="The line that opens the clip and grabs attention.",
    )
    reason: str = Field(
        min_length=1, max_length=600, description="Why this passage works as a standalone clip."
    )
    hook_strength: Rating = Field(description="How strongly the first seconds grab attention.")
    self_contained: Rating = Field(description="How well it works without any other context.")
    payoff: Rating = Field(description="How satisfying the ending or takeaway is.")
    surprise: Rating = Field(description="How unexpected or novel the content is.")


class CandidateBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", title="HighlightCandidates")

    candidates: list[CandidateProposal] = Field(max_length=MAX_CANDIDATES_PER_REPLY)


def candidates_json_schema() -> dict[str, Any]:
    return CandidateBatch.model_json_schema()


class CandidateOutputError(ValueError):
    """The LLM or import text is not a valid candidate document. `errors` are readable lines."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


_FENCE = re.compile(r"```(?:json)?\s*(?P<body>.*?)```", re.DOTALL | re.IGNORECASE)


def _format_errors(exc: ValidationError) -> list[str]:
    lines: list[str] = []
    for err in exc.errors():
        path = ""
        for part in err["loc"]:
            path += f"[{part}]" if isinstance(part, int) else f".{part}" if path else str(part)
        lines.append(f"{path or 'document'}: {err['msg']}")
    return lines


def parse_candidates(text: str, *, allow_fences: bool = False) -> CandidateBatch:
    """Parse and validate. `allow_fences` also accepts a reply wrapped in a ```json block, which
    chat models like to add (used for the manual import only)."""
    candidate_text = text.strip()
    if allow_fences and not candidate_text.startswith("{"):
        match = _FENCE.search(candidate_text)
        if match:
            candidate_text = match.group("body").strip()
    if not candidate_text:
        raise CandidateOutputError(["The text is empty."])
    try:
        data = json.loads(candidate_text)
    except json.JSONDecodeError as exc:
        raise CandidateOutputError(
            [f"Not valid JSON (line {exc.lineno}, column {exc.colno}): {exc.msg}."]
        ) from exc
    try:
        return CandidateBatch.model_validate(data)
    except ValidationError as exc:
        raise CandidateOutputError(_format_errors(exc)) from exc


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    origin: str = Field(description="gemma, claude_import or manual.")
    model: str
    prompt_version: str
    start_word_idx: int
    end_word_idx: int
    start_s: float
    end_s: float
    title: str
    hook: str
    reason: str
    hook_strength: int
    self_contained: int
    payoff: int
    surprise: int
    llm_score: float = Field(description="Mean of the four ratings, 0..1.")
    loudness_score: float = Field(description="Loudness percentile of the span, 0..1.")
    speech_rate_score: float = Field(description="Speech rate vs the source median, 0..1.")
    agreement_bonus: float
    score: float = Field(description="Final score, 0..100.")
    kept: bool
    rank: int | None
    dropped_reason: str | None
    created_at: datetime


class ImportRequest(BaseModel):
    content: str = Field(
        min_length=1,
        max_length=2_000_000,
        description="The text of the JSON file Claude returned (FR-HLT-11).",
    )


class ImportErrorOut(BaseModel):
    detail: str
    errors: list[str]
