"""FR-SET-01 validation rules and caption-style rotation (pure, no database)."""

from typing import Any

import pytest

from app.core.render_plan import rotate_style
from app.core.runtime_settings import (
    SPECS,
    SettingsValidationError,
    coerce_value,
    validate_values,
)

CURRENT: dict[str, Any] = {
    "clip_min_s": 20.0,
    "clip_max_s": 60.0,
    "highlight_weight_llm": 0.7,
    "highlight_weight_loudness": 0.15,
    "highlight_weight_speech_rate": 0.15,
}


def problems(changes: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, str]:
    with pytest.raises(SettingsValidationError) as info:
        validate_values(changes, current or CURRENT)
    return info.value.problems


def test_fr_set_01_every_spec_has_a_label_and_help() -> None:
    assert len({s.key for s in SPECS}) == len(SPECS)
    assert all(s.label and s.help for s in SPECS)


def test_fr_set_01_valid_values_are_coerced() -> None:
    clean = validate_values(
        {
            "ollama_url": " http://host.docker.internal:11434/ ",
            "highlight_top_n": 20.0,
            "clip_max_s": 45,
            "auto_render": False,
            "caption_styles_enabled": ["impact_pink", "bold_yellow", "bold_yellow"],
        },
        CURRENT,
    )
    assert clean["ollama_url"] == "http://host.docker.internal:11434"
    assert clean["highlight_top_n"] == 20 and isinstance(clean["highlight_top_n"], int)
    assert clean["clip_max_s"] == 45.0
    assert clean["caption_styles_enabled"] == ["bold_yellow", "impact_pink"]


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("ollama_url", "ftp://x"),
        ("ollama_url", "http://"),
        ("ollama_url", "http://user:pw@host"),
        ("ollama_url", ""),
        ("ollama_model", "   "),
        ("whisper_model", ""),
        ("whisper_model", "two words"),
        ("whisper_device", "tpu"),
        ("default_language", "fr"),
        ("highlight_top_n", 0),
        ("highlight_top_n", 51),
        ("highlight_top_n", 2.5),
        ("highlight_top_n", True),
        ("highlight_weight_llm", -0.1),
        ("highlight_weight_llm", "0.5"),
        ("highlight_dedup_threshold", 0),
        ("highlight_dedup_threshold", 1.5),
        ("highlight_agreement_bonus", -1),
        ("caption_styles_enabled", []),
        ("caption_styles_enabled", ["nope"]),
        ("render_default_layout", "wide"),
        ("hook_seconds", 11),
        ("scene_cut_threshold", 0.0),
        ("scene_cut_threshold", 1.0),
        ("face_sample_fps", 1),
        ("face_sample_fps", 30),
        ("follow_active_speaker", "on"),
        ("auto_render", "yes"),
        ("clip_min_s", float("nan")),
        ("not_a_setting", 1),
    ],
)
def test_fr_set_01_invalid_values_are_refused(key: str, value: Any) -> None:
    assert key in problems({key: value})


def test_fr_set_01_clip_min_must_be_below_max() -> None:
    assert "clip_min_s" in problems({"clip_min_s": 60})
    assert "clip_min_s" in problems({"clip_max_s": 10})  # checked against the current min
    assert validate_values({"clip_min_s": 5, "clip_max_s": 8}, CURRENT)


def test_fr_set_01_weights_cannot_all_be_zero() -> None:
    zero = {
        "highlight_weight_llm": 0,
        "highlight_weight_loudness": 0,
        "highlight_weight_speech_rate": 0,
    }
    assert any("zero" in m for m in problems(zero).values())
    # Zeroing two of three is fine when the third stays positive.
    assert validate_values(
        {"highlight_weight_loudness": 0, "highlight_weight_speech_rate": 0}, CURRENT
    )


def test_fr_set_01_all_problems_are_reported_together() -> None:
    found = problems({"highlight_top_n": 0, "ollama_url": "nope"})
    assert set(found) == {"highlight_top_n", "ollama_url"}


def test_fr_set_01_coerce_value_rejects_unknown_key() -> None:
    with pytest.raises(ValueError):
        coerce_value("nope", 1)


def test_fr_set_01_rotation_uses_only_enabled_styles() -> None:
    styles = {rotate_style("src", i, ["clean_white"]) for i in range(6)}
    assert styles == {"clean_white"}
    pair = [rotate_style("src", i, ["bold_yellow", "impact_pink"]) for i in range(4)]
    assert set(pair) == {"bold_yellow", "impact_pink"} and pair[0] != pair[1]
    assert rotate_style("src", 0, []) == rotate_style("src", 0)  # empty falls back to all


def test_fr_set_01_whisper_style_hint_may_be_empty_but_not_huge() -> None:
    assert coerce_value("whisper_style_hint", "  Hello, there.  ") == "Hello, there."
    assert coerce_value("whisper_style_hint", "") == ""  # empty turns the hint off
    assert "400" in problems({"whisper_style_hint": "x" * 401})["whisper_style_hint"]


def test_fr_hlt_03_clip_overrun_is_bounded() -> None:
    assert coerce_value("clip_overrun_s", 10) == 10.0
    assert "clip_overrun_s" in problems({"clip_overrun_s": -1})


def test_fr_rnd_02_face_and_speaker_settings_are_editable() -> None:
    clean = validate_values(
        {"follow_active_speaker": False, "scene_cut_threshold": 0.25, "face_sample_fps": 8},
        CURRENT,
    )
    assert clean == {
        "follow_active_speaker": False,
        "scene_cut_threshold": 0.25,
        "face_sample_fps": 8.0,
    }
