"""Pure reframing logic (FR-RND-02): face boxes in, a smooth 9:16 crop path out.

No I/O and no numpy. Face boxes are normalized to 0..1 of the source frame. Times are float
seconds relative to the clip start.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

# Output frame is 9:16; split panels are 9:8 (two stacked into 9:16).
PORTRAIT_ASPECT = (9, 16)
SPLIT_PANEL_ASPECT = (9, 8)


@dataclass(frozen=True)
class FaceBox:
    x1: float
    y1: float
    x2: float
    y2: float
    score: float = 1.0

    @property
    def cx(self) -> float:
        return (self.x1 + self.x2) / 2

    @property
    def area(self) -> float:
        return max(0.0, self.x2 - self.x1) * max(0.0, self.y2 - self.y1)


@dataclass(frozen=True)
class FaceSample:
    t: float
    faces: tuple[FaceBox, ...]


@dataclass(frozen=True)
class CropParams:
    ema_tau_s: float = 0.4
    dead_zone: float = 0.10  # fraction of crop width
    max_speed: float = 0.6  # crop widths per second
    hold_s: float = 1.5
    switch_distance: float = 0.4  # normalized x distance above which a face is a new subject
    lost_s: float = 2.0  # after this long without a face the next face may be a different one


def iou(a: FaceBox, b: FaceBox) -> float:
    ix = max(0.0, min(a.x2, b.x2) - max(a.x1, b.x1))
    iy = max(0.0, min(a.y2, b.y2) - max(a.y1, b.y1))
    inter = ix * iy
    union = a.area + b.area - inter
    return inter / union if union > 0 else 0.0


def nms(boxes: Sequence[FaceBox], iou_threshold: float, max_out: int = 20) -> list[FaceBox]:
    """Greedy non-maximum suppression: highest score first, drop boxes that overlap a kept one."""
    kept: list[FaceBox] = []
    for box in sorted(boxes, key=lambda b: -b.score):
        if all(iou(box, k) <= iou_threshold for k in kept):
            kept.append(box)
            if len(kept) >= max_out:
                break
    return kept


def crop_width(
    src_h: int, aspect: tuple[int, int] = PORTRAIT_ASPECT, src_w: int | None = None
) -> int:
    """Even crop width for the aspect at full source height, capped at the source width."""
    width = round(src_h * aspect[0] / aspect[1] / 2) * 2
    if src_w is not None:
        width = min(width, src_w - src_w % 2)
    return max(2, width)


def select_track(samples: Sequence[FaceSample], params: CropParams) -> list[float | None]:
    """The x center (0..1) of the followed face per sample, None when no face was seen.

    The first face is the largest. After that the face nearest to the previous position is kept
    (no ping-pong between two people). A face further than `switch_distance` away is treated as
    a new subject only after the old one has been missing for `lost_s`; until then it is ignored.
    """
    result: list[float | None] = []
    current: float | None = None
    last_seen_t = -math.inf
    for sample in samples:
        if not sample.faces:
            result.append(None)
            continue
        lost = sample.t - last_seen_t > params.lost_s
        if current is None or lost:
            face = max(sample.faces, key=lambda f: f.area * f.score)
            current = face.cx
        else:
            nearest = min(sample.faces, key=lambda f: abs(f.cx - (current or 0.0)))
            if abs(nearest.cx - current) > params.switch_distance:
                result.append(None)
                continue
            current = nearest.cx
        last_seen_t = sample.t
        result.append(current)
    return result


def _target_series(
    points: list[tuple[float, float]],
    frame_times: Sequence[float],
    centre_px: float,
    hold_s: float,
    sample_step: float,
) -> list[float]:
    """Per-frame target centre in pixels: interpolate between seen points, hold briefly after
    the last one, and fall back to the frame centre when the face has been gone too long."""
    out: list[float] = []
    j = 0  # index of the first point with t >= frame time
    for t in frame_times:
        while j < len(points) and points[j][0] < t:
            j += 1
        prev = points[j - 1] if j > 0 else None
        nxt = points[j] if j < len(points) else None
        if prev and nxt and nxt[0] - prev[0] <= hold_s + sample_step:
            span = nxt[0] - prev[0]
            frac = 0.0 if span <= 0 else (t - prev[0]) / span
            out.append(prev[1] + (nxt[1] - prev[1]) * frac)
        elif prev and t - prev[0] <= hold_s:
            out.append(prev[1])
        elif nxt and nxt[0] - t < 1e-9:
            out.append(nxt[1])
        else:
            out.append(centre_px)
    return out


def plan_crop_x(
    times: Sequence[float],
    centres: Sequence[float | None],
    *,
    duration_s: float,
    fps: float,
    src_w: int,
    crop_w: int,
    params: CropParams,
) -> list[float]:
    """Left edge (source pixels) of the crop window for every output frame.

    1. Sparse face positions become a per-frame target: linear between detections, held for
       `hold_s` when the face disappears, then drifting to the centre (center-crop fallback).
    2. An exponential moving average (time constant `ema_tau_s`) removes detector noise.
    3. A dead-zone follower pans only when the face is more than `dead_zone` crop widths from
       the window centre, by the excess only (continuous, so no snapping), and never faster than
       `max_speed` crop widths per second.
    4. The window is clamped inside the frame.
    """
    n = max(1, math.ceil(duration_s * fps))
    dt = 1.0 / fps
    frame_times = [i * dt for i in range(n)]
    centre_px = src_w / 2
    points = [(t, c * src_w) for t, c in zip(times, centres, strict=True) if c is not None]
    step = min((b - a for a, b in zip(times, times[1:], strict=False)), default=1.0)
    target = _target_series(points, frame_times, centre_px, params.hold_s, max(step, 1e-3))

    alpha = 1.0 - math.exp(-dt / max(params.ema_tau_s, 1e-3))
    dead = params.dead_zone * crop_w
    vmax = params.max_speed * crop_w * dt
    ema = target[0]
    pos = ema
    left_min, left_max = 0.0, float(max(0, src_w - crop_w))
    xs: list[float] = []
    for value in target:
        ema += alpha * (value - ema)
        diff = ema - pos
        excess = abs(diff) - dead
        if excess > 0:
            pos += math.copysign(min(excess, vmax), diff)
        xs.append(min(left_max, max(left_min, pos - crop_w / 2)))
    return xs


def split_tracks(
    samples: Sequence[FaceSample], *, min_presence: float = 0.3
) -> tuple[list[float | None], list[float | None]] | None:
    """Left and right speaker tracks for the `split` layout, or None when the clip does not
    show two persistent people.

    Face centres are split into two groups at the largest gap between sorted x values (1D
    clustering). Both groups must be seen in at least `min_presence` of the samples and sit
    at least 0.2 apart, otherwise the clip is not a two-person shot.
    """
    centres = sorted(f.cx for s in samples for f in s.faces)
    if len(centres) < 2 or not samples:
        return None
    gaps = [(b - a, (a + b) / 2) for a, b in zip(centres, centres[1:], strict=False)]
    gap, boundary = max(gaps)
    if gap < 0.15:
        return None
    left: list[float | None] = []
    right: list[float | None] = []
    for s in samples:
        lefts = [f for f in s.faces if f.cx < boundary]
        rights = [f for f in s.faces if f.cx >= boundary]
        left.append(max(lefts, key=lambda f: f.area * f.score).cx if lefts else None)
        right.append(max(rights, key=lambda f: f.area * f.score).cx if rights else None)
    presence_l = sum(1 for v in left if v is not None) / len(samples)
    presence_r = sum(1 for v in right if v is not None) / len(samples)
    if presence_l < min_presence or presence_r < min_presence:
        return None
    return left, right
