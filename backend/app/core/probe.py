"""Parse ffprobe JSON output into plain metadata (FR-SRC-04). Pure: no I/O."""

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any


class ProbeError(ValueError):
    """The probe output does not describe a usable video."""


@dataclass(frozen=True)
class ProbeResult:
    duration_s: float
    width: int
    height: int
    fps: float | None
    video_codec: str
    audio_codec: str | None
    size_bytes: int | None


def parse_frame_rate(value: object) -> float | None:
    """Parse '30000/1001', '25' or '25.0'. Returns None for 0/0, zero or invalid values."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        if "/" in text:
            num_s, den_s = text.split("/", 1)
            num, den = float(num_s), float(den_s)
            if den == 0:
                return None
            rate = num / den
        else:
            rate = float(text)
    except ValueError:
        return None
    if not math.isfinite(rate) or rate <= 0:
        return None
    return round(rate, 3)


def _positive_float(value: object) -> float | None:
    try:
        number = float(str(value))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(number) or number <= 0:
        return None
    return number


def _to_int(value: object) -> int | None:
    try:
        return int(str(value))
    except (TypeError, ValueError):
        return None


def _is_cover_art(stream: Mapping[str, Any]) -> bool:
    disposition = stream.get("disposition")
    return isinstance(disposition, Mapping) and disposition.get("attached_pic") == 1


def _rotation(stream: Mapping[str, Any]) -> int:
    tags = stream.get("tags")
    if isinstance(tags, Mapping):
        rotate = _to_int(tags.get("rotate"))
        if rotate is not None:
            return rotate % 360
    side_data = stream.get("side_data_list")
    if isinstance(side_data, list):
        for item in side_data:
            if isinstance(item, Mapping) and "rotation" in item:
                try:
                    return int(float(str(item["rotation"]))) % 360
                except ValueError:
                    return 0
    return 0


def parse_probe_output(data: Mapping[str, Any]) -> ProbeResult:
    streams_raw = data.get("streams")
    streams = (
        [s for s in streams_raw if isinstance(s, Mapping)] if isinstance(streams_raw, list) else []
    )
    video = next(
        (s for s in streams if s.get("codec_type") == "video" and not _is_cover_art(s)), None
    )
    if video is None:
        raise ProbeError("the file has no video stream")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    width, height = _to_int(video.get("width")), _to_int(video.get("height"))
    if not width or not height or width <= 0 or height <= 0:
        raise ProbeError("the video stream has no valid resolution")
    if _rotation(video) in (90, 270):
        width, height = height, width

    fmt = data.get("format")
    fmt_map: Mapping[str, Any] = fmt if isinstance(fmt, Mapping) else {}
    duration = _positive_float(fmt_map.get("duration")) or _positive_float(video.get("duration"))
    if duration is None:
        raise ProbeError("the file has no readable duration")

    fps = parse_frame_rate(video.get("avg_frame_rate")) or parse_frame_rate(
        video.get("r_frame_rate")
    )
    size = _to_int(fmt_map.get("size"))
    audio_codec = audio.get("codec_name") if audio else None
    return ProbeResult(
        duration_s=round(duration, 3),
        width=width,
        height=height,
        fps=fps,
        video_codec=str(video.get("codec_name") or "unknown"),
        audio_codec=str(audio_codec) if audio_codec else None,
        size_bytes=size if size is not None and size > 0 else None,
    )


def parse_probe_json(text: str) -> ProbeResult:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ProbeError("ffprobe returned output that is not valid JSON") from exc
    if not isinstance(data, dict):
        raise ProbeError("ffprobe returned an unexpected JSON document")
    return parse_probe_output(data)
