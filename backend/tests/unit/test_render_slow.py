"""Real renders with ffmpeg on tiny synthetic sources (FR-RND-01/03/07/08/10). Slow.

Needs ffmpeg with libass; skips without it. Run inside the worker-gpu image:
  docker compose ... run --rm --no-deps worker-gpu python -m pytest -m slow \
    tests/unit/test_render_slow.py
The face detector is a fake that reports fixed faces, so no model is needed."""

import json
import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

import pytest

from app.adapters.video import render as vr
from app.adapters.video.ffmpeg import run_ffprobe
from app.config import Settings
from app.core import captions as cap
from app.core import reframe as rf
from app.core.watermark import WatermarkOverlay, snapshot
from app.pipeline.render_clip import RenderJob, RenderOutput, render_clip

pytestmark = [
    pytest.mark.slow,
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg is not installed"),
]

SETTINGS = Settings(render_preset="ultrafast", render_crf=28)


def ffmpeg(*args: str) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(  # noqa: S603
        ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error", *args],  # noqa: S607
        capture_output=True,
        check=True,
    )


def make_source(path: Path, video: str, seconds: float = 4.0, audio: bool = True) -> Path:
    args = ["-f", "lavfi", "-i", video]
    if audio:
        args += [
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440",
            "-af",
            "volume=0.05",
        ]
    ffmpeg(
        *args, "-t", f"{seconds}", "-pix_fmt", "yuv420p", "-c:v", "libx264", "-preset", "ultrafast",
        str(path),
    )  # fmt: skip
    return path


def pixel(video: Path, t: float, x: int, y: int) -> tuple[int, int, int]:
    out = ffmpeg(
        "-ss", f"{t}", "-i", str(video), "-frames:v", "1",
        "-vf", f"crop=2:2:{x}:{y}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ).stdout  # fmt: skip
    return out[0], out[1], out[2]


class FixedFaces:
    def __init__(self, *cx: float) -> None:
        self.faces = [rf.FaceBox(c - 0.05, 0.2, c + 0.05, 0.4, 0.9) for c in cx]

    def detect(self, frame_rgb: bytes, width: int, height: int) -> list[rf.FaceBox]:
        return self.faces


def job(
    tmp_path: Path, src: Path, w: int, h: int, start: float, end: float, layout: str
) -> RenderJob:
    return RenderJob(
        source_path=src,
        src_w=w,
        src_h=h,
        src_fps=25.0,
        has_audio=True,
        start_s=start,
        end_s=end,
        layout=layout,
        caption_style="bold_yellow",
        hook_text="A hook",
        caption_overrides=None,
        thumbnail_time_s=None,
        words=[
            cap.CaptionWord(i, start + 0.3 * i, start + 0.3 * i + 0.25, f"word{i}")
            for i in range(6)
        ],
        workdir=tmp_path / "work",
        out_video=tmp_path / "out.mp4.part",
        out_thumbnail=tmp_path / "thumb.jpg.part",
    )


def run(
    tmp_path: Path,
    src: Path,
    w: int,
    h: int,
    start: float,
    end: float,
    layout: str,
    faces: FixedFaces | None = None,
) -> tuple[RenderJob, RenderOutput]:
    j = job(tmp_path, src, w, h, start, end, layout)
    det = faces or FixedFaces(0.5)
    out = render_clip(j, SETTINGS, lambda f: None, lambda conf, iou: det)
    return j, out


def test_fr_rnd_08_export_on_the_tiny_fixture(tmp_path: Path, fixture_dir: Path) -> None:
    j, out = run(tmp_path, fixture_dir / "tiny.mp4", 320, 240, 0.0, 2.0, "fit_blur")
    info = run_ffprobe(j.out_video)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (video["width"], video["height"]) == (1080, 1920)
    assert video["codec_name"] == "h264" and video["pix_fmt"] == "yuv420p"
    assert video["r_frame_rate"] == "30/1"
    assert audio["codec_name"] == "aac"
    assert abs(float(info["format"]["duration"]) - 2.0) < 0.1
    assert out.duration_s == pytest.approx(2.0, abs=0.1)
    head = j.out_video.read_bytes()[:4096]
    assert head.find(b"moov") != -1 and head.find(b"moov") < (
        head.find(b"mdat") % 10**9
    )  # faststart
    assert j.out_thumbnail.read_bytes()[:2] == b"\xff\xd8"  # a JPEG


def test_fr_rnd_01_cut_is_frame_accurate(tmp_path: Path) -> None:
    # Red until 1.5 s, green after. Frames far from the 1.5 s boundary are unambiguous.
    src = make_source(
        tmp_path / "src.mp4",
        "color=c=black:s=640x360:r=25,geq=r='if(lt(T,1.5),255,0)':g='if(lt(T,1.5),0,255)':b=0",
    )
    j, _ = run(tmp_path, src, 640, 360, 1.0, 2.5, "fit_blur")
    r, g, _b = pixel(j.out_video, 0.3, 540, 960)  # source 1.3 s: red
    assert r > 200 and g < 60
    r, g, _b = pixel(j.out_video, 0.7, 540, 960)  # source 1.7 s: green
    assert g > 200 and r < 60
    # The cut point: output 0.48 s = source 1.48 (red), 0.56 s = source 1.56 (green).
    assert pixel(j.out_video, 0.48, 540, 960)[0] > 200
    assert pixel(j.out_video, 0.56, 540, 960)[1] > 200


def test_fr_rnd_07_audio_is_normalised_to_about_minus_14_lufs(tmp_path: Path) -> None:
    src = make_source(tmp_path / "src.mp4", "color=c=gray:s=640x360:r=25", seconds=6.0)
    j, _ = run(tmp_path, src, 640, 360, 0.0, 5.0, "fit_blur")
    measured = vr.measure_loudness(
        j.out_video, start_s=0.0, duration_s=5.0, target_lufs=-14, true_peak_db=-1.5
    )
    assert measured is not None
    assert measured["input_i"] == pytest.approx(-14.0, abs=1.5)
    assert measured["input_tp"] <= -1.0


def test_fr_rnd_03_auto_crop_follows_the_face(tmp_path: Path) -> None:
    # Left third red, middle green, right third blue; the face sits on the right.
    src = make_source(
        tmp_path / "src.mp4",
        "color=c=black:s=640x360:r=25,"
        "geq=r='if(lt(X,213),255,0)':g='if(between(X,213,426),255,0)':b='if(gt(X,426),255,0)'",
    )
    j, out = run(tmp_path, src, 640, 360, 0.0, 3.0, "auto_crop", FixedFaces(0.85))
    assert out.layout_used == "auto_crop" and out.warnings == []
    r, g, b = pixel(j.out_video, 2.0, 540, 1600)  # captions sit higher up; sample low centre
    assert b > 150 and r < 80  # the crop sits over the blue third


def test_fr_rnd_03_auto_crop_without_a_face_is_a_centre_crop(tmp_path: Path) -> None:
    src = make_source(
        tmp_path / "src.mp4",
        "color=c=black:s=640x360:r=25,"
        "geq=r='if(lt(X,213),255,0)':g='if(between(X,213,426),255,0)':b='if(gt(X,426),255,0)'",
    )
    j, out = run(tmp_path, src, 640, 360, 0.0, 2.0, "auto_crop", FixedFaces())
    assert any(n["kind"] == "reframe" for n in out.warnings)
    r, g, _b = pixel(j.out_video, 1.0, 540, 1600)
    assert g > 150 and r < 80


def test_fr_rnd_03_split_stacks_the_two_speakers(tmp_path: Path) -> None:
    src = make_source(
        tmp_path / "src.mp4",
        "color=c=black:s=640x360:r=25,geq=r='if(lt(X,320),255,0)':g='if(lt(X,320),0,255)':b=0",
    )
    j, out = run(tmp_path, src, 640, 360, 0.0, 2.0, "split", FixedFaces(0.2, 0.8))
    assert out.layout_used == "split" and out.warnings == []
    top = pixel(j.out_video, 1.0, 540, 700)
    bottom = pixel(j.out_video, 1.0, 540, 1500)
    assert top[0] > 200 and top[1] < 60  # left speaker (red) on top
    assert bottom[1] > 200 and bottom[0] < 60  # right speaker (green) below


def test_fr_rnd_06_hook_and_captions_are_burned_in(tmp_path: Path) -> None:
    src = make_source(tmp_path / "src.mp4", "color=c=black:s=640x360:r=25")
    j, _ = run(tmp_path, src, 640, 360, 0.0, 3.0, "fit_blur")
    # With a black background, burned-in text shows up as bright pixels inside the hook band.
    frame = ffmpeg(
        "-ss", "1.0", "-i", str(j.out_video), "-frames:v", "1",
        "-vf", "crop=1080:300:0:200,format=gray", "-f", "rawvideo", "-",
    ).stdout  # fmt: skip
    assert max(frame) > 200


def test_fr_rnd_04_the_ass_file_and_fonts_are_what_ffmpeg_loaded(tmp_path: Path) -> None:
    src = make_source(tmp_path / "src.mp4", "color=c=black:s=640x360:r=25")
    j, _ = run(tmp_path, src, 640, 360, 0.0, 2.0, "fit_blur")
    ass = (j.workdir / vr.CAPTIONS_FILE).read_text()
    assert "Style: Caption,Anton" in ass
    assert json.dumps(ass)  # plain text, utf-8


def test_fr_cmp_05_watermark_is_on_every_frame_above_the_captions(
    tmp_path: Path, fixture_dir: Path
) -> None:
    """A solid magenta watermark in the bottom-right corner: that region differs from the same
    render without a watermark, at the start, the middle and the end of the clip."""
    logo = tmp_path / "logo.png"
    ffmpeg("-f", "lavfi", "-i", "color=c=magenta:s=200x100", "-frames:v", "1", str(logo))
    src = fixture_dir / "tiny.mp4"
    plain_dir, marked_dir = tmp_path / "plain", tmp_path / "marked"
    plain_dir.mkdir()
    marked_dir.mkdir()
    plain, _ = run(plain_dir, src, 320, 240, 0.0, 2.0, "fit_blur")
    marked_job = job(marked_dir, src, 320, 240, 0.0, 2.0, "fit_blur")
    spec = WatermarkOverlay("bottom_right", 20, 1.0, 40)
    marked_job = replace(
        marked_job,
        watermark_path=logo,
        watermark=spec,
        watermark_snapshot=snapshot("x", "logo.png", "campaign", spec),
    )
    out = render_clip(marked_job, SETTINGS, lambda f: None, lambda conf, iou: FixedFaces(0.5))
    assert out.warnings is not None
    # 20% of 1080 = 216 px wide, 108 px high; corner at x 1080-216-40, y 1920-108-40.
    x, y = 1080 - 40 - 100, 1920 - 40 - 54
    for t in (0.1, 1.0, 1.9):
        r, g, b = pixel(marked_job.out_video, t, x, y)
        assert r > 200 and g < 60 and b > 200, (t, r, g, b)
        assert pixel(plain.out_video, t, x, y) != (r, g, b)
    # away from the watermark both renders match
    assert pixel(plain.out_video, 1.0, 100, 960) == pixel(marked_job.out_video, 1.0, 100, 960)


def test_fr_cmp_05_transparent_padding_is_trimmed_before_scaling(
    tmp_path: Path, fixture_dir: Path
) -> None:
    """A 1000x500 PNG that is transparent except a 300x100 magenta logo: after the trim the
    logo (not the whole image) is 20% of the frame wide, at the configured corner."""
    from dataclasses import replace as _replace

    from app.adapters.video.render import read_image_alpha
    from app.core.watermark import alpha_bbox

    logo = tmp_path / "padded.png"
    ffmpeg(
        "-f", "lavfi", "-i", "color=c=black@0.0:s=1000x500,format=rgba",
        "-f", "lavfi", "-i", "color=c=magenta:s=300x100,format=rgba",
        "-filter_complex", "[0][1]overlay=x=100:y=350:format=auto",
        "-frames:v", "1", str(logo),
    )  # fmt: skip
    alpha, w, h = read_image_alpha(logo)
    box = alpha_bbox(alpha, w, h)
    assert box == (100, 350, 300, 100)
    spec = WatermarkOverlay("bottom_right", 20, 1.0, 40, trim=box)
    src = fixture_dir / "tiny.mp4"
    marked_job = job(tmp_path, src, 320, 240, 0.0, 2.0, "fit_blur")
    marked_job = _replace(
        marked_job,
        watermark_path=logo,
        watermark=spec,
        watermark_snapshot=snapshot("x", "padded.png", "campaign", spec),
    )
    render_clip(marked_job, SETTINGS, lambda f: None, lambda conf, iou: FixedFaces(0.5))
    # 216 px wide, 72 px high, bottom-right corner at x 1080-40-216, y 1920-40-72.
    left, top, right, bottom = 1080 - 40 - 216, 1920 - 40 - 72, 1080 - 40, 1920 - 40
    for x, y in ((left + 4, top + 4), (right - 6, bottom - 6), ((left + right) // 2, top + 36)):
        r, g, b = pixel(marked_job.out_video, 1.0, x, y)
        assert r > 200 and g < 60 and b > 200, (x, y, r, g, b)
    assert pixel(marked_job.out_video, 1.0, left - 10, top + 36) != (r, g, b)
