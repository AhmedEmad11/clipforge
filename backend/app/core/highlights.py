"""Pure highlight-detection logic (FR-HLT-01..06, FR-HLT-12): no database, files or network.

Flow: windows -> (LLM proposes word ranges) -> snap to sentences and enforce length -> signal
features -> score -> merge, dedup, agreement bonus, top-N.
"""

import statistics
from bisect import bisect_right
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.transcript import Segment

# --------------------------------------------------------------------------------------------
# Windowing and the prompt line format (FR-HLT-01)
# --------------------------------------------------------------------------------------------


def format_timestamp(seconds: float) -> str:
    """`mm:ss`; minutes keep counting past 59 so a long video never wraps."""
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def format_segment_line(segment: Segment) -> str:
    """`[first_word_idx-last_word_idx] mm:ss text`. Segments without words have no line."""
    first, last = segment.words[0].idx, segment.words[-1].idx
    return f"[{first}-{last}] {format_timestamp(segment.start_s)} {segment.text.strip()}"


def speakable(segments: Sequence[Segment]) -> list[Segment]:
    """Segments that carry at least one word (only those can be referenced by word index)."""
    return [s for s in segments if s.words]


@dataclass(frozen=True)
class Window:
    index: int
    start_s: float
    end_s: float
    first_word: int
    last_word: int
    lines: tuple[str, ...]

    @property
    def transcript(self) -> str:
        return "\n".join(self.lines)


def build_windows(
    segments: Sequence[Segment], window_s: float = 600.0, overlap_s: float = 60.0
) -> list[Window]:
    """Split segments into segment-aligned windows of about `window_s` seconds that overlap by
    about `overlap_s`. A window never cuts a segment; the next one starts at the first segment
    that begins at or after (window start + window_s - overlap_s)."""
    if window_s <= 0 or overlap_s < 0 or overlap_s >= window_s:
        raise ValueError("window_s must be positive and larger than overlap_s (which is >= 0)")
    segs = speakable(segments)
    windows: list[Window] = []
    i = 0
    while i < len(segs):
        window_start = segs[i].start_s
        j = i + 1
        while j < len(segs) and segs[j].start_s < window_start + window_s:
            j += 1
        chunk = segs[i:j]
        windows.append(
            Window(
                index=len(windows),
                start_s=chunk[0].start_s,
                end_s=chunk[-1].end_s,
                first_word=chunk[0].words[0].idx,
                last_word=chunk[-1].words[-1].idx,
                lines=tuple(format_segment_line(s) for s in chunk),
            )
        )
        if j >= len(segs):
            break
        next_i = i + 1
        while next_i < j and segs[next_i].start_s < window_start + window_s - overlap_s:
            next_i += 1
        i = next_i
    return windows


# --------------------------------------------------------------------------------------------
# Snapping and length enforcement (FR-HLT-02/03)
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SnappedSpan:
    start_word: int
    end_word: int
    start_s: float
    end_s: float

    @property
    def duration_s(self) -> float:
        return self.end_s - self.start_s


@dataclass(frozen=True)
class SnapResult:
    span: SnappedSpan | None
    reason: str | None  # why the proposal was dropped (span is None)
    raw_start_s: float = 0.0  # times of the clamped proposal, kept for debugging dropped rows
    raw_end_s: float = 0.0


SENTENCE_END = (".", "?", "!", "…")
CLAUSE_END = (",", ";", ":", "—", "–")
_TRAILING = "\"'”’)]}»"


def _ends_with(text: str, marks: tuple[str, ...]) -> bool:
    return text.strip().rstrip(_TRAILING).endswith(marks)


class TranscriptIndex:
    """Word lookup plus the units clips snap to.

    Units are sentences, split after words ending in . ? ! … (Whisper punctuates its output).
    Whisper segments often stop mid-sentence (at a comma), so they are not used as boundaries
    when the transcript is punctuated. A transcript with no sentence punctuation at all falls
    back to one unit per segment."""

    def __init__(self, segments: Sequence[Segment]) -> None:
        self.segments = speakable(segments)
        self._word_segment: dict[int, int] = {}
        self._words: dict[int, tuple[float, float]] = {}
        self._text: dict[int, str] = {}
        ordered: list[int] = []
        for pos, seg in enumerate(self.segments):
            for word in seg.words:
                self._word_segment[word.idx] = pos
                self._words[word.idx] = (word.start_s, word.end_s)
                self._text[word.idx] = word.text
                ordered.append(word.idx)
        self.min_word = min(self._word_segment) if self._word_segment else 0
        self.max_word = max(self._word_segment) if self._word_segment else -1
        self.words = ordered  # word indices in time order
        self.units: list[tuple[int, int]] = self._build_units()
        self._word_unit: dict[int, int] = {}
        for u, (first, last) in enumerate(self.units):
            for pos in range(self._pos[first], self._pos[last] + 1):
                self._word_unit[self.words[pos]] = u

    def _build_units(self) -> list[tuple[int, int]]:
        self._pos = {idx: pos for pos, idx in enumerate(self.words)}
        if not self.words:
            return []
        if not any(_ends_with(self._text[i], SENTENCE_END) for i in self.words):
            return [(seg.words[0].idx, seg.words[-1].idx) for seg in self.segments]
        units: list[tuple[int, int]] = []
        first = self.words[0]
        for i in self.words:
            if _ends_with(self._text[i], SENTENCE_END):
                units.append((first, i))
                nxt = self._pos[i] + 1
                if nxt < len(self.words):
                    first = self.words[nxt]
        if units and units[-1][1] != self.words[-1]:
            units.append((first, self.words[-1]))  # trailing words without a full stop
        return units

    def __bool__(self) -> bool:
        return bool(self.segments)

    def segment_of(self, word_idx: int) -> int:
        return self._word_segment[word_idx]

    def unit_of(self, word_idx: int) -> int:
        return self._word_unit[word_idx]

    def word_times(self, word_idx: int) -> tuple[float, float]:
        return self._words[word_idx]

    def word_text(self, word_idx: int) -> str:
        return self._text[word_idx]

    def unit_start(self, u: int) -> float:
        return self._words[self.units[u][0]][0]

    def unit_end(self, u: int) -> float:
        return self._words[self.units[u][1]][1]

    def seg_start(self, pos: int) -> float:
        return self.segments[pos].words[0].start_s

    def seg_end(self, pos: int) -> float:
        return self.segments[pos].words[-1].end_s


def snap_span(
    index: TranscriptIndex,
    start_word: int,
    end_word: int,
    *,
    min_s: float = 20.0,
    max_s: float = 60.0,
    overrun_s: float = 0.0,
) -> SnapResult:
    """Map a proposed word range to whole sentences and a length near [min_s, max_s].

    A clip never ends while the speaker is mid-sentence (owner feedback, 2026-11-08): it may run
    up to `overrun_s` past max_s to let the last sentence finish. Steps:
    1. Start at the start of the sentence holding `start_word`, end at the end of the sentence
       holding `end_word`.
    2. Too short: add following sentences, then preceding ones, staying within max_s, and then
       within max_s + overrun_s.
    3. Too long: accept it if it ends within max_s + overrun_s. Otherwise end at the last
       sentence end within max_s (or, if that is too short, the first one within the overrun).
    4. Only when one sentence is longer than the whole limit: cut at the last clause end
       (, ; :) within max_s, else at the last word ending within max_s. Never mid-word."""
    if not index:
        return SnapResult(None, "the transcript has no words")
    if start_word > end_word:
        start_word, end_word = end_word, start_word
    lo, hi = index.min_word, index.max_word
    if end_word < lo or start_word > hi:
        return SnapResult(None, f"word indices {start_word}-{end_word} are outside the transcript")
    start_word, end_word = max(start_word, lo), min(end_word, hi)
    raw_start = index.word_times(start_word)[0]
    raw_end = index.word_times(end_word)[1]
    limit = max_s + max(0.0, overrun_s)

    def drop(reason: str) -> SnapResult:
        return SnapResult(None, reason, raw_start, raw_end)

    first = index.unit_of(start_word)
    last = index.unit_of(end_word)
    n = len(index.units)

    def length(a: int, b: int) -> float:
        return index.unit_end(b) - index.unit_start(a)

    if length(first, last) < min_s:
        for cap in (max_s, limit):
            while length(first, last) < min_s and last + 1 < n and length(first, last + 1) <= cap:
                last += 1
            while length(first, last) < min_s and first > 0 and length(first - 1, last) <= cap:
                first -= 1
        if length(first, last) < min_s:
            return drop(f"cannot reach the minimum length of {min_s:g}s near this passage")
        return _span(index, first, last)

    if length(first, last) <= limit:
        return _span(index, first, last)

    # Too long even with the overrun: end at a sentence end.
    candidates = [b for b in range(first, last + 1) if min_s <= length(first, b) <= limit]
    within_max = [b for b in candidates if length(first, b) <= max_s]
    if within_max:
        return _span(index, first, within_max[-1])
    if candidates:
        return _span(index, first, candidates[0])

    # A single sentence is longer than the limit: cut at a clause end, else at a word end.
    start_s = index.unit_start(first)
    clause: int | None = None
    word_cut: int | None = None
    for pos in range(index._pos[index.units[first][0]], index._pos[index.units[last][1]] + 1):
        idx = index.words[pos]
        end_s = index.word_times(idx)[1]
        if end_s - start_s > max_s:
            break
        if end_s - start_s >= min_s:
            word_cut = idx
            if _ends_with(index.word_text(idx), CLAUSE_END):
                clause = idx
    cut = clause if clause is not None else word_cut
    if cut is None:
        return drop(f"cannot fit this passage between {min_s:g}s and {max_s:g}s")
    return SnapResult(
        SnappedSpan(
            start_word=index.units[first][0],
            end_word=cut,
            start_s=start_s,
            end_s=index.word_times(cut)[1],
        ),
        None,
    )


def _span(index: TranscriptIndex, first: int, last: int) -> SnapResult:
    start_word = index.units[first][0]
    end_word = index.units[last][1]
    return SnapResult(
        SnappedSpan(
            start_word=start_word,
            end_word=end_word,
            start_s=index.word_times(start_word)[0],
            end_s=index.word_times(end_word)[1],
        ),
        None,
    )


# --------------------------------------------------------------------------------------------
# Signal features (FR-HLT-04)
# --------------------------------------------------------------------------------------------

NEUTRAL_FEATURE = 0.5  # used when no signal is available


def loudness_score(series: Sequence[float], start_s: float, end_s: float) -> float:
    """Percentile (0..1), within the source's per-second series, of the span's 75th-percentile
    second. Using the span's single loudest second saturates near 1.0 (every 20-60 s span has a
    loud second), so a typical-loud second rewards spans that stay energetic. Second i covers
    [i, i+1). An empty series or a span outside it scores neutral."""
    if not series or end_s <= start_s:
        return NEUTRAL_FEATURE
    first = max(0, int(start_s))
    last = min(len(series), int(end_s) + (0 if end_s == int(end_s) else 1))
    if last <= first:
        return NEUTRAL_FEATURE
    span = sorted(series[first:last])
    level = span[min(len(span) - 1, (3 * len(span)) // 4)]
    ordered = sorted(series)
    return bisect_right(ordered, level) / len(ordered)


def median_speech_rate(segments: Sequence[Segment]) -> float:
    """Median words per second over segments with a measurable duration (0 when none)."""
    rates = [
        len(s.words) / (s.words[-1].end_s - s.words[0].start_s)
        for s in segments
        if s.words and s.words[-1].end_s > s.words[0].start_s
    ]
    return statistics.median(rates) if rates else 0.0


def speech_rate_score(word_count: int, duration_s: float, median_rate: float) -> float:
    """Span words/s relative to the source median, mapped so the median scores 0.5 and twice the
    median (or more) scores 1.0."""
    if duration_s <= 0 or median_rate <= 0:
        return NEUTRAL_FEATURE
    ratio = (word_count / duration_s) / median_rate
    return min(1.0, max(0.0, ratio / 2.0))


# --------------------------------------------------------------------------------------------
# Score (FR-HLT-04)
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Weights:
    llm: float = 0.7
    loudness: float = 0.15
    speech_rate: float = 0.15

    def normalized(self) -> "Weights":
        total = self.llm + self.loudness + self.speech_rate
        if total <= 0 or min(self.llm, self.loudness, self.speech_rate) < 0:
            raise ValueError("score weights must be non-negative and sum to more than zero")
        return Weights(self.llm / total, self.loudness / total, self.speech_rate / total)


def llm_score(hook_strength: int, self_contained: int, payoff: int, surprise: int) -> float:
    """Mean of the four 1..10 ratings, scaled to 0..1."""
    return (hook_strength + self_contained + payoff + surprise) / 4 / 10


def base_score(llm: float, loudness: float, speech_rate: float, weights: Weights) -> float:
    w = weights.normalized()
    return _clamp_score(100.0 * (w.llm * llm + w.loudness * loudness + w.speech_rate * speech_rate))


def _clamp_score(value: float) -> float:
    return round(min(100.0, max(0.0, value)), 4)


# --------------------------------------------------------------------------------------------
# Merge, dedup, agreement bonus, top-N (FR-HLT-05/06/12)
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class MergeInput:
    key: str
    origin: str
    base_score: float
    start_s: float
    end_s: float


@dataclass(frozen=True)
class MergeOutcome:
    key: str
    kept: bool
    rank: int | None
    agreement_bonus: float
    score: float
    dropped_reason: str | None


def overlap_ratio(a_start: float, a_end: float, b_start: float, b_end: float) -> float:
    """Intersection divided by the shorter duration (0 when either is empty)."""
    shorter = min(a_end - a_start, b_end - b_start)
    if shorter <= 0:
        return 0.0
    inter = min(a_end, b_end) - max(a_start, b_start)
    return max(0.0, inter) / shorter


def merge_candidates(
    items: Sequence[MergeInput],
    *,
    threshold: float = 0.5,
    bonus: float = 10.0,
    top_n: int = 15,
) -> list[MergeOutcome]:
    """Greedy dedup by descending base score. A candidate overlapping a kept one above
    `threshold` is dropped; when the two come from different origins the kept one gets `bonus`
    once. Kept candidates are then ranked by final score and cut to `top_n`. Deterministic:
    ties break on start, end, origin and key."""
    order = sorted(items, key=lambda c: (-c.base_score, c.start_s, c.end_s, c.origin, c.key))
    kept: list[MergeInput] = []
    bonuses: dict[str, float] = {}
    dropped: dict[str, str] = {}
    for cand in order:
        winner: MergeInput | None = None
        ratio = 0.0
        for k in kept:
            ratio = overlap_ratio(cand.start_s, cand.end_s, k.start_s, k.end_s)
            if ratio > threshold:
                winner = k
                break
        if winner is None:
            kept.append(cand)
            continue
        dropped[cand.key] = (
            f"overlaps a higher-scored {winner.origin} candidate by {ratio:.0%} "
            f"({winner.start_s:.1f}s-{winner.end_s:.1f}s)"
        )
        if cand.origin != winner.origin and winner.key not in bonuses:
            bonuses[winner.key] = bonus

    def final(c: MergeInput) -> float:
        return _clamp_score(c.base_score + bonuses.get(c.key, 0.0))

    ranked = sorted(kept, key=lambda c: (-final(c), c.start_s, c.end_s, c.origin, c.key))
    outcomes: dict[str, MergeOutcome] = {}
    for position, cand in enumerate(ranked, start=1):
        in_top = position <= top_n
        outcomes[cand.key] = MergeOutcome(
            key=cand.key,
            kept=in_top,
            rank=position if in_top else None,
            agreement_bonus=bonuses.get(cand.key, 0.0),
            score=final(cand),
            dropped_reason=None if in_top else f"ranked below the top {top_n}",
        )
    for cand in items:
        if cand.key in dropped:
            outcomes[cand.key] = MergeOutcome(
                key=cand.key,
                kept=False,
                rank=None,
                agreement_bonus=0.0,
                score=_clamp_score(cand.base_score),
                dropped_reason=dropped[cand.key],
            )
    return [outcomes[c.key] for c in items]
