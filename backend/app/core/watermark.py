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
    # (x, y, w, h) of the visible logo inside the image; None: use the whole image.
    trim: tuple[int, int, int, int] | None = None


ALPHA_THRESHOLD = 8
_MASKS: dict[int, bytes] = {}


def alpha_bbox(
    alpha: bytes, width: int, height: int, threshold: int = ALPHA_THRESHOLD
) -> tuple[int, int, int, int] | None:
    """Bounding box (x, y, w, h) of the pixels whose alpha is above `threshold`, or None when
    there are none (a fully transparent image). `alpha` is width*height gray bytes, row-major.
    Rows and columns are tested with bytes slices, not a per-pixel Python loop."""
    if width <= 0 or height <= 0 or len(alpha) != width * height:
        raise ValueError("alpha buffer does not match the image size")
    table = _MASKS.get(threshold)
    if table is None:
        table = bytes(1 if v > threshold else 0 for v in range(256))
        _MASKS[threshold] = table
    mask = alpha.translate(table)
    rows = [y for y in range(height) if 1 in mask[y * width : (y + 1) * width]]
    if not rows:
        return None
    cols = [x for x in range(width) if 1 in mask[x::width]]
    x0, x1, y0, y1 = cols[0], cols[-1], rows[0], rows[-1]
    return x0, y0, x1 - x0 + 1, y1 - y0 + 1


def trim_box(
    box: tuple[int, int, int, int] | None, width: int, height: int
) -> tuple[int, int, int, int] | None:
    """The box to crop to, or None when there is nothing to trim (no transparent padding)."""
    if box is None or box == (0, 0, width, height):
        return None
    return box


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
    steps = ["format=rgba"]
    if spec.trim is not None:
        tx, ty, tw, th = spec.trim
        steps.append(f"crop={tw}:{th}:{tx}:{ty}")
    steps += [f"scale={watermark_width_px(spec.width_pct)}:-2"]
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
    data: dict[str, Any] = {
        "path": relative_path,
        "filename": filename,
        "origin": origin,  # "campaign" | "source"
        "position": spec.position,
        "width_pct": spec.width_pct,
        "opacity": spec.opacity,
        "margin_px": spec.margin_px,
    }
    if spec.trim is not None:
        data["trim"] = list(spec.trim)  # visible region of the image, x y w h
    return data
