"""Crop path planning and face selection (FR-RND-02): pure functions, no media."""

import math
import random
from collections.abc import Sequence

from app.core import reframe as rf

FPS = 30.0
SRC_W = 1920
CROP_W = rf.crop_width(1080)  # 608


def box(cx: float, size: float = 0.1, score: float = 0.9) -> rf.FaceBox:
    return rf.FaceBox(cx - size / 2, 0.2, cx + size / 2, 0.2 + size * 1.5, score)


def plan(centres: Sequence[float | None], seconds: float, **kw: float) -> list[float]:
    times = [i / 3 for i in range(len(centres))]
    return rf.plan_crop_x(
        times,
        centres,
        duration_s=seconds,
        fps=FPS,
        src_w=SRC_W,
        crop_w=CROP_W,
        params=rf.CropParams(**kw),
    )


def test_fr_rnd_02_crop_width_is_even_and_nine_sixteenths() -> None:
    assert rf.crop_width(1080) == 608
    assert rf.crop_width(720) == 404
    assert rf.crop_width(1080, rf.SPLIT_PANEL_ASPECT) == 1216
    assert rf.crop_width(1080, rf.PORTRAIT_ASPECT, src_w=500) == 500  # never wider than the frame


def test_fr_rnd_02_nms_drops_overlapping_boxes_keeps_best() -> None:
    a = rf.FaceBox(0.40, 0.2, 0.50, 0.4, 0.95)
    b = rf.FaceBox(0.41, 0.2, 0.51, 0.4, 0.80)  # nearly the same face
    c = rf.FaceBox(0.70, 0.2, 0.80, 0.4, 0.70)
    kept = rf.nms([b, c, a], iou_threshold=0.3)
    assert kept == [a, c]


def test_fr_rnd_02_nms_respects_max_out() -> None:
    boxes = [rf.FaceBox(i * 0.1, 0, i * 0.1 + 0.05, 0.1, 0.9 - i * 0.01) for i in range(8)]
    assert len(rf.nms(boxes, 0.3, max_out=3)) == 3


def test_fr_rnd_02_select_track_follows_nearest_face_not_the_biggest() -> None:
    params = rf.CropParams()
    samples = [
        rf.FaceSample(0.0, (box(0.3, 0.14),)),  # first: the only face
        rf.FaceSample(0.33, (box(0.32, 0.10), box(0.8, 0.16))),  # a bigger face appears
        rf.FaceSample(0.66, (box(0.33, 0.10), box(0.8, 0.16))),
    ]
    track = rf.select_track(samples, params)
    assert track == [0.3, 0.32, 0.33]


def test_fr_rnd_02_select_track_picks_new_subject_after_loss() -> None:
    params = rf.CropParams(lost_s=2.0)
    samples = [
        rf.FaceSample(0.0, (box(0.2),)),
        rf.FaceSample(0.33, ()),
        rf.FaceSample(3.0, (box(0.85),)),  # gone for 2.7 s: a different person may take over
    ]
    track = rf.select_track(samples, params)
    assert track == [0.2, None, 0.85]


def test_fr_rnd_02_select_track_ignores_far_face_during_short_loss() -> None:
    params = rf.CropParams(lost_s=2.0, switch_distance=0.4)
    samples = [rf.FaceSample(0.0, (box(0.2),)), rf.FaceSample(0.5, (box(0.9),))]
    assert rf.select_track(samples, params) == [0.2, None]


def test_fr_rnd_02_no_face_gives_a_centre_crop() -> None:
    xs = plan([None] * 30, 10.0)
    assert len(xs) == 300
    assert all(abs(x - (SRC_W - CROP_W) / 2) < 1e-6 for x in xs)


def test_fr_rnd_02_jitter_inside_the_dead_zone_does_not_move_the_crop() -> None:
    rng = random.Random(7)  # noqa: S311
    centres: list[float | None] = [0.5 + rng.uniform(-0.01, 0.01) for _ in range(30)]
    xs = plan(centres, 10.0)
    assert max(xs) - min(xs) < 1.0  # +-0.01 of 1920 px is +-19 px, well inside 10% of 608 px


def test_fr_rnd_02_pan_speed_is_clamped() -> None:
    centres: list[float | None] = [0.2 if i < 10 else 0.8 for i in range(30)]  # speaker jumps
    xs = plan(centres, 10.0, max_speed=0.6)
    per_frame = [abs(b - a) for a, b in zip(xs, xs[1:], strict=False)]
    limit = 0.6 * CROP_W / FPS
    assert max(per_frame) <= limit + 1e-6
    assert xs[-1] > xs[0] + 300  # it does get there


def test_fr_rnd_02_motion_is_smooth_not_stepwise() -> None:
    centres: list[float | None] = [0.3 + 0.2 * i / 29 for i in range(30)]  # slow drift
    xs = plan(centres, 10.0)
    accel = [abs((c - b) - (b - a)) for a, b, c in zip(xs, xs[1:], xs[2:], strict=False)]
    assert max(accel) < 2.0  # px/frame^2: no jumps


def test_fr_rnd_02_face_lost_holds_then_drifts_to_centre() -> None:
    centres: list[float | None] = [0.8] * 6 + [None] * 24  # seen for 2 s, then gone for 8 s
    xs = plan(centres, 10.0, hold_s=1.5)
    centre_x = (SRC_W - CROP_W) / 2
    assert xs[int(2.5 * FPS)] > centre_x + 200  # still holding the last position
    assert abs(xs[-1] - centre_x) <= 0.10 * CROP_W + 1  # back at the centre, within the dead-zone


def test_fr_rnd_02_crop_stays_inside_the_frame() -> None:
    xs = plan([0.0] * 15 + [1.0] * 15, 10.0)
    assert min(xs) >= 0
    assert max(xs) <= SRC_W - CROP_W


def test_fr_rnd_02_every_frame_gets_a_position() -> None:
    assert len(plan([0.5] * 10, 3.3)) == math.ceil(3.3 * FPS)


def test_fr_rnd_03_split_tracks_two_people() -> None:
    samples = [rf.FaceSample(i / 3, (box(0.25), box(0.75))) for i in range(9)]
    tracks = rf.split_tracks(samples)
    assert tracks is not None
    left, right = tracks
    assert all(v is not None and v < 0.5 for v in left)
    assert all(v is not None and v > 0.5 for v in right)


def test_fr_rnd_03_split_tracks_needs_two_persistent_faces() -> None:
    one = [rf.FaceSample(i / 3, (box(0.4),)) for i in range(9)]
    assert rf.split_tracks(one) is None
    brief = [
        rf.FaceSample(i / 3, (box(0.25), box(0.75)) if i == 0 else (box(0.25),)) for i in range(9)
    ]
    assert rf.split_tracks(brief) is None  # second person seen in 1 of 9 samples
    assert rf.split_tracks([]) is None


# --- camera cuts and speaker switches (FR-RND-02) ---

TIMES30 = [i / 3 for i in range(30)]  # 3 samples per second for 10 s


def runs(*parts: tuple[float | None, int]) -> list[float | None]:
    return [value for value, count in parts for _ in range(count)]


def plan_with(
    centres: Sequence[float | None],
    *,
    breaks: Sequence[float] = (),
    pans: Sequence[float] = (),
) -> list[float]:
    return rf.plan_crop_x(
        TIMES30,
        centres,
        duration_s=10.0,
        fps=FPS,
        src_w=SRC_W,
        crop_w=CROP_W,
        params=rf.CropParams(),
        breaks=breaks,
        pans=pans,
    )


def left_for(cx: float) -> float:
    return cx * SRC_W - CROP_W / 2


def test_fr_rnd_02_crop_jumps_on_the_cut_frame() -> None:
    xs = plan_with(runs((0.2, 15), (0.8, 15)), breaks=[5.0 - 0.5 / FPS])
    cut_frame = 150
    assert abs(xs[cut_frame - 1] - left_for(0.2)) < 1.0  # still on the old shot's face
    assert abs(xs[cut_frame] - left_for(0.8)) < 1.0  # already on the new one


def test_fr_rnd_02_no_target_is_interpolated_across_a_cut() -> None:
    xs = plan_with(runs((0.2, 15), (0.8, 15)), breaks=[5.0 - 0.5 / FPS])
    assert all(abs(x - left_for(0.2)) < 1.0 for x in xs[:150])  # nothing drifts early
    assert all(abs(x - left_for(0.8)) < 1.0 for x in xs[150:])


def test_fr_rnd_02_without_breaks_the_same_change_pans_slowly() -> None:
    xs = plan_with(runs((0.2, 15), (0.8, 15)))
    assert max(abs(b - a) for a, b in zip(xs, xs[1:], strict=False)) <= 0.6 * CROP_W / FPS + 1e-6


def test_fr_rnd_02_a_shot_without_faces_is_a_centre_crop_not_the_previous_position() -> None:
    xs = plan_with(runs((0.8, 15), (None, 15)), breaks=[5.0])
    assert abs(xs[160] - (SRC_W - CROP_W) / 2) < 1.0


def test_fr_rnd_02_a_dropped_first_sample_in_a_shot_is_back_filled() -> None:
    xs = plan_with(runs((0.2, 15), (None, 1), (0.8, 14)), breaks=[5.0])
    assert abs(xs[150] - left_for(0.8)) < 1.0


def test_fr_rnd_02_a_pan_event_moves_faster_than_the_slow_follow() -> None:
    centres = runs((0.40, 15), (0.52, 15))  # 0.12 apart: a pan, not a jump
    slow = plan_with(centres)
    fast = plan_with(centres, pans=[5.0])
    i = int(5.0 * FPS) + 12
    assert abs(fast[i] - left_for(0.52)) < abs(slow[i] - left_for(0.52))
    assert (
        max(abs(b - a) for a, b in zip(fast, fast[1:], strict=False)) <= 3.0 * CROP_W / FPS + 1e-6
    )
