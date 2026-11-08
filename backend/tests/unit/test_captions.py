"""ASS caption and hook generation (FR-RND-04/05/06): snapshots plus behaviour tests.

Set UPDATE_SNAPSHOTS=1 to rewrite the expected .ass files after an intended change."""

import json
import os
from pathlib import Path

import pytest

from app.core import captions as cap

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
OFFSET = 100.0
HOOK = "Nobody told me this about lifting"


def load_words() -> list[cap.CaptionWord]:
    raw = json.loads((FIXTURES / "captions_words.json").read_text())
    return [
        cap.CaptionWord(w["idx"], w["start_s"] + OFFSET, w["end_s"] + OFFSET, w["text"])
        for w in raw
    ]


def clip_words() -> list[cap.CaptionWord]:
    return cap.words_for_clip(load_words(), OFFSET, OFFSET + 12.0)


@pytest.mark.parametrize("preset_id", list(cap.PRESETS))
def test_fr_rnd_04_ass_snapshot(preset_id: str) -> None:
    ass = cap.build_ass(
        clip_words(), cap.PRESETS[preset_id], duration_s=12.0, hook_text=HOOK, hook_seconds=3.0
    )
    path = FIXTURES / f"captions_{preset_id}.ass"
    if os.environ.get("UPDATE_SNAPSHOTS"):
        path.write_text(ass, encoding="utf-8")
    assert ass == path.read_text(encoding="utf-8")


def dialogues(ass: str, style: str) -> list[str]:
    return [
        line for line in ass.splitlines() if line.startswith("Dialogue") and f",{style}," in line
    ]


def test_fr_rnd_04_play_res_is_1080x1920() -> None:
    ass = cap.build_ass([], cap.PRESETS[cap.DEFAULT_PRESET], duration_s=5)
    assert "PlayResX: 1080" in ass and "PlayResY: 1920" in ass


def test_fr_rnd_04_words_for_clip_shifts_to_clip_time_and_filters() -> None:
    words = cap.words_for_clip(load_words(), OFFSET + 1.0, OFFSET + 4.0)
    assert words[0].start_s >= 0
    assert all(0 <= w.start_s <= w.end_s <= 3.0 for w in words)
    assert words[0].text == "is"  # a word belongs to the clip when its midpoint does
    assert cap.words_for_clip([], 0, 5) == []


def test_fr_rnd_04_phrases_respect_limits_and_punctuation() -> None:
    preset = cap.PRESETS["bold_yellow"]  # 3 words, 20 chars
    phrases = cap.group_phrases(clip_words(), preset)
    texts = [" ".join(w.text for w in p) for p in phrases]
    assert all(len(p) <= preset.max_words for p in phrases)
    assert all(len(t) <= preset.max_chars for t in texts)
    assert any(t.endswith("thing,") for t in texts)  # clause end after two+ words
    assert any(t.endswith("first.") for t in texts)  # sentence end always breaks
    assert [w.idx for p in phrases for w in p] == [w.idx for w in clip_words()]  # nothing lost


def test_fr_rnd_04_long_pause_starts_a_new_phrase() -> None:
    preset = cap.PRESETS["clean_white"]
    words = [
        cap.CaptionWord(0, 0.0, 0.3, "one"),
        cap.CaptionWord(1, 0.35, 0.6, "two"),
        cap.CaptionWord(2, 2.0, 2.3, "three"),
    ]
    phrases = cap.group_phrases(words, preset)
    assert [len(p) for p in phrases] == [2, 1]


def test_fr_rnd_04_active_word_is_highlighted_once_per_event() -> None:
    preset = cap.PRESETS["bold_yellow"]
    ass = cap.build_ass(clip_words(), preset, duration_s=12.0)
    for line in dialogues(ass, "Caption"):
        assert line.count(f"{{\\1c{preset.highlight}}}") == 1


def test_fr_rnd_04_events_do_not_overlap_and_stay_in_the_clip() -> None:
    ass = cap.build_ass(clip_words(), cap.PRESETS["clean_white"], duration_s=12.0)
    spans = []
    for line in dialogues(ass, "Caption"):
        _, start, end, *_ = line.split(",", 3)
        spans.append((start, end))
    assert spans == sorted(spans)
    for (_, prev_end), (start, _) in zip(spans, spans[1:], strict=False):
        assert prev_end <= start  # centisecond strings of equal width compare in time order
    assert all(end <= "0:00:12.00" for _, end in spans)


def test_fr_rnd_05_presets_differ_and_use_bundled_fonts() -> None:
    assert len(cap.PRESETS) >= 3
    fonts_dir = Path(__file__).resolve().parents[2] / "app" / "assets" / "fonts"
    for preset in cap.PRESETS.values():
        assert (fonts_dir / preset.font_file).is_file()  # FR-RND-11
    looks = {
        (p.font, p.primary, p.highlight, p.uppercase, p.margin_v) for p in cap.PRESETS.values()
    }
    assert len(looks) == len(cap.PRESETS)


def test_fr_rnd_05_uppercase_follows_the_preset() -> None:
    words = [cap.CaptionWord(0, 0, 0.5, "Hello")]
    upper = cap.build_ass(words, cap.PRESETS["bold_yellow"], duration_s=2)
    lower = cap.build_ass(words, cap.PRESETS["clean_white"], duration_s=2)
    assert "HELLO" in upper and "Hello" not in upper
    assert "Hello" in lower


def test_fr_rnd_06_hook_shows_for_the_first_seconds_only() -> None:
    ass = cap.build_ass(
        clip_words(), cap.PRESETS["clean_white"], duration_s=12.0, hook_text=HOOK, hook_seconds=3.0
    )
    hook = dialogues(ass, "Hook")
    assert len(hook) == 1
    assert ",0:00:00.00,0:00:03.00,Hook," in hook[0]
    assert HOOK in hook[0]


def test_fr_rnd_06_hook_is_optional_and_clamped_to_the_clip() -> None:
    preset = cap.PRESETS["clean_white"]
    assert dialogues(cap.build_ass([], preset, duration_s=5, hook_text=""), "Hook") == []
    assert dialogues(cap.build_ass([], preset, duration_s=5, hook_text=None), "Hook") == []
    assert (
        dialogues(cap.build_ass([], preset, duration_s=5, hook_text="x", hook_seconds=0), "Hook")
        == []
    )
    short = dialogues(
        cap.build_ass([], preset, duration_s=2, hook_text="x", hook_seconds=3), "Hook"
    )
    assert ",0:00:02.00,Hook," in short[0]


def test_fr_rnd_06_long_hooks_are_shrunk() -> None:
    preset = cap.PRESETS["clean_white"]
    short = cap.build_ass([], preset, duration_s=5, hook_text="Short hook")
    long = cap.build_ass([], preset, duration_s=5, hook_text="word " * 20)
    assert "\\fs" not in dialogues(short, "Hook")[0]
    assert "\\fs" in dialogues(long, "Hook")[0]


def test_fr_rnd_04_ass_special_characters_are_neutralised() -> None:
    words = [cap.CaptionWord(0, 0, 0.5, "{\\an8}hack"), cap.CaptionWord(1, 0.5, 1.0, "a}b")]
    ass = cap.build_ass(words, cap.PRESETS["clean_white"], duration_s=2, hook_text="{x}\ny")
    body = "\n".join(dialogues(ass, "Caption") + dialogues(ass, "Hook"))
    assert "\\an8" not in body
    assert "{x}" not in body


def test_fr_rnd_04_override_single_words_by_global_index() -> None:
    words = clip_words()
    target = words[3]
    out = cap.apply_overrides(words, cap.CaptionOverrides(words={target.idx: "FIXED"}))
    assert out[3].text == "FIXED"
    assert (out[3].start_s, out[3].end_s) == (target.start_s, target.end_s)
    assert [w.text for w in out[:3]] == [w.text for w in words[:3]]


def test_fr_rnd_04_override_empty_text_removes_the_word() -> None:
    words = clip_words()
    out = cap.apply_overrides(words, cap.CaptionOverrides(words={words[0].idx: " "}))
    assert len(out) == len(words) - 1


def test_fr_rnd_04_full_text_override_same_token_count_keeps_timing() -> None:
    words = [cap.CaptionWord(i, i * 0.5, i * 0.5 + 0.4, f"w{i}") for i in range(3)]
    out = cap.apply_overrides(words, cap.CaptionOverrides(full_text="alpha beta gamma"))
    assert [w.text for w in out] == ["alpha", "beta", "gamma"]
    assert [(w.start_s, w.end_s) for w in out] == [(w.start_s, w.end_s) for w in words]


def test_fr_rnd_04_full_text_override_different_count_spans_the_speech() -> None:
    words = [cap.CaptionWord(i, i * 0.5, i * 0.5 + 0.4, f"w{i}") for i in range(3)]
    out = cap.apply_overrides(words, cap.CaptionOverrides(full_text="one two three four five six"))
    assert len(out) == 6
    assert out[0].start_s == words[0].start_s and out[-1].end_s == words[-1].end_s
    assert all(a.end_s == b.start_s for a, b in zip(out, out[1:], strict=False))


def test_fr_rnd_04_overrides_from_json() -> None:
    assert cap.CaptionOverrides.from_json(None) is None
    assert cap.CaptionOverrides.from_json({}) is None
    assert cap.CaptionOverrides.from_json({"full_text": "  "}) is None
    got = cap.CaptionOverrides.from_json({"words": {"12": "x"}, "full_text": "all new"})
    assert got is not None and got.words == {12: "x"} and got.full_text == "all new"
    assert cap.apply_overrides([], got) == []
