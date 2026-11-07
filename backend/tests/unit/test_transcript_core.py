"""FR-TRN-02 / FR-TRN-06: transcript post-processing and engine selection."""

import pytest

from app.core.transcript import (
    LanguageError,
    RawSegment,
    RawWord,
    check_language,
    choose_engine,
    normalize_segments,
)


def w(start: float, end: float, text: str, prob: float | None = 0.9) -> RawWord:
    return RawWord(start, end, text, prob)


def test_fr_trn_02_indices_are_global_and_contiguous() -> None:
    segs = normalize_segments(
        [
            RawSegment(0, 2, " Hello world", (w(0, 1, " Hello"), w(1, 2, " world"))),
            RawSegment(2, 4, " again", (w(2, 3, " again"),)),
        ]
    )
    assert [s.idx for s in segs] == [0, 1]
    assert [x.idx for s in segs for x in s.words] == [0, 1, 2]
    assert segs[0].words[0].text == "Hello"
    assert segs[0].text == "Hello world"


def test_fr_trn_02_empty_words_dropped_and_empty_segments_removed() -> None:
    segs = normalize_segments(
        [
            RawSegment(0, 1, "  ", (w(0, 1, "  "),)),
            RawSegment(1, 2, "ok", (w(1, 1.5, " "), w(1.5, 2, "ok"))),
        ]
    )
    assert len(segs) == 1
    assert segs[0].idx == 0
    assert [x.text for x in segs[0].words] == ["ok"]
    assert segs[0].words[0].idx == 0


def test_fr_trn_02_timestamp_repair() -> None:
    segs = normalize_segments(
        [
            RawSegment(
                0,
                5,
                "a b c d",
                (w(0, 2, "a"), w(1.5, 1.0, "b"), w(3, 4, "c"), w(9, 12, "d")),
            )
        ],
        duration_s=10,
    )
    words = segs[0].words
    assert (words[0].start_s, words[0].end_s) == (0, 2)
    assert (words[1].start_s, words[1].end_s) == (2, 2)  # starts after previous end, end >= start
    assert (words[2].start_s, words[2].end_s) == (3, 4)
    assert (words[3].start_s, words[3].end_s) == (9, 10)  # clamped to duration
    starts = [x.start_s for x in words]
    assert starts == sorted(starts)
    assert all(x.end_s >= x.start_s for x in words)
    assert (segs[0].start_s, segs[0].end_s) == (0, 10)


def test_negative_times_clamped_and_no_duration_limit() -> None:
    segs = normalize_segments([RawSegment(-1, 1, "x", (w(-1, 1, "x"),))])
    assert (segs[0].words[0].start_s, segs[0].words[0].end_s) == (0, 1)
    far = normalize_segments([RawSegment(0, 1, "x", (w(500, 600, "x"),))], duration_s=None)
    assert far[0].words[0].end_s == 600


def test_segment_without_words_keeps_text_and_monotonic_bounds() -> None:
    segs = normalize_segments(
        [
            RawSegment(0, 3, "first", (w(0, 3, "first"),)),
            RawSegment(2, 1, " lonely ", ()),
        ],
        duration_s=4,
    )
    assert segs[1].text == "lonely"
    assert (segs[1].start_s, segs[1].end_s) == (3, 3)
    assert segs[1].words == []


def test_segment_text_filled_from_words_when_blank() -> None:
    segs = normalize_segments([RawSegment(0, 1, "", (w(0, 1, "hey"),))])
    assert segs[0].text == "hey"


def test_prob_and_quality_fields_pass_through() -> None:
    segs = normalize_segments([RawSegment(0, 1, "a", (w(0, 1, "a", 0.5),), -0.2, 0.01)])
    assert segs[0].words[0].prob == 0.5
    assert (segs[0].avg_logprob, segs[0].no_speech_prob) == (-0.2, 0.01)


def test_empty_input() -> None:
    assert normalize_segments([]) == []


def test_fr_trn_06_language_check() -> None:
    check_language("en", 0.99, require_english=True, threshold=0.6)
    check_language("fr", 0.3, require_english=True, threshold=0.6)  # unsure: allowed
    check_language("fr", 0.99, require_english=False, threshold=0.6)
    check_language(None, 0.0, require_english=True, threshold=0.6)
    with pytest.raises(LanguageError) as excinfo:
        check_language("fr", 0.97, require_english=True, threshold=0.6)
    assert excinfo.value.language == "fr"
    assert excinfo.value.probability == 0.97


@pytest.mark.parametrize(
    ("device", "cuda", "expected"),
    [
        ("auto", 1, ("cuda", "big", "float16")),
        ("auto", 0, ("cpu", "small", "int8")),
        ("cuda", 0, ("cuda", "big", "float16")),
        ("cpu", 2, ("cpu", "small", "int8")),
    ],
)
def test_fr_trn_02_engine_choice(device: str, cuda: int, expected: tuple[str, str, str]) -> None:
    choice = choose_engine(
        device_setting=device,
        cuda_device_count=cuda,
        model="big",
        cpu_model="small",
        compute_type="auto",
    )
    assert (choice.device, choice.model, choice.compute_type) == expected


def test_explicit_compute_type_and_bad_device() -> None:
    choice = choose_engine(
        device_setting="cpu",
        cuda_device_count=0,
        model="big",
        cpu_model="small",
        compute_type="float32",
    )
    assert choice.compute_type == "float32"
    with pytest.raises(ValueError, match="whisper_device"):
        choose_engine(
            device_setting="tpu",
            cuda_device_count=0,
            model="a",
            cpu_model="b",
            compute_type="auto",
        )
