"""Mouth activity from raw frames (FR-RND-02): is this face talking?

Pure arithmetic on RGB24 bytes, no numpy, so it runs (and is tested) anywhere. The measure is
the mean absolute grey-level difference of the lower part of a face box between two frames
sampled a fraction of a second apart, minus a share of the same measure on the upper part of
the face. Head and camera movement shifts both parts; talking changes only the mouth region.
"""

from dataclasses import dataclass

PATCH_W = 12
PATCH_H = 6
_SUB = 3  # sample points per patch cell and axis


@dataclass(frozen=True)
class MouthParams:
    lower_from: float = 0.60  # lower region starts this far down the face box
    upper_from: float = 0.10  # upper region spans 0.10..0.50 of the box height
    upper_to: float = 0.50
    side_margin: float = 0.12  # share of the box width cut from each side
    upper_weight: float = 0.3  # share of the upper-part change subtracted


def _grey_patch(
    frame: bytes, width: int, height: int, x1: float, y1: float, x2: float, y2: float
) -> list[float]:
    """PATCH_W x PATCH_H grid of mean luminance over the region (pixel coordinates)."""
    out: list[float] = []
    rw = max(x2 - x1, 1.0)
    rh = max(y2 - y1, 1.0)
    n = PATCH_W * _SUB
    m = PATCH_H * _SUB
    # Pre-compute the sampled pixel columns and rows once.
    cols = [min(width - 1, max(0, int(x1 + rw * (i + 0.5) / n))) for i in range(n)]
    rows = [min(height - 1, max(0, int(y1 + rh * (j + 0.5) / m))) for j in range(m)]
    for cy in range(PATCH_H):
        for cx in range(PATCH_W):
            total = 0
            for j in range(cy * _SUB, cy * _SUB + _SUB):
                base = rows[j] * width
                for i in range(cx * _SUB, cx * _SUB + _SUB):
                    p = (base + cols[i]) * 3
                    total += frame[p] * 3 + frame[p + 1] * 6 + frame[p + 2]
            out.append(total / (10.0 * _SUB * _SUB))
    return out


def _mad(a: list[float], b: list[float]) -> float:
    return sum(abs(x - y) for x, y in zip(a, b, strict=True)) / len(a)


def mouth_activity(
    prev: bytes,
    cur: bytes,
    width: int,
    height: int,
    box: tuple[float, float, float, float],
    params: MouthParams | None = None,
) -> float:
    """Talking evidence (>= 0, grey levels) for one face between two frames.

    `box` is x1, y1, x2, y2 normalised to 0..1. Both frames are read at the same location, so
    detector jitter between samples does not count as motion. 0.0 when a frame has the wrong
    size.
    """
    p = params or MouthParams()
    size = width * height * 3
    if len(prev) != size or len(cur) != size:
        return 0.0
    x1, y1, x2, y2 = box
    bw = (x2 - x1) * width
    bh = (y2 - y1) * height
    if bw < 4 or bh < 4:
        return 0.0
    left = x1 * width + bw * p.side_margin
    right = x2 * width - bw * p.side_margin
    top = y1 * height

    def region(a: float, b: float) -> tuple[float, float, float, float]:
        return (left, top + bh * a, right, top + bh * b)

    lower = region(p.lower_from, 1.0)
    upper = region(p.upper_from, p.upper_to)
    mouth = _mad(_grey_patch(prev, width, height, *lower), _grey_patch(cur, width, height, *lower))
    head = _mad(_grey_patch(prev, width, height, *upper), _grey_patch(cur, width, height, *upper))
    return max(0.0, mouth - p.upper_weight * head)
