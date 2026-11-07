"""FR-HLT-04: parse ffmpeg astats/ametadata output (sample captured from ffmpeg 7.1)."""

from app.adapters.video.ffmpeg import build_loudness_args
from app.core.loudness import SILENCE_FLOOR_DB, parse_rms_series

SAMPLE = """frame:0    pts:0       pts_time:0
lavfi.astats.Overall.RMS_level=-21.073583
frame:1    pts:16000   pts_time:1
lavfi.astats.Overall.RMS_level=-21.073571
frame:2    pts:32000   pts_time:2
lavfi.astats.Overall.RMS_level=-inf
frame:3    pts:48000   pts_time:3
lavfi.astats.Overall.RMS_level=-30.5
"""


def test_fr_hlt_04_parses_one_value_per_second() -> None:
    series = parse_rms_series(SAMPLE)
    assert series == [-21.073583, -21.073571, SILENCE_FLOOR_DB, -30.5]


def test_fr_hlt_04_missing_seconds_are_floored_and_garbage_ignored() -> None:
    text = (
        "noise line\nframe:0 pts:0 pts_time:0\nlavfi.astats.Overall.RMS_level=-10\n"
        "frame:3 pts:48000 pts_time:3\nlavfi.astats.Overall.RMS_level=nan\n"
        "lavfi.astats.Overall.RMS_level=abc\n"
    )
    assert parse_rms_series(text) == [-10.0, SILENCE_FLOOR_DB, SILENCE_FLOOR_DB, SILENCE_FLOOR_DB]


def test_fr_hlt_04_empty_output() -> None:
    assert parse_rms_series("") == []


def test_fr_hlt_04_ffmpeg_args_are_a_list_without_shell() -> None:
    args = build_loudness_args("/x/audio.wav")
    assert isinstance(args, list) and args[0] == "ffmpeg" and "/x/audio.wav" in args
    assert any("astats" in a and "file=-" in a for a in args)
