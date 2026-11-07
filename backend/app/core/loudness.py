"""Parse ffmpeg `astats` + `ametadata=print` output into a per-second loudness series (FR-HLT-04).

Pure: the ffmpeg call lives in adapters/video/ffmpeg.py. One value per second: the RMS level in
dBFS of that second of audio. Digital silence (`-inf`) is floored so the series stays finite.
"""

import math
import re

SILENCE_FLOOR_DB = -120.0
_FRAME = re.compile(r"^frame:\d+\s+pts:\S+\s+pts_time:(?P<t>\S+)")
_VALUE = re.compile(r"^lavfi\.astats\.Overall\.RMS_level=(?P<v>\S+)")


def parse_rms_series(output: str, interval_s: float = 1.0) -> list[float]:
    """One RMS dB value per `interval_s` bin, indexed by bin number. Missing bins are floored."""
    points: dict[int, float] = {}
    pts_time: float | None = None
    for raw in output.splitlines():
        line = raw.strip()
        frame = _FRAME.match(line)
        if frame:
            try:
                pts_time = float(frame.group("t"))
            except ValueError:
                pts_time = None
            continue
        value = _VALUE.match(line)
        if not value:
            continue
        index = int(pts_time / interval_s + 1e-6) if pts_time is not None else len(points)
        text = value.group("v").lower()
        if text in ("-inf", "nan", "inf"):
            number = SILENCE_FLOOR_DB
        else:
            try:
                number = float(text)
            except ValueError:
                number = SILENCE_FLOOR_DB
            if not math.isfinite(number):
                number = SILENCE_FLOOR_DB
        points[index] = max(number, SILENCE_FLOOR_DB)
        pts_time = None
    if not points:
        return []
    return [points.get(i, SILENCE_FLOOR_DB) for i in range(max(points) + 1)]
