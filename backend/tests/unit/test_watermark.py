"""Watermark overlay in the render filter graph (FR-CMP-05, FR-CMP-07). Pure: no ffmpeg."""

from pathlib import Path

import pytest

from app.adapters.video import render as vr
from app.core.campaigns import WatermarkPosition
from app.core.watermark import (
    WatermarkOverlay,
    alpha_bbox,
    overlay_graph,
    overlay_position,
    snapshot,
    trim_box,
    watermark_width_px,
)

FONTS = "/app/app/assets/fonts"


def test_fr_cmp_05_width_is_a_share_of_the_1080_frame_and_even() -> None:
    assert watermark_width_px(20) == 216
    assert watermark_width_px(100) == 1080
    assert watermark_width_px(33.3) % 2 == 0
    assert watermark_width_px(0.1) == 2


@pytest.mark.parametrize(
    ("position", "x", "y"),
    [
        ("top_left", "40", "40"),
        ("top_center", "(W-w)/2", "40"),
        ("top_right", "W-w-40", "40"),
        ("bottom_left", "40", "H-h-40"),
        ("bottom_center", "(W-w)/2", "H-h-40"),
        ("bottom_right", "W-w-40", "H-h-40"),
    ],
)
def test_fr_cmp_05_each_position_has_an_overlay_expression(position: str, x: str, y: str) -> None:
    assert overlay_position(position, 40) == (x, y)


def test_fr_cmp_05_every_position_is_covered() -> None:
    assert {p.value for p in WatermarkPosition} == {
        "top_left",
        "top_center",
        "top_right",
        "bottom_left",
        "bottom_center",
        "bottom_right",
    }


def test_fr_cmp_05_overlay_graph_scales_fades_and_places() -> None:
    g = overlay_graph(WatermarkOverlay("top_right", 25, 0.5, 30))
    assert g == (
        "[1:v]format=rgba,scale=270:-2,colorchannelmixer=aa=0.500[wm];"
        "[cap][wm]overlay=x=W-w-30:y=30:format=auto:eof_action=repeat[v]"
    )


def test_fr_cmp_05_full_opacity_skips_the_alpha_filter() -> None:
    assert "colorchannelmixer" not in overlay_graph(WatermarkOverlay(opacity=1.0))


def test_fr_cmp_05_watermark_goes_after_the_captions() -> None:
    graph = vr.build_filter_complex(vr.fit_blur_graph(30), FONTS, watermark=WatermarkOverlay())
    assert graph.index("ass=filename") < graph.index("[1:v]")  # above captions and headline
    assert "[comp]" in graph and graph.endswith("[v]")
    plain = vr.build_filter_complex(vr.fit_blur_graph(30), FONTS)
    assert "[1:v]" not in plain and plain.endswith(
        "[comp]ass=filename=captions.ass:fontsdir=" + FONTS + "[v]"
    )


def test_fr_cmp_05_watermark_is_the_second_input_and_args_stay_plain_strings() -> None:
    graph = vr.build_filter_complex(vr.fit_blur_graph(30), FONTS, watermark=WatermarkOverlay())
    args = vr.build_render_args(
        "/m/original.mp4",
        "/m/v1.mp4.part",
        start_s=1.0,
        duration_s=20.0,
        filter_complex=graph,
        audio_filter="anull",
        encode=vr.EncodeSettings(),
        watermark_path=Path("/m/campaigns/x/watermark.png"),
    )
    inputs = [args[i + 1] for i, a in enumerate(args) if a == "-i"]
    assert inputs == ["/m/original.mp4", "/m/campaigns/x/watermark.png"]
    assert args.index("-ss") < args.index("-i")  # the seek still belongs to the video input
    assert args[args.index("-map") + 1] == "[v]" and "0:a:0" in args
    assert all(isinstance(a, str) for a in args)
    no_wm = vr.build_render_args(
        "/m/o.mp4", "/m/v.part", start_s=0, duration_s=5, filter_complex="x", audio_filter=None,
        encode=vr.EncodeSettings(),
    )  # fmt: skip
    assert no_wm.count("-i") == 1


def test_fr_cmp_07_snapshot_records_image_and_settings() -> None:
    snap = snapshot("campaigns/c/watermark.png", "logo.png", "campaign", WatermarkOverlay())
    assert snap == {
        "path": "campaigns/c/watermark.png",
        "filename": "logo.png",
        "origin": "campaign",
        "position": "bottom_right",
        "width_pct": 20.0,
        "opacity": 0.85,
        "margin_px": 40,
    }


def _alpha(w: int, h: int, rect: tuple[int, int, int, int] | None, value: int = 255) -> bytes:
    rows = bytearray(w * h)
    if rect:
        x, y, rw, rh = rect
        for yy in range(y, y + rh):
            rows[yy * w + x : yy * w + x + rw] = bytes([value]) * rw
    return bytes(rows)


def test_fr_cmp_05_alpha_bbox_finds_the_visible_logo() -> None:
    assert alpha_bbox(_alpha(50, 30, (5, 20, 20, 7)), 50, 30) == (5, 20, 20, 7)
    assert alpha_bbox(_alpha(10, 10, (0, 0, 10, 10)), 10, 10) == (0, 0, 10, 10)
    assert alpha_bbox(_alpha(10, 10, (3, 4, 1, 1)), 10, 10) == (3, 4, 1, 1)


def test_fr_cmp_05_alpha_bbox_ignores_faint_noise_and_empty_images() -> None:
    assert alpha_bbox(_alpha(10, 10, None), 10, 10) is None
    assert alpha_bbox(_alpha(10, 10, (0, 0, 10, 10), value=8), 10, 10) is None  # <= threshold
    assert alpha_bbox(_alpha(10, 10, (2, 2, 3, 3), value=9), 10, 10) == (2, 2, 3, 3)
    with pytest.raises(ValueError):
        alpha_bbox(b"\x00" * 5, 10, 10)


def test_fr_cmp_05_trim_box_is_none_without_padding() -> None:
    assert trim_box((0, 0, 10, 10), 10, 10) is None
    assert trim_box(None, 10, 10) is None
    assert trim_box((1, 2, 3, 4), 10, 10) == (1, 2, 3, 4)


def test_fr_cmp_05_overlay_graph_crops_before_scaling() -> None:
    g = overlay_graph(WatermarkOverlay("bottom_center", 20, 1.0, 40, trim=(20, 1000, 650, 70)))
    assert g.startswith("[1:v]format=rgba,crop=650:70:20:1000,scale=216:-2[wm];")
    snap = snapshot("p", "f", "campaign", WatermarkOverlay(trim=(1, 2, 3, 4)))
    assert snap["trim"] == [1, 2, 3, 4]
    assert "trim" not in snapshot("p", "f", "campaign", WatermarkOverlay())
