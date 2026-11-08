"""Pure render planning (FR-RND-03/05/08/09/10): layouts, style rotation, warnings, versions."""

import json
import zlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from app.core.captions import PRESET_ORDER

OUTPUT_WIDTH = 1080
OUTPUT_HEIGHT = 1920


class Layout(StrEnum):
    AUTO_CROP = "auto_crop"
    FIT_BLUR = "fit_blur"
    SPLIT = "split"


class RenderStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class ClipStatus(StrEnum):
    """Review state (FR-LOG-02). Phase 5 drives the transitions."""

    TO_REVIEW = "to_review"
    KEPT = "kept"
    REJECTED = "rejected"
    POSTED = "posted"


LAYOUT_INFO: dict[str, tuple[str, str]] = {
    Layout.AUTO_CROP: ("Auto crop", "9:16 crop that follows the speaker's face."),
    Layout.FIT_BLUR: ("Fit with blur", "The whole frame over a blurred copy of itself."),
    Layout.SPLIT: ("Split", "Two speakers stacked, each followed by their own crop."),
}

PLATFORM_LABELS = {
    "tiktok": "TikTok",
    "youtube_shorts": "YouTube Shorts",
    "instagram_reels": "Instagram Reels",
}


def rotate_style(source_key: str, position: int, enabled: Sequence[str] | None = None) -> str:
    """Caption preset for the clip at `position` (rank order) of a batch (FR-RND-05, NFR-C4).

    Neighbouring clips always differ; the starting preset depends on the source, so two sources
    do not both begin with the same look. Deterministic: re-running gives the same answer.
    `enabled` limits the rotation to the presets the owner turned on (FR-SET-01)."""
    order = [p for p in PRESET_ORDER if enabled is None or p in enabled] or list(PRESET_ORDER)
    offset = zlib.crc32(source_key.encode()) % len(order)
    return order[(offset + position) % len(order)]


def platform_warnings(duration_s: float, limits: Mapping[str, float]) -> list[dict[str, Any]]:
    """One warning for every platform whose max duration the clip exceeds (FR-RND-08)."""
    out: list[dict[str, Any]] = []
    for platform, limit in limits.items():
        if duration_s > limit + 1e-6:
            label = PLATFORM_LABELS.get(platform, platform)
            out.append(
                {
                    "kind": "platform",
                    "platform": platform,
                    "limit_s": limit,
                    "message": f"{duration_s:.0f}s is longer than the {label} limit of "
                    f"{limit:.0f}s.",
                }
            )
    return out


def length_warning(duration_s: float, min_s: float, max_s: float) -> dict[str, Any] | None:
    """A clip outside the target range is allowed (the owner decides) but flagged."""
    if duration_s < min_s - 1e-6:
        return {
            "kind": "length",
            "message": f"{duration_s:.0f}s is shorter than the usual minimum of {min_s:.0f}s.",
        }
    if duration_s > max_s + 1e-6:
        return {
            "kind": "length",
            "message": f"{duration_s:.0f}s is longer than the usual maximum of {max_s:.0f}s.",
        }
    return None


def output_fps(source_fps: float | None) -> int:
    """30 fps, or 60 when the source is 50 fps or more (FR-RND-08)."""
    return 60 if source_fps is not None and source_fps >= 50 else 30


def default_thumbnail_time(duration_s: float, preferred_s: float) -> float:
    """Clip-relative time of the cover frame: `preferred_s`, kept inside the clip."""
    return round(min(max(0.0, preferred_s), max(0.0, duration_s - 0.2)), 3)


def next_version_number(existing: Sequence[int]) -> int:
    return max(existing, default=0) + 1


@dataclass(frozen=True)
class VersionView:
    version: int
    render_status: str


def pick_current(versions: Sequence[VersionView]) -> VersionView | None:
    """The version shown for a clip: the latest finished one, else the latest version."""
    if not versions:
        return None
    done = [v for v in versions if v.render_status == RenderStatus.DONE]
    return max(done or versions, key=lambda v: v.version)


def parse_loudnorm_json(stderr: str) -> dict[str, float] | None:
    """The measurement block that `loudnorm=print_format=json` prints on stderr (FR-RND-07)."""
    end = stderr.rfind("}")
    start = stderr.rfind("{", 0, end + 1)
    if start < 0 or end < 0:
        return None
    try:
        data = json.loads(stderr[start : end + 1])
        keys = ("input_i", "input_tp", "input_lra", "input_thresh", "target_offset")
        values = {k: float(data[k]) for k in keys}
    except (ValueError, KeyError, TypeError):
        return None
    if any(v != v or abs(v) == float("inf") for v in values.values()):  # NaN or infinite
        return None
    return values
