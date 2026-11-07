"""FR-HLT-01..06, FR-HLT-12: windowing, snapping, features, score, merge (pure logic)."""

import pytest

from app.core import highlights as hl
from app.core.transcript import Segment, Word


def make_segments(spec: list[tuple[float, float, int]]) -> list[Segment]:
    """Segments from (start, end, word_count); words are spread evenly, indices are global."""
    segments: list[Segment] = []
    idx = 0
    for n, (start, end, count) in enumerate(spec):
        seg = Segment(n, start, end, " ".join(f"w{idx + i}" for i in range(count)))
        step = (end - start) / max(count, 1)
        for i in range(count):
            seg.words.append(Word(idx, start + i * step, start + (i + 1) * step, f"w{idx}", None))
            idx += 1
        segments.append(seg)
    return segments


def sentences(count: int, length: float = 10.0, words: int = 5) -> list[Segment]:
    return make_segments([(i * length, (i + 1) * length, words) for i in range(count)])


# ---- FR-HLT-01 windowing ----------------------------------------------------------------------


def test_fr_hlt_01_line_format() -> None:
    seg = make_segments([(125.0, 130.0, 3)])[0]
    assert hl.format_segment_line(seg) == "[0-2] 02:05 w0 w1 w2"
    assert hl.format_timestamp(3725.9) == "62:05"


def test_fr_hlt_01_windows_overlap_and_align_to_segments() -> None:
    segs = sentences(30)  # 300 s of 10 s sentences
    windows = hl.build_windows(segs, window_s=100.0, overlap_s=30.0)
    assert [w.start_s for w in windows] == [0.0, 70.0, 140.0, 210.0]
    assert windows[0].end_s == 100.0 and windows[0].first_word == 0 and windows[0].last_word == 49
    assert windows[1].first_word == 35  # next window starts at the segment at/after 70 s
    assert windows[-1].end_s == 300.0
    assert len(windows[0].lines) == 10
    assert windows[0].transcript.startswith("[0-4] 00:00 ")


def test_fr_hlt_01_every_segment_is_covered_and_progress_is_made() -> None:
    segs = sentences(7, length=400.0)  # sentences longer than the window itself
    windows = hl.build_windows(segs, window_s=300.0, overlap_s=100.0)
    covered = {line for w in windows for line in w.lines}
    assert len(covered) == 7
    assert len(windows) >= 7 - 1


def test_fr_hlt_01_single_window_and_empty() -> None:
    assert len(hl.build_windows(sentences(3))) == 1
    assert hl.build_windows([]) == []
    wordless = [Segment(0, 0.0, 5.0, "noise")]
    assert hl.build_windows(wordless) == []


def test_fr_hlt_01_bad_window_settings() -> None:
    with pytest.raises(ValueError):
        hl.build_windows(sentences(2), window_s=60, overlap_s=60)


# ---- FR-HLT-02/03 snapping --------------------------------------------------------------------


def test_fr_hlt_02_snaps_to_segment_boundaries() -> None:
    index = hl.TranscriptIndex(sentences(12))  # 5 words per 10 s sentence
    # words 12 (segment 2) .. 28 (segment 5) -> 20 s .. 60 s = 40 s
    res = hl.snap_span(index, 12, 28)
    assert res.span is not None
    assert (res.span.start_word, res.span.end_word) == (10, 29)
    assert (res.span.start_s, res.span.end_s) == (20.0, 60.0)


def test_fr_hlt_03_too_short_extends_forward_then_back() -> None:
    index = hl.TranscriptIndex(sentences(6))
    res = hl.snap_span(index, 10, 10)  # one 10 s sentence -> needs 20 s
    assert res.span is not None
    assert (res.span.start_s, res.span.end_s) == (20.0, 40.0)
    # at the end of the transcript the span grows backwards
    last = hl.snap_span(index, 29, 29)
    assert last.span is not None
    assert (last.span.start_s, last.span.end_s) == (40.0, 60.0)


def test_fr_hlt_03_extension_never_exceeds_max() -> None:
    index = hl.TranscriptIndex(sentences(6, length=15.0))  # 15 s sentences
    res = hl.snap_span(index, 5, 5, min_s=20, max_s=25)  # 15 s + 15 s = 30 > 25
    assert res.span is None
    assert res.reason is not None and "minimum length" in res.reason


def test_fr_hlt_03_too_long_trims_to_segment_end() -> None:
    index = hl.TranscriptIndex(sentences(12))
    res = hl.snap_span(index, 0, 59)  # 120 s -> trimmed to 60 s
    assert res.span is not None
    assert res.span.end_s == 60.0 and res.span.end_word == 29


def test_fr_hlt_03_too_long_single_segment_trims_to_word() -> None:
    segs = make_segments([(0.0, 100.0, 50), (100.0, 110.0, 5)])  # 2 s per word
    index = hl.TranscriptIndex(segs)
    res = hl.snap_span(index, 0, 49)
    assert res.span is not None
    assert res.span.end_word == 29 and res.span.end_s == 60.0  # a word end, not mid-word


def test_fr_hlt_03_trim_falls_back_to_word_when_segment_trim_is_too_short() -> None:
    segs = make_segments([(0.0, 10.0, 5), (10.0, 90.0, 40)])  # second sentence is huge
    index = hl.TranscriptIndex(segs)
    res = hl.snap_span(index, 0, 44)
    assert res.span is not None
    assert res.span.start_s == 0.0 and 20.0 <= res.span.end_s <= 60.0
    # end is the end of a word in the long sentence
    assert res.span.end_word > 4


def test_fr_hlt_02_never_mid_word_for_any_input() -> None:
    segs = make_segments([(0.0, 17.3, 7), (17.3, 41.9, 11), (41.9, 77.7, 13), (77.7, 90.0, 4)])
    index = hl.TranscriptIndex(segs)
    starts = {w.start_s for s in segs for w in s.words}
    ends = {w.end_s for s in segs for w in s.words}
    for a in range(0, 35):
        for b in range(a, 35):
            span = hl.snap_span(index, a, b).span
            if span is not None:
                assert span.start_s in starts and span.end_s in ends
                assert 20.0 <= span.duration_s <= 60.0


def test_fr_hlt_02_reversed_and_out_of_range_indices() -> None:
    index = hl.TranscriptIndex(sentences(12))  # words 0..59
    reversed_ = hl.snap_span(index, 28, 12)
    assert reversed_.span is not None and reversed_.span.start_word == 10
    clamped = hl.snap_span(index, 40, 5000)  # end clamps to the last word
    assert clamped.span is not None and clamped.span.end_word == 59
    low = hl.snap_span(index, -10, 15)
    assert low.span is not None and low.span.start_word == 0
    gone = hl.snap_span(index, 500, 600)
    assert gone.span is None and gone.reason is not None and "outside the transcript" in gone.reason
    negative = hl.snap_span(index, -9, -3)
    assert negative.span is None


def test_fr_hlt_02_empty_transcript() -> None:
    res = hl.snap_span(hl.TranscriptIndex([]), 0, 3)
    assert res.span is None and res.reason == "the transcript has no words"


# ---- FR-HLT-04 features and score -------------------------------------------------------------


def test_fr_hlt_04_loudness_percentile() -> None:
    series = [float(v) for v in range(-60, -40)]  # 20 s, rising
    assert hl.loudness_score(series, 15, 20) == pytest.approx(19 / 20)  # 75th pct = second 18
    assert hl.loudness_score(series, 0, 3) == pytest.approx(3 / 20)
    assert hl.loudness_score([], 0, 10) == 0.5
    assert hl.loudness_score(series, 100, 120) == 0.5  # outside the series
    assert hl.loudness_score(series, 5.5, 5.9) == pytest.approx(6 / 20)  # inside second 5


def test_fr_hlt_04_loudness_ignores_a_single_spike() -> None:
    # A quiet span with one very loud second must not score like a span that stays loud.
    series = [-40.0] * 30 + [-10.0] + [-40.0] * 29 + [-20.0] * 30
    spiky = hl.loudness_score(series, 0, 40)
    sustained = hl.loudness_score(series, 60, 90)
    assert spiky < 0.7 < sustained


def test_fr_hlt_04_speech_rate() -> None:
    segs = sentences(4)  # 5 words / 10 s = 0.5 w/s everywhere
    median = hl.median_speech_rate(segs)
    assert median == pytest.approx(0.5)
    assert hl.speech_rate_score(5, 10, median) == pytest.approx(0.5)
    assert hl.speech_rate_score(10, 10, median) == 1.0
    assert hl.speech_rate_score(100, 10, median) == 1.0  # capped
    assert hl.speech_rate_score(0, 10, median) == 0.0
    assert hl.speech_rate_score(5, 0, median) == 0.5
    assert hl.speech_rate_score(5, 10, 0.0) == 0.5
    assert hl.median_speech_rate([]) == 0.0


def test_fr_hlt_04_llm_score_and_weights() -> None:
    assert hl.llm_score(10, 10, 10, 10) == 1.0
    assert hl.llm_score(5, 5, 5, 5) == 0.5
    assert hl.llm_score(8, 6, 7, 3) == pytest.approx(0.6)
    w = hl.Weights(7, 1.5, 1.5).normalized()
    assert (w.llm, w.loudness, w.speech_rate) == pytest.approx((0.7, 0.15, 0.15))
    with pytest.raises(ValueError):
        hl.Weights(0, 0, 0).normalized()
    with pytest.raises(ValueError):
        hl.Weights(1, -1, 1).normalized()


def test_fr_hlt_04_base_score() -> None:
    weights = hl.Weights()
    assert hl.base_score(1.0, 1.0, 1.0, weights) == 100.0
    assert hl.base_score(0.0, 0.0, 0.0, weights) == 0.0
    assert hl.base_score(0.6, 1.0, 0.5, weights) == pytest.approx(100 * (0.42 + 0.15 + 0.075))
    # weights that do not sum to 1 are normalized, so the same ratio gives the same score
    assert hl.base_score(0.6, 1.0, 0.5, hl.Weights(14, 3, 3)) == pytest.approx(64.5)


# ---- FR-HLT-05/06/12 merge --------------------------------------------------------------------


def item(key: str, origin: str, score: float, start: float, end: float) -> hl.MergeInput:
    return hl.MergeInput(key, origin, score, start, end)


def test_fr_hlt_05_overlap_ratio() -> None:
    assert hl.overlap_ratio(0, 40, 20, 60) == 0.5
    assert hl.overlap_ratio(0, 100, 10, 30) == 1.0  # contained: relative to the shorter one
    assert hl.overlap_ratio(0, 10, 10, 20) == 0.0
    assert hl.overlap_ratio(0, 0, 0, 10) == 0.0


def test_fr_hlt_05_higher_score_wins_and_reason_recorded() -> None:
    out = {
        o.key: o
        for o in hl.merge_candidates(
            [
                item("a", "gemma", 80, 0, 40),
                item("b", "gemma", 70, 5, 45),  # 87% overlap with a
                item("c", "gemma", 60, 100, 140),
            ]
        )
    }
    assert out["a"].kept and out["a"].rank == 1 and out["a"].agreement_bonus == 0
    assert not out["b"].kept and out["b"].rank is None
    assert out["b"].dropped_reason is not None and "overlaps a higher-scored gemma" in (
        out["b"].dropped_reason
    )
    assert out["c"].kept and out["c"].rank == 2


def test_fr_hlt_05_threshold_is_exclusive() -> None:
    # overlap exactly 50% of the shorter one is not "more than" the threshold
    out = hl.merge_candidates([item("a", "gemma", 80, 0, 40), item("b", "gemma", 70, 20, 60)])
    assert all(o.kept for o in out)


def test_fr_hlt_12_agreement_bonus_once_and_only_across_origins() -> None:
    out = {
        o.key: o
        for o in hl.merge_candidates(
            [
                item("g1", "gemma", 70, 0, 40),
                item("c1", "claude_import", 65, 2, 42),
                item("c2", "claude_import", 60, 4, 44),  # also overlaps g1: no second bonus
                item("g2", "gemma", 50, 200, 240),
                item("g3", "gemma", 45, 205, 245),  # same origin: no bonus for g2
            ],
            bonus=10,
        )
    }
    assert out["g1"].agreement_bonus == 10 and out["g1"].score == 80
    assert out["g2"].agreement_bonus == 0 and out["g2"].score == 50
    assert not out["c1"].kept and not out["c2"].kept
    assert out["c1"].score == 65  # dropped ones keep their own score


def test_fr_hlt_12_bonus_can_change_rank_and_is_clamped() -> None:
    out = {
        o.key: o
        for o in hl.merge_candidates(
            [
                item("a", "gemma", 75, 0, 30),
                item("b", "gemma", 72, 100, 130),
                item("b2", "claude_import", 40, 102, 132),
                item("top", "gemma", 98, 300, 330),
                item("top2", "claude_import", 10, 301, 331),
            ],
            bonus=10,
        )
    }
    assert out["b"].score == 82 and out["b"].rank == 2 and out["a"].rank == 3
    assert out["top"].score == 100  # clamped


def test_fr_hlt_06_top_n_cut_with_reason() -> None:
    items = [item(f"k{i}", "gemma", 90 - i, i * 100, i * 100 + 30) for i in range(5)]
    out = hl.merge_candidates(items, top_n=3)
    assert [o.kept for o in out] == [True, True, True, False, False]
    assert [o.rank for o in out] == [1, 2, 3, None, None]
    assert out[3].dropped_reason == "ranked below the top 3"


def test_fr_hlt_05_deterministic_tie_breaking() -> None:
    items = [
        item("z", "gemma", 50, 0, 30),
        item("a", "claude_import", 50, 0, 30),
        item("m", "gemma", 50, 500, 530),
    ]
    first = hl.merge_candidates(items)
    again = hl.merge_candidates(list(reversed(items)))
    assert {o.key: (o.kept, o.rank) for o in first} == {o.key: (o.kept, o.rank) for o in again}
    # tie on score and span: origin order decides ("claude_import" < "gemma")
    by_key = {o.key: o for o in first}
    assert by_key["a"].kept and not by_key["z"].kept


def test_fr_hlt_05_outcomes_follow_input_order_and_empty() -> None:
    assert hl.merge_candidates([]) == []
    items = [item("x", "gemma", 10, 0, 30), item("y", "gemma", 90, 100, 130)]
    assert [o.key for o in hl.merge_candidates(items)] == ["x", "y"]
