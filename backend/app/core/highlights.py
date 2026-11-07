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


class TranscriptIndex:
    """Word -> segment lookup over segments that have words."""

    def __init__(self, segments: Sequence[Segment]) -> None:
        self.segments = speakable(segments)
        self._word_segment: dict[int, int] = {}
        self._words: dict[int, tuple[float, float]] = {}
        for pos, seg in enumerate(self.segments):
            for word in seg.words:
                self._word_segment[word.idx] = pos
                self._words[word.idx] = (word.start_s, word.end_s)
        self.min_word = min(self._word_segment) if self._word_segment else 0
        self.max_word = max(self._word_segment) if self._word_segment else -1

    def __bool__(self) -> bool:
        return bool(self.segments)

    def segment_of(self, word_idx: int) -> int:
        return self._word_segment[word_idx]

    def word_times(self, word_idx: int) -> tuple[float, float]:
        return self._words[word_idx]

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
) -> SnapResult:
    """Map a proposed word range to whole segments and a length within [min_s, max_s].

    start = start of the segment holding `start_word`; end = end of the segment holding
    `end_word`. Too short: add following segments, then preceding ones, without passing max_s.
    Too long: drop trailing segments, else cut at the last word that ends within max_s. A span
    always begins at a word start and ends at a word end, so it never cuts a word."""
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

    def drop(reason: str) -> SnapResult:
        return SnapResult(None, reason, raw_start, raw_end)

    first = index.segment_of(start_word)
    last = index.segment_of(end_word)
    start_s = index.seg_start(first)
    end_s = index.seg_end(last)

    if end_s - start_s < min_s:
        while (
            end_s - start_s < min_s
            and last + 1 < len(index.segments)
            and index.seg_end(last + 1) - start_s <= max_s
        ):
            last += 1
            end_s = index.seg_end(last)
        while end_s - start_s < min_s and first > 0 and end_s - index.seg_start(first - 1) <= max_s:
            first -= 1
            start_s = index.seg_start(first)
        if end_s - start_s < min_s:
            return drop(f"cannot reach the minimum length of {min_s:g}s near this passage")
        return _span(index, first, last, None)

    if end_s - start_s > max_s:
        original_last = last
        while last > first and index.seg_end(last) - start_s > max_s:
            last -= 1
        if index.seg_end(last) - start_s <= max_s and index.seg_end(last) - start_s >= min_s:
            return _span(index, first, last, None)
        # Sentence-level trim is impossible or too short: cut at the last word within max_s.
        cut: int | None = None
        within = True
        for pos in range(first, original_last + 1):
            for word in index.segments[pos].words:
                if word.end_s - start_s > max_s:
                    within = False
                    break
                cut = word.idx
            if not within:
                break
        if cut is None or index.word_times(cut)[1] - start_s < min_s:
            return drop(f"cannot fit this passage between {min_s:g}s and {max_s:g}s")
        return _span(index, first, index.segment_of(cut), cut)

    return _span(index, first, last, None)


def _span(index: TranscriptIndex, first: int, last: int, end_word: int | None) -> SnapResult:
    start_word = index.segments[first].words[0].idx
    if end_word is None:
        end_word = index.segments[last].words[-1].idx
    return SnapResult(
        SnappedSpan(
            start_word=start_word,
            end_word=end_word,
            start_s=index.seg_start(first),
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
