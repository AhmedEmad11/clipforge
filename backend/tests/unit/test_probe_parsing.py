"""FR-SRC-04: ffprobe output parsing."""

import json
from pathlib import Path

import pytest

from app.core.probe import ProbeError, parse_frame_rate, parse_probe_json, parse_probe_output

FIXTURE = Path(__file__).parents[1] / "fixtures" / "tiny.ffprobe.json"


def _video(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "codec_type": "video",
        "codec_name": "h264",
        "width": 1920,
        "height": 1080,
        "avg_frame_rate": "30000/1001",
        "r_frame_rate": "30000/1001",
    }
    return base | over


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("30000/1001", 29.97),
        ("25/1", 25.0),
        ("24", 24.0),
        ("29.97", 29.97),
        ("0/0", None),
        ("0/1", None),
        ("", None),
        (None, None),
        ("abc", None),
        ("1/x", None),
        ("-5/1", None),
        ("nan", None),
    ],
)
def test_parse_frame_rate(raw: object, expected: float | None) -> None:
    assert parse_frame_rate(raw) == expected


def test_parses_real_ffprobe_fixture() -> None:
    result = parse_probe_json(FIXTURE.read_text())
    assert result.width == 320
    assert result.height == 240
    assert result.fps == 25.0
    assert result.video_codec == "h264"
    assert result.audio_codec == "aac"
    assert result.duration_s == pytest.approx(2.0, abs=0.1)
    assert result.size_bytes and result.size_bytes > 0


def test_fractional_fps_and_format_duration() -> None:
    data = {
        "streams": [_video(), {"codec_type": "audio", "codec_name": "opus"}],
        "format": {"duration": "3600.5", "size": "12345"},
    }
    result = parse_probe_output(data)
    assert result.fps == 29.97
    assert result.duration_s == 3600.5
    assert result.audio_codec == "opus"
    assert result.size_bytes == 12345


def test_falls_back_to_r_frame_rate_when_avg_is_zero() -> None:
    data = {
        "streams": [_video(avg_frame_rate="0/0", r_frame_rate="25/1")],
        "format": {"duration": "1"},
    }
    assert parse_probe_output(data).fps == 25.0


def test_falls_back_to_stream_duration() -> None:
    data = {"streams": [_video(duration="12.25")], "format": {}}
    assert parse_probe_output(data).duration_s == 12.25


def test_no_audio_stream_is_ok() -> None:
    result = parse_probe_output({"streams": [_video()], "format": {"duration": "2"}})
    assert result.audio_codec is None


def test_missing_video_stream_fails() -> None:
    data = {"streams": [{"codec_type": "audio"}], "format": {"duration": "2"}}
    with pytest.raises(ProbeError, match="no video stream"):
        parse_probe_output(data)


def test_cover_art_is_not_a_video_stream() -> None:
    cover = _video(disposition={"attached_pic": 1})
    with pytest.raises(ProbeError, match="no video stream"):
        parse_probe_output({"streams": [cover], "format": {"duration": "2"}})


def test_empty_and_malformed_streams() -> None:
    with pytest.raises(ProbeError):
        parse_probe_output({})
    with pytest.raises(ProbeError):
        parse_probe_output({"streams": "nope"})


def test_missing_resolution_fails() -> None:
    data = {"streams": [_video(width=0)], "format": {"duration": "2"}}
    with pytest.raises(ProbeError, match="resolution"):
        parse_probe_output(data)


def test_missing_duration_fails() -> None:
    with pytest.raises(ProbeError, match="duration"):
        parse_probe_output({"streams": [_video()], "format": {"duration": "N/A"}})


@pytest.mark.parametrize("text", ["not json", "[]", '"x"', ""])
def test_bad_json(text: str) -> None:
    with pytest.raises(ProbeError):
        parse_probe_json(text)


def test_rotation_swaps_dimensions() -> None:
    data = {
        "streams": [_video(side_data_list=[{"rotation": -90}])],
        "format": {"duration": "2"},
    }
    result = parse_probe_output(data)
    assert (result.width, result.height) == (1080, 1920)
    tagged = {"streams": [_video(tags={"rotate": "90"})], "format": {"duration": "2"}}
    assert parse_probe_output(tagged).width == 1080


def test_json_roundtrip_string() -> None:
    text = json.dumps({"streams": [_video()], "format": {"duration": "1"}})
    assert parse_probe_json(text).height == 1080
