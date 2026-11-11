"""Mouth-activity measure on synthetic frames (FR-RND-02)."""

import random

from app.core import mouth

W, H = 160, 120
BOX = (0.3, 0.2, 0.7, 0.8)  # x1, y1, x2, y2 normalised


def frame(mouth_level: int = 100, upper_level: int = 100, shift: int = 0, seed: int = 1) -> bytes:
    """Grey frame with a textured face: upper half and lower (mouth) region have own levels."""
    rng = random.Random(seed)  # noqa: S311
    texture = [rng.randint(-30, 30) for _ in range(W * H)]
    out = bytearray()
    for y in range(H):
        for x in range(W):
            xs = x - shift
            tex = texture[y * W + max(0, min(W - 1, xs))]
            base = mouth_level if y > H * 0.2 + 0.6 * H * 0.6 else upper_level
            v = max(0, min(255, base + tex))
            out += bytes((v, v, v))
    return bytes(out)


def test_fr_rnd_02_identical_frames_have_no_activity() -> None:
    f = frame()
    assert mouth.mouth_activity(f, f, W, H, BOX) == 0.0


def test_fr_rnd_02_a_changing_mouth_region_is_activity() -> None:
    a = mouth.mouth_activity(frame(mouth_level=60), frame(mouth_level=140), W, H, BOX)
    assert a > 20


def test_fr_rnd_02_a_whole_face_change_scores_below_a_mouth_only_change() -> None:
    mouth_only = mouth.mouth_activity(frame(mouth_level=60), frame(mouth_level=140), W, H, BOX)
    whole = mouth.mouth_activity(
        frame(mouth_level=60, upper_level=60), frame(mouth_level=140, upper_level=140), W, H, BOX
    )
    assert whole < mouth_only


def test_fr_rnd_02_wrong_sized_frames_or_boxes_give_zero() -> None:
    assert mouth.mouth_activity(b"\0" * 10, b"\0" * 10, W, H, BOX) == 0.0
    f = frame()
    assert mouth.mouth_activity(f, f, W, H, (0.5, 0.5, 0.501, 0.501)) == 0.0


def test_fr_rnd_02_activity_is_never_negative() -> None:
    a = mouth.mouth_activity(frame(upper_level=60), frame(upper_level=200), W, H, BOX)
    assert a >= 0.0
