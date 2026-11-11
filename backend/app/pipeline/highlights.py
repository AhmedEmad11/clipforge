"""Shared highlight persistence (used by the detect_highlights stage and the Claude import).

DB access and orchestration around the pure logic in app.core.highlights."""

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core import highlights as hl
from app.core.campaign_rules import DetectionLimits
from app.core.transcript import Segment, Word
from app.models.candidate import Candidate
from app.models.clip import ClipVersion
from app.models.transcript import TranscriptSegment, TranscriptWord
from app.pipeline.clips import create_missing_clips, enqueue_render
from app.schemas.highlights import CandidateProposal

log = logging.getLogger(__name__)

SIGNALS_NAME = "signals.json"
SIGNALS_VERSION = 1


def load_segments(session: Session, source_id: UUID) -> list[Segment]:
    """The source's transcript as core Segments with their words."""
    segments = {
        row.id: Segment(row.idx, row.start_s, row.end_s, row.text)
        for row in session.scalars(
            select(TranscriptSegment)
            .where(TranscriptSegment.source_id == source_id)
            .order_by(TranscriptSegment.idx)
        )
    }
    for w in session.scalars(
        select(TranscriptWord)
        .where(TranscriptWord.source_id == source_id)
        .order_by(TranscriptWord.idx)
    ):
        segments[w.segment_id].words.append(Word(w.idx, w.start_s, w.end_s, w.text, w.prob))
    return list(segments.values())


def write_signals(storage: StorageBackend, source_id: UUID, loudness_db: Sequence[float]) -> None:
    """signals.json next to the media (ADR 0007): a small derived file, rebuilt by analyze_audio."""
    directory = storage.ensure_source_dir(source_id)
    payload = {
        "version": SIGNALS_VERSION,
        "interval_s": 1.0,
        "loudness_rms_db": [round(v, 2) for v in loudness_db],
    }
    temp = directory / "signals.tmp.json"
    temp.write_text(json.dumps(payload), encoding="utf-8")
    storage.atomic_move(temp, directory / SIGNALS_NAME)


def load_signals(storage: StorageBackend, source_id: UUID) -> list[float]:
    """The per-second loudness series, or [] when missing or unreadable (scores go neutral)."""
    path = storage.source_dir(source_id) / SIGNALS_NAME
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return [float(v) for v in data["loudness_rms_db"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []


@dataclass
class ScoringContext:
    """Everything needed to snap and score proposals for one source."""

    index: hl.TranscriptIndex
    loudness: list[float]
    median_rate: float
    weights: hl.Weights
    min_s: float
    max_s: float
    overrun_s: float = 0.0

    @classmethod
    def build(
        cls,
        segments: Sequence[Segment],
        loudness: list[float],
        settings: Settings,
        limits: DetectionLimits | None = None,
    ) -> "ScoringContext":
        """`limits` are the campaign's length limits (FR-CMP-08): they replace the settings, and
        a campaign maximum also removes the sentence overrun, so a clip never exceeds it."""
        limits = limits or DetectionLimits(
            settings.clip_min_s, settings.clip_max_s, settings.clip_overrun_s
        )
        return cls(
            index=hl.TranscriptIndex(segments),
            loudness=loudness,
            median_rate=hl.median_speech_rate(segments),
            weights=hl.Weights(
                settings.highlight_weight_llm,
                settings.highlight_weight_loudness,
                settings.highlight_weight_speech_rate,
            ),
            min_s=limits.min_s,
            max_s=limits.max_s,
            overrun_s=limits.overrun_s,
        )


def build_candidate(
    ctx: ScoringContext,
    proposal: CandidateProposal,
    *,
    source_id: UUID,
    origin: str,
    model: str,
    prompt_version: str,
    window_words: tuple[int, int] | None = None,
) -> Candidate:
    """Snap, enforce length, compute features and the base score for one proposal."""
    llm = hl.llm_score(
        proposal.hook_strength, proposal.self_contained, proposal.payoff, proposal.surprise
    )
    snap: hl.SnapResult
    lo, hi = sorted((proposal.start_word, proposal.end_word))
    outside_window = window_words is not None and (lo < window_words[0] or hi > window_words[1])
    if outside_window:
        assert window_words is not None  # noqa: S101
        raw_start = raw_end = 0.0
        if ctx.index:
            low_word = min(max(lo, ctx.index.min_word), ctx.index.max_word)
            high_word = min(max(hi, ctx.index.min_word), ctx.index.max_word)
            raw_start = ctx.index.word_times(low_word)[0]
            raw_end = ctx.index.word_times(high_word)[1]
        snap = hl.SnapResult(
            None,
            f"word indices {proposal.start_word}-{proposal.end_word} are outside the window "
            f"({window_words[0]}-{window_words[1]})",
            raw_start,
            raw_end,
        )
    else:
        snap = hl.snap_span(
            ctx.index,
            proposal.start_word,
            proposal.end_word,
            min_s=ctx.min_s,
            max_s=ctx.max_s,
            overrun_s=ctx.overrun_s,
        )
    common = {
        "source_id": source_id,
        "origin": origin,
        "model": model,
        "prompt_version": prompt_version,
        "title": proposal.title,
        "hook": proposal.hook,
        "reason": proposal.reason,
        "hook_strength": proposal.hook_strength,
        "self_contained": proposal.self_contained,
        "payoff": proposal.payoff,
        "surprise": proposal.surprise,
        "llm_score": round(llm, 4),
    }
    span = snap.span
    if span is None:
        return Candidate(
            **common,
            start_word_idx=proposal.start_word,
            end_word_idx=proposal.end_word,
            start_s=snap.raw_start_s,
            end_s=snap.raw_end_s,
            loudness_score=0.0,
            speech_rate_score=0.0,
            base_score=0.0,
            agreement_bonus=0.0,
            score=0.0,
            eligible=False,
            kept=False,
            rank=None,
            dropped_reason=snap.reason,
        )
    loud = hl.loudness_score(ctx.loudness, span.start_s, span.end_s)
    rate = hl.speech_rate_score(
        span.end_word - span.start_word + 1, span.duration_s, ctx.median_rate
    )
    base = hl.base_score(llm, loud, rate, ctx.weights)
    return Candidate(
        **common,
        start_word_idx=span.start_word,
        end_word_idx=span.end_word,
        start_s=round(span.start_s, 3),
        end_s=round(span.end_s, 3),
        loudness_score=round(loud, 4),
        speech_rate_score=round(rate, 4),
        base_score=base,
        agreement_bonus=0.0,
        score=base,
        eligible=True,
        kept=False,
        rank=None,
        dropped_reason=None,
    )


def replace_origin(
    session: Session, source_id: UUID, origin: str, candidates: Sequence[Candidate]
) -> None:
    """Idempotent: drop this source's candidates of `origin` and store the new ones. Other
    origins are untouched."""
    session.execute(
        delete(Candidate).where(Candidate.source_id == source_id, Candidate.origin == origin)
    )
    session.add_all(candidates)
    session.flush()


def merge_source(session: Session, source_id: UUID, settings: Settings) -> list[Candidate]:
    """Re-run dedup, agreement bonus and top-N over all eligible candidates (FR-HLT-05/06/12)."""
    rows = list(session.scalars(select(Candidate).where(Candidate.source_id == source_id)))
    eligible = [c for c in rows if c.eligible]
    outcomes = hl.merge_candidates(
        [hl.MergeInput(str(c.id), c.origin, c.base_score, c.start_s, c.end_s) for c in eligible],
        threshold=settings.highlight_dedup_threshold,
        bonus=settings.highlight_agreement_bonus,
        top_n=settings.highlight_top_n,
    )
    by_key = {o.key: o for o in outcomes}
    for cand in eligible:
        outcome = by_key[str(cand.id)]
        cand.kept = outcome.kept
        cand.rank = outcome.rank
        cand.agreement_bonus = outcome.agreement_bonus
        cand.score = outcome.score
        cand.dropped_reason = outcome.dropped_reason
    session.flush()
    return sorted(rows, key=sort_key)


def sort_key(c: Candidate) -> tuple[int, int, float, float, str]:
    """Kept by rank first, then the rest by score (stable and deterministic)."""
    return (0 if c.kept else 1, c.rank or 0, -c.score, c.start_s, str(c.id))


def on_candidates_changed(
    session: Session, source_id: UUID, settings: Settings
) -> list[ClipVersion]:
    """Create a clip with version 1 for every kept candidate that has none (FR-RND-01, FR-HLT-11).

    Called after detection and after a Claude import re-merged the list. Idempotent, and clips
    of candidates that dropped out are kept. Returns the new versions; the caller commits and
    then calls `render_new_clips` so the worker never sees a job for an uncommitted row."""
    if not settings.auto_render:
        return []
    return create_missing_clips(session, source_id, settings)


def render_new_clips(session: Session, versions: Sequence[ClipVersion]) -> None:
    """Enqueue the render of each version (after the transaction that created it committed)."""
    for version in versions:
        enqueue_render(session, version)
