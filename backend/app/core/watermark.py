"""Watermark overlay for the render filter graph (FR-CMP-05). Pure: strings in, strings out.

The watermark image is the second ffmpeg input (`[1:v]`). It is scaled to a share of the frame
width, given an opacity, and overlaid on the captioned video `[cap]`, so it sits above the
captions and the headline. A single-frame image input is repeated by `overlay` for the whole
clip, so it is on every frame."""

from dataclasses import dataclass
from typing import Any

from app.core.campaigns import (
    DEFAULT_WATERMARK_MARGIN_PX,
    DEFAULT_WATERMARK_OPACITY,
    DEFAULT_WATERMARK_POSITION,
    DEFAULT_WATERMARK_WIDTH_PCT,
    WatermarkPosition,
)
from app.core.render_plan import OUTPUT_WIDTH


@dataclass(frozen=True)
class WatermarkOverlay:
    position: str = DEFAULT_WATERMARK_POSITION
    width_pct: float = DEFAULT_WATERMARK_WIDTH_PCT
    opacity: float = DEFAULT_WATERMARK_OPACITY
    margin_px: int = DEFAULT_WATERMARK_MARGIN_PX


def watermark_width_px(width_pct: float) -> int:
    """Even pixel width: yuv420p needs even sizes."""
    return max(2, round(OUTPUT_WIDTH * width_pct / 100 / 2) * 2)


def overlay_position(position: str, margin_px: int) -> tuple[str, str]:
    """ffmpeg overlay expressions (x, y). W/H are the frame, w/h the watermark."""
    pos = WatermarkPosition(position)
    if pos.value.endswith("left"):
        x = f"{margin_px}"
    elif pos.value.endswith("right"):
        x = f"W-w-{margin_px}"
    else:
        x = "(W-w)/2"
    y = f"{margin_px}" if pos.value.startswith("top") else f"H-h-{margin_px}"
    return x, y


def overlay_graph(spec: WatermarkOverlay, *, source: str = "cap", target: str = "v") -> str:
    """`[1:v]...[wm];[cap][wm]overlay=...[v]`: scale, opacity, then place."""
    steps = ["format=rgba", f"scale={watermark_width_px(spec.width_pct)}:-2"]
    if spec.opacity < 0.999:
        steps.append(f"colorchannelmixer=aa={spec.opacity:.3f}")
    x, y = overlay_position(spec.position, spec.margin_px)
    return (
        f"[1:v]{','.join(steps)}[wm];"
        f"[{source}][wm]overlay=x={x}:y={y}:format=auto:eof_action=repeat[{target}]"
    )


def snapshot(
    relative_path: str, filename: str | None, origin: str, spec: WatermarkOverlay
) -> dict[str, Any]:
    """What a version records about its watermark (FR-CMP-07)."""
    return {
        "path": relative_path,
        "filename": filename,
        "origin": origin,  # "campaign" | "source"
        "position": spec.position,
        "width_pct": spec.width_pct,
        "opacity": spec.opacity,
        "margin_px": spec.margin_px,
    }
