"""Render planning rules (FR-RND-05/08/09/10) and loudnorm parsing (FR-RND-07)."""

from app.core import render_plan as rp
from app.core.captions import PRESET_ORDER

LIMITS = {"tiktok": 600.0, "youtube_shorts": 180.0, "instagram_reels": 180.0}


def test_fr_rnd_08_platform_warnings_only_for_exceeded_limits() -> None:
    assert rp.platform_warnings(60, LIMITS) == []
    assert rp.platform_warnings(180, LIMITS) == []  # exactly at the limit is fine
    got = rp.platform_warnings(200, LIMITS)
    assert [w["platform"] for w in got] == ["youtube_shorts", "instagram_reels"]
    assert "YouTube Shorts" in got[0]["message"]
    assert len(rp.platform_warnings(700, LIMITS)) == 3


def test_fr_rnd_09_length_outside_the_range_is_a_warning() -> None:
    assert rp.length_warning(30, 20, 60) is None
    short = rp.length_warning(10, 20, 60)
    long = rp.length_warning(90, 20, 60)
    assert short and short["kind"] == "length" and "shorter" in short["message"]
    assert long and "longer" in long["message"]


def test_fr_rnd_08_output_fps_is_60_only_for_fast_sources() -> None:
    assert rp.output_fps(None) == 30
    assert rp.output_fps(24.0) == 30
    assert rp.output_fps(29.97) == 30
    assert rp.output_fps(49.9) == 30
    assert rp.output_fps(50.0) == 60
    assert rp.output_fps(59.94) == 60


def test_fr_rnd_09_version_numbers_never_repeat() -> None:
    assert rp.next_version_number([]) == 1
    assert rp.next_version_number([1, 2, 3]) == 4
    assert rp.next_version_number([1, 3]) == 4  # a deleted version 2 is not reused below the max


def test_fr_rnd_09_current_is_latest_done_else_latest() -> None:
    v = rp.VersionView
    assert rp.pick_current([]) is None
    assert rp.pick_current([v(1, "done"), v(2, "running")]) == v(1, "done")
    assert rp.pick_current([v(1, "done"), v(2, "done"), v(3, "failed")]) == v(2, "done")
    assert rp.pick_current([v(1, "failed"), v(2, "queued")]) == v(2, "queued")


def test_fr_rnd_05_style_rotation_varies_within_a_batch() -> None:
    styles = [rp.rotate_style("source-a", i) for i in range(9)]
    assert all(a != b for a, b in zip(styles, styles[1:], strict=False))  # neighbours differ
    assert set(styles) == set(PRESET_ORDER)  # every preset is used
    assert styles == [rp.rotate_style("source-a", i) for i in range(9)]  # deterministic


def test_fr_rnd_05_style_rotation_starts_differently_per_source() -> None:
    starts = {rp.rotate_style(f"source-{i}", 0) for i in range(20)}
    assert len(starts) > 1


def test_fr_rnd_10_thumbnail_time_stays_inside_the_clip() -> None:
    assert rp.default_thumbnail_time(30, 1.0) == 1.0
    assert rp.default_thumbnail_time(0.5, 1.0) == 0.3
    assert rp.default_thumbnail_time(30, -2) == 0.0
    assert rp.default_thumbnail_time(30, 99) == 29.8


LOUDNORM_STDERR = """
[Parsed_loudnorm_0 @ 0x55] 
{
	"input_i" : "-23.41",
	"input_tp" : "-6.60",
	"input_lra" : "5.50",
	"input_thresh" : "-33.80",
	"output_i" : "-14.88",
	"output_tp" : "-1.50",
	"output_lra" : "4.20",
	"output_thresh" : "-25.10",
	"normalization_type" : "dynamic",
	"target_offset" : "0.88"
}
"""


def test_fr_rnd_07_parses_the_loudnorm_measurement() -> None:
    got = rp.parse_loudnorm_json(LOUDNORM_STDERR)
    assert got == {
        "input_i": -23.41,
        "input_tp": -6.6,
        "input_lra": 5.5,
        "input_thresh": -33.8,
        "target_offset": 0.88,
    }


def test_fr_rnd_07_silent_or_garbled_audio_gives_no_measurement() -> None:
    silent = LOUDNORM_STDERR.replace('"-23.41"', '"-inf"')
    assert rp.parse_loudnorm_json(silent) is None
    assert rp.parse_loudnorm_json("no json here") is None
    assert rp.parse_loudnorm_json("{broken") is None
    assert rp.parse_loudnorm_json("{}") is None
