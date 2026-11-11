"""Shot-aware subject choice and active-speaker following (FR-RND-02): synthetic samples."""

from app.core import reframe as rf
from app.core import speaker as sp
from app.core.shots import Shot, split_shots

STEP = 1 / 6
CROP_FRAC = 608 / 1920
LEFT, RIGHT = 0.30, 0.70


def face(cx: float, activity: float = 0.0, size: float = 0.10) -> rf.FaceBox:
    return rf.FaceBox(cx - size / 2, 0.2, cx + size / 2, 0.2 + size * 1.5, 0.9, activity)


def two(
    left: float, right: float, size_l: float = 0.10, size_r: float = 0.10
) -> tuple[rf.FaceBox, ...]:
    return (face(LEFT, left, size_l), face(RIGHT, right, size_r))


def run(
    pattern: list[tuple[float, float]],
    *,
    shots: list[Shot] | None = None,
    sizes: tuple[float, float] = (0.10, 0.10),
    speech: list[tuple[float, float]] | None = None,
    **kw: object,
) -> sp.SubjectPlan:
    samples = [rf.FaceSample(i * STEP, two(a, b, *sizes)) for i, (a, b) in enumerate(pattern)]
    duration = len(pattern) * STEP
    return sp.track_subject(
        samples,
        shots or split_shots([], duration),
        crop_frac=CROP_FRAC,
        params=sp.SpeakerParams(**kw),  # type: ignore[arg-type]
        speech=speech,
    )


def test_fr_rnd_02_first_subject_is_the_most_active_face_not_the_largest() -> None:
    plan = run([(6.0, 0.5)] * 30, sizes=(0.08, 0.14))  # right face is larger, left talks
    assert set(plan.centres) == {LEFT}


def test_fr_rnd_02_falls_back_to_the_largest_face_when_nobody_talks() -> None:
    plan = run([(0.0, 0.0)] * 30, sizes=(0.08, 0.14))
    assert set(plan.centres) == {RIGHT}


def test_fr_rnd_02_follow_off_keeps_the_largest_face_even_if_the_other_talks() -> None:
    plan = run([(8.0, 0.0)] * 30, sizes=(0.08, 0.14), follow_active_speaker=False)
    assert set(plan.centres) == {RIGHT} and plan.breaks == [] and plan.pans == []


def test_fr_rnd_02_switches_when_the_other_face_dominates_long_enough() -> None:
    pattern = [(8.0, 0.5)] * 18 + [(0.5, 8.0)] * 30
    plan = run(pattern)
    assert plan.centres[0] == LEFT and plan.centres[-1] == RIGHT
    assert len(plan.breaks) == 1 and plan.pans == []  # 0.4 apart is more than half a crop width
    onset = 18 * STEP
    assert onset - 0.1 <= plan.breaks[0] <= onset + 1.5  # backdated to when the talking began


def test_fr_rnd_02_close_faces_switch_with_a_fast_pan_not_a_jump() -> None:
    samples = [
        rf.FaceSample(
            i * STEP, (face(0.40, 8.0 if i < 18 else 0.3), face(0.52, 0.3 if i < 18 else 8.0))
        )
        for i in range(48)
    ]
    plan = sp.track_subject(
        samples, split_shots([], 8.0), crop_frac=CROP_FRAC, params=sp.SpeakerParams()
    )
    assert plan.breaks == [] and len(plan.pans) == 1


def test_fr_rnd_02_short_bursts_do_not_switch_the_subject() -> None:
    pattern = [(8.0, 0.5)] * 12 + [(0.5, 8.0)] * 3 + [(8.0, 0.5)] * 20  # a 0.5 s interjection
    plan = run(pattern)
    assert set(plan.centres) == {LEFT} and plan.breaks == [] and plan.pans == []


def test_fr_rnd_02_no_ping_pong_with_alternating_talk() -> None:
    pattern = []
    for k in range(10):  # each person talks 1.3 s in turn
        pattern += [(8.0, 0.4)] * 8 if k % 2 == 0 else [(0.4, 8.0)] * 8
    plan = run(pattern)
    switches = len(plan.breaks) + len(plan.pans)
    assert switches <= 6  # cooldown and dominance keep this well below one per turn change


def test_fr_rnd_02_weak_activity_below_the_floor_never_switches() -> None:
    plan = run([(4.0, 0.0)] * 12 + [(0.2, 0.9)] * 30)
    assert set(plan.centres) == {LEFT}


def test_fr_rnd_02_no_switch_while_nobody_speaks() -> None:
    pattern = [(8.0, 0.5)] * 12 + [(0.5, 8.0)] * 30  # the right face moves, but outside speech
    plan = run(pattern, speech=[(0.0, 2.0)])
    assert set(plan.centres) == {LEFT}


def test_fr_rnd_02_speech_intervals_merge_close_words() -> None:
    words = [(0.0, 0.4), (0.5, 0.9), (2.0, 2.4)]
    assert sp.speech_intervals(words) == [(0.0, 0.9), (2.0, 2.4)]


def test_fr_rnd_02_each_shot_picks_its_own_subject() -> None:
    # Wide shot with the left person talking, then a close-up (one face in the middle), then
    # the wide shot again: nothing from the first shot carries over the cut.
    shots = [Shot(0.0, 3.0), Shot(3.0, 5.0), Shot(5.0, 9.0)]
    samples: list[rf.FaceSample] = []
    for i in range(54):
        t = i * STEP
        if t < 3.0 or t >= 5.0:
            samples.append(rf.FaceSample(t, two(8.0, 0.5)))
        else:
            samples.append(rf.FaceSample(t, (face(0.5, 4.0),)))
    plan = sp.track_subject(samples, shots, crop_frac=CROP_FRAC, params=sp.SpeakerParams())
    by_shot = {
        0: {c for s, c in zip(samples, plan.centres, strict=True) if s.t < 3.0 and c is not None},
        1: {
            c
            for s, c in zip(samples, plan.centres, strict=True)
            if 3.0 <= s.t < 5.0 and c is not None
        },
        2: {c for s, c in zip(samples, plan.centres, strict=True) if s.t >= 5.0 and c is not None},
    }
    assert by_shot == {0: {LEFT}, 1: {0.5}, 2: {LEFT}}


def test_fr_rnd_02_a_sample_on_a_cut_is_dropped() -> None:
    shots = [Shot(0.0, 1.0), Shot(1.0, 2.0)]
    samples = [rf.FaceSample(0.9, (face(0.3),)), rf.FaceSample(1.0, (face(0.7),))]
    plan = sp.track_subject(samples, shots, crop_frac=CROP_FRAC, params=sp.SpeakerParams())
    assert plan.centres == [0.3, None]


def test_fr_rnd_02_lost_subject_is_replaced_by_the_best_visible_face() -> None:
    samples = [rf.FaceSample(i * STEP, (face(0.3, 6.0),)) for i in range(12)]
    samples += [rf.FaceSample((12 + i) * STEP, (face(0.8, 0.0),)) for i in range(18)]
    plan = sp.track_subject(
        samples, split_shots([], 5.0), crop_frac=CROP_FRAC, params=sp.SpeakerParams()
    )
    assert plan.centres[0] == 0.3 and plan.centres[-1] == 0.8
    assert len(plan.breaks) == 1


def test_fr_rnd_02_empty_samples_are_fine() -> None:
    plan = sp.track_subject(
        [], split_shots([], 5.0), crop_frac=CROP_FRAC, params=sp.SpeakerParams()
    )
    assert plan.centres == []
