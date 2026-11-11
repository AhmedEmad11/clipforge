"""Shot cuts (FR-RND-02): parse ffmpeg scene-detection output and split a clip into shots.

Pure: the ffmpeg pass lives in `adapters/video/`; this module only reads its text. Times are
float seconds relative to the clip start.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

_PTS_TIME = re.compile(r"pts_time:\s*(-?\d+(?:\.\d+)?)")


@dataclass(frozen=True)
class Shot:
    start: float
    end: float  # exclusive


def parse_scene_cuts(output: str) -> list[float]:
    """Cut times from ffmpeg `select='gt(scene,T)',showinfo` (or `metadata=print`) text.

    Every line that carries a `pts_time:` value is one frame that passed the scene filter, so
    it is the first frame of a new shot. Lines without one are ignored. Sorted, de-duplicated.
    """
    times = {round(float(m.group(1)), 4) for m in _PTS_TIME.finditer(output)}
    return sorted(t for t in times if t >= 0.0)


def split_shots(cuts: Sequence[float], duration_s: float, *, min_shot_s: float = 0.4) -> list[Shot]:
    """Shots covering 0..duration. A cut closer than `min_shot_s` to the previous boundary or
    to the end is dropped (flashes and fades are not shot changes)."""
    bounds = [0.0]
    for cut in sorted(cuts):
        if cut - bounds[-1] >= min_shot_s and duration_s - cut >= min_shot_s:
            bounds.append(cut)
    bounds.append(max(duration_s, bounds[-1]))
    return [Shot(a, b) for a, b in zip(bounds, bounds[1:], strict=False)]


def shot_index(shots: Sequence[Shot], t: float) -> int:
    """Index of the shot that contains `t` (the last shot for anything past the end)."""
    for i, shot in enumerate(shots):
        if t < shot.end:
            return i
    return max(0, len(shots) - 1)
