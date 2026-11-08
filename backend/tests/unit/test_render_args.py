"""ffmpeg commands and filter graphs for rendering (FR-RND-01/03/07/08/10, NFR-S4).

Nothing here runs ffmpeg: it checks that argument lists are lists of plain strings, that the
cut is a re-encode with an input-side seek, and that paths are escaped inside filter graphs."""

from pathlib import Path
from typing import Any

import pytest

from app.adapters.video import render as vr
from app.config import Settings
from app.core import captions as cap
from app.core import reframe as rf
from app.core.render_plan import Layout
from app.pipeline import render_clip as rc

FONTS = "/app/app/assets/fonts"
ENC = vr.EncodeSettings("veryfast", 21, "160k", 0)


def render_args(**kw: Any) -> list[str]:
    graph = vr.build_filter_complex(vr.fit_blur_graph(30), FONTS)
    base: dict[str, Any] = {
        "start_s": 295.8,
        "duration_s": 28.88,
        "filter_complex": graph,
        "audio_filter": vr.loudnorm_filter(-14, -1.5, None),
        "encode": ENC,
    }
    base.update(kw)
    return vr.build_render_args("/m/original.mp4", "/m/v1.mp4.part", **base)


def test_fr_rnd_01_cut_is_an_input_seek_with_reencode_not_stream_copy() -> None:
    args = render_args()
    assert args[0] == "ffmpeg"
    assert args.index("-ss") < args.index(
        "-i"
    )  # seek before the input: fast and, re-encoding, exact
    assert args[args.index("-ss") + 1] == "295.800"
    assert args[args.index("-t") + 1] == "28.880"
    assert "copy" not in args  # never stream copy
    assert args[args.index("-c:v") + 1] == "libx264"


def test_nfr_s4_every_argument_is_a_plain_string() -> None:
    for args in (
        render_args(),
        vr.build_thumbnail_args("/m/v1.mp4", "/m/v1.jpg.part", time_s=1.0),
        vr.build_face_frames_args("/m/o.mp4", start_s=1, duration_s=2, sample_fps=3),
        vr.build_loudnorm_measure_args(
            "/m/o.mp4", start_s=1, duration_s=2, target_lufs=-14, true_peak_db=-1.5
        ),
    ):
        assert isinstance(args, list)
        assert all(isinstance(a, str) for a in args)


def test_fr_rnd_08_export_settings() -> None:
    args = render_args()
    assert args[args.index("-pix_fmt") + 1] == "yuv420p"
    assert args[args.index("-c:a") + 1] == "aac"
    assert args[args.index("-movflags") + 1] == "+faststart"
    assert args[args.index("-preset") + 1] == "veryfast"
    assert args[args.index("-crf") + 1] == "21"
    assert args[args.index("-f") + 1] == "mp4"  # lets the destination carry a .part name
    assert args[-1] == "/m/v1.mp4.part"
    assert args[args.index("-progress") + 1] == "pipe:1"


def test_fr_rnd_08_source_without_audio_has_no_audio_stream() -> None:
    args = render_args(audio_filter=None)
    assert "-an" in args and "-c:a" not in args and "0:a:0" not in args


def test_fr_rnd_08_thread_count_only_when_set() -> None:
    assert "-threads" not in render_args()
    assert "-threads" in render_args(encode=vr.EncodeSettings(threads=4))


def test_fr_rnd_07_loudnorm_targets_minus_14_lufs() -> None:
    single = vr.loudnorm_filter(-14.0, -1.5, None)
    assert single.startswith("loudnorm=I=-14:TP=-1.5:LRA=11")
    assert "linear=true" not in single and single.endswith("aresample=48000")
    measured = {
        "input_i": -23.41,
        "input_tp": -6.6,
        "input_lra": 5.5,
        "input_thresh": -33.8,
        "target_offset": 0.88,
    }
    second = vr.loudnorm_filter(-14.0, -1.5, measured)
    assert "measured_I=-23.41" in second and "measured_thresh=-33.80" in second
    assert "offset=0.88" in second and "linear=true" in second


def test_fr_rnd_07_measure_pass_reads_the_clip_range_without_video() -> None:
    args = vr.build_loudnorm_measure_args(
        "/m/o.mp4", start_s=10, duration_s=30, target_lufs=-14, true_peak_db=-1.5
    )
    assert "-vn" in args and "print_format=json" in args[args.index("-af") + 1]
    assert args.index("-ss") < args.index("-i")
    assert args[-3:] == ["-f", "null", "-"]


def test_fr_rnd_03_fit_blur_graph() -> None:
    graph = vr.fit_blur_graph(30)
    assert "boxblur" in graph and "overlay=(W-w)/2:(H-h)/2" in graph
    assert "scale=1080:1920:force_original_aspect_ratio=decrease" in graph
    assert graph.endswith("[comp]") and "sendcmd" not in graph


def test_fr_rnd_03_auto_crop_graph_static_and_moving() -> None:
    still = vr.auto_crop_graph(30, 608, 1080, 656, moving=False)
    assert "crop@c=w=608:h=1080:x=656:y=0" in still and "sendcmd" not in still
    assert "scale=1080:1920" in still
    moving = vr.auto_crop_graph(30, 608, 1080, 656, moving=True)
    assert moving.index("sendcmd=f=crop.cmd") < moving.index("crop@c")


def test_fr_rnd_03_split_graph_stacks_two_panels() -> None:
    graph = vr.split_graph(30, 1214, 1080, 100, 600, moving=True)
    assert "crop@a=w=1214:h=1080:x=100" in graph and "crop@b=w=1214:h=1080:x=600" in graph
    assert "scale=1080:960" in graph and "vstack=inputs=2[comp]" in graph
    assert graph.index("sendcmd") < graph.index("split=2")


def test_fr_rnd_03_sendcmd_only_lists_pixel_changes() -> None:
    xs = [100.0, 100.2, 100.4, 101.0, 101.0, 105.0]
    text = vr.format_sendcmd("crop@c", xs, 30)
    assert text.splitlines() == [
        "0.0000 crop@c x 100;",
        "0.1000 crop@c x 101;",
        "0.1667 crop@c x 105;",
    ]


def test_fr_rnd_04_captions_filter_uses_bare_file_name_and_bundled_fonts() -> None:
    graph = vr.build_filter_complex("[0:v]null[comp]", FONTS)
    assert graph == f"[0:v]null[comp];[comp]ass=filename=captions.ass:fontsdir={FONTS}[v]"
    assert vr.build_filter_complex("[0:v]null[comp]", FONTS, captions=False).endswith(
        "[comp]null[v]"
    )


def test_nfr_s4_filter_values_are_escaped_for_both_parsing_levels() -> None:
    esc = vr.escape_filter_value
    assert esc("/a/b") == "/a/b"
    assert esc("/a:b") == "/a\\\\:b"  # option separator needs two backslashes in a graph
    assert esc("/a,b;c[d]") == r"/a\,b\;c\[d\]"
    assert esc("it's") == "it\\\\\\'s"
    assert esc("a\\b") == "a\\\\\\\\b"
    graph = vr.build_filter_complex("[0:v]null[comp]", "/data/my fonts:x,y")
    assert "fontsdir=/data/my fonts\\\\:x\\,y[v]" in graph


def test_fr_rnd_10_thumbnail_is_one_jpeg_frame_of_the_clip() -> None:
    args = vr.build_thumbnail_args("/m/v1.mp4", "/m/v1.jpg.part", time_s=1.5)
    assert args.index("-ss") < args.index("-i")
    assert args[args.index("-frames:v") + 1] == "1"
    assert args[args.index("-f") + 1] == "image2" and args[-1] == "/m/v1.jpg.part"


def test_fr_rnd_02_face_frames_are_sampled_raw_rgb_320x240() -> None:
    args = vr.build_face_frames_args("/m/o.mp4", start_s=5, duration_s=10, sample_fps=3)
    assert "fps=3,scale=320:240" in args
    assert args[args.index("-pix_fmt") + 1] == "rgb24"
    assert args[args.index("-f") + 1] == "rawvideo" and args[-1] == "-"


# --- layout planning with a fake detector (no media, no onnxruntime) ---


class FakeDetector:
    def __init__(self, per_frame: list[list[rf.FaceBox]]) -> None:
        self.per_frame = per_frame
        self.calls = 0

    def detect(self, frame_rgb: bytes, width: int, height: int) -> list[rf.FaceBox]:
        faces = self.per_frame[min(self.calls, len(self.per_frame) - 1)]
        self.calls += 1
        return faces


def job(tmp_path: Path, layout: str, src_w: int = 1920, src_h: int = 1080) -> rc.RenderJob:
    return rc.RenderJob(
        source_path=tmp_path / "o.mp4",
        src_w=src_w,
        src_h=src_h,
        src_fps=30.0,
        has_audio=True,
        start_s=10.0,
        end_s=20.0,
        layout=layout,
        caption_style="bold_yellow",
        hook_text="hi",
        caption_overrides=None,
        thumbnail_time_s=None,
        words=[cap.CaptionWord(0, 11, 12, "hello")],
        workdir=tmp_path / "w",
        out_video=tmp_path / "v.part",
        out_thumbnail=tmp_path / "t.part",
    )


@pytest.fixture
def frames(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        vr, "iter_face_frames", lambda *a, **k: iter([b"\0" * 10 for _ in range(30)])
    )


def plan(tmp_path: Path, layout: str, detector: FakeDetector | None, **kw: Any) -> rc._Plan:
    def factory(_conf: float, _iou: float) -> Any:
        if detector is None:
            from app.adapters.face import FaceDetectorUnavailable

            raise FaceDetectorUnavailable("no onnxruntime")
        return detector

    return rc.plan_layout(job(tmp_path, layout, **kw), Settings(), 30, factory, lambda f: None)


def face(cx: float) -> rf.FaceBox:
    return rf.FaceBox(cx - 0.05, 0.2, cx + 0.05, 0.4, 0.9)


@pytest.mark.usefixtures("frames")
def test_fr_rnd_02_auto_crop_follows_a_moving_face(tmp_path: Path) -> None:
    det = FakeDetector([[face(0.3)]] * 10 + [[face(0.7)]] * 20)
    p = plan(tmp_path, Layout.AUTO_CROP, det)
    assert p.layout == Layout.AUTO_CROP and p.notes == []
    assert p.commands is not None and "crop@c x" in p.commands
    assert "sendcmd=f=crop.cmd" in p.graph


@pytest.mark.usefixtures("frames")
def test_fr_rnd_02_no_face_means_a_static_centre_crop_with_a_note(tmp_path: Path) -> None:
    p = plan(tmp_path, Layout.AUTO_CROP, FakeDetector([[]]))
    assert p.commands is None and "sendcmd" not in p.graph
    assert "x=656:" in p.graph  # (1920 - 608) / 2
    assert [n["kind"] for n in p.notes] == ["reframe"]


@pytest.mark.usefixtures("frames")
def test_fr_rnd_02_missing_detector_falls_back_to_centre(tmp_path: Path) -> None:
    p = plan(tmp_path, Layout.AUTO_CROP, None)
    assert p.layout == Layout.AUTO_CROP and "x=656:" in p.graph
    assert "unavailable" in p.notes[0]["message"]


def test_fr_rnd_03_fit_blur_never_loads_the_detector(tmp_path: Path) -> None:
    p = plan(tmp_path, Layout.FIT_BLUR, None)
    assert p.layout == Layout.FIT_BLUR and p.notes == []


def test_fr_rnd_03_vertical_source_uses_fit_blur(tmp_path: Path) -> None:
    p = plan(tmp_path, Layout.AUTO_CROP, None, src_w=1080, src_h=1920)
    assert p.layout == Layout.FIT_BLUR and p.notes[0]["kind"] == "layout"


@pytest.mark.usefixtures("frames")
def test_fr_rnd_03_split_with_two_people(tmp_path: Path) -> None:
    det = FakeDetector([[face(0.25), face(0.75)]])
    p = plan(tmp_path, Layout.SPLIT, det)
    assert p.layout == Layout.SPLIT and "vstack" in p.graph and p.notes == []


@pytest.mark.usefixtures("frames")
def test_fr_rnd_03_split_with_one_person_falls_back_to_auto_crop(tmp_path: Path) -> None:
    p = plan(tmp_path, Layout.SPLIT, FakeDetector([[face(0.4)]]))
    assert p.layout == Layout.AUTO_CROP
    assert any("two people" in n["message"] for n in p.notes)


@pytest.mark.usefixtures("frames")
def test_fr_rnd_03_split_on_a_near_square_source_falls_back(tmp_path: Path) -> None:
    p = plan(tmp_path, Layout.SPLIT, FakeDetector([[face(0.4)]]), src_w=1080, src_h=1000)
    assert p.layout == Layout.AUTO_CROP and p.notes[0]["kind"] == "layout"
