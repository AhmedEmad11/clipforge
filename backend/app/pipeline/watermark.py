"""Which watermark a source's clips get (FR-CMP-05..07): the campaign's, the video's own, or
none. Resolved when a render starts, so a re-cut always uses the current one."""

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend
from app.adapters.video.ffmpeg import MediaToolError
from app.adapters.video.render import read_image_alpha
from app.core.campaigns import WatermarkMode
from app.core.watermark import WatermarkOverlay, alpha_bbox, snapshot, trim_box
from app.models.campaign import Campaign
from app.models.source import Source
from app.pipeline.errors import StageError


@dataclass(frozen=True)
class ResolvedWatermark:
    path: Path
    overlay: WatermarkOverlay
    snapshot: dict[str, Any]


def _overlay(data: dict[str, Any] | None) -> WatermarkOverlay:
    base = WatermarkOverlay()
    d = data or {}
    return WatermarkOverlay(
        position=str(d.get("position", base.position)),
        width_pct=float(d.get("width_pct", base.width_pct)),
        opacity=float(d.get("opacity", base.opacity)),
        margin_px=int(d.get("margin_px", base.margin_px)),
    )


EMPTY_NOTE = {
    "kind": "watermark",
    "message": "The watermark image is fully transparent, so the clip has no watermark. "
    "Upload a watermark with a visible logo and re-cut the clip.",
}


def resolve_watermark(
    session: Session, storage: StorageBackend, source: Source
) -> tuple[ResolvedWatermark | None, list[dict[str, Any]]]:
    """(watermark or None, notes for the version's warnings). Transparent padding around the
    logo is trimmed (FR-CMP-05); an image with nothing visible is skipped with a note."""
    found, notes = _resolve(session, storage, source)
    if found is None:
        return None, notes
    try:
        alpha, w, h = read_image_alpha(found.path)
    except MediaToolError:
        return found, notes  # cannot measure it: use the whole image
    box = alpha_bbox(alpha, w, h)
    if box is None:
        return None, [*notes, EMPTY_NOTE]
    trim = trim_box(box, w, h)
    if trim is None:
        return found, notes
    overlay = replace(found.overlay, trim=trim)
    snap = {**found.snapshot, "trim": list(trim)}
    return ResolvedWatermark(found.path, overlay, snap), notes


def _resolve(
    session: Session, storage: StorageBackend, source: Source
) -> tuple[ResolvedWatermark | None, list[dict[str, Any]]]:
    mode = source.watermark_mode
    if mode == WatermarkMode.NONE:
        return None, []
    if mode == WatermarkMode.CUSTOM:
        if not source.custom_watermark_path:
            return None, [
                {
                    "kind": "watermark",
                    "message": "This video is set to use its own watermark, but none is "
                    "uploaded, so the clip has no watermark. Upload one and re-cut the clip.",
                }
            ]
        return (
            _load(
                storage,
                source.custom_watermark_path,
                source.custom_watermark_filename,
                "source",
                _overlay(source.custom_watermark_settings),
            ),
            [],
        )
    campaign = session.get(Campaign, source.campaign_id) if source.campaign_id else None
    if campaign is None or not campaign.watermark_path:
        return None, []
    overlay = WatermarkOverlay(
        position=campaign.watermark_position,
        width_pct=campaign.watermark_width_pct,
        opacity=campaign.watermark_opacity,
        margin_px=campaign.watermark_margin_px,
    )
    return _load(
        storage, campaign.watermark_path, campaign.watermark_filename, "campaign", overlay
    ), []


def _load(
    storage: StorageBackend,
    relative: str,
    filename: str | None,
    origin: str,
    overlay: WatermarkOverlay,
) -> ResolvedWatermark:
    try:
        path = storage.resolve(relative)
    except ValueError:
        path = Path(relative)
    if not path.is_file():
        raise StageError(
            "the watermark image is missing on disk",
            "Upload the watermark again (campaign page or the video page), then re-cut the clip.",
            retryable=False,
        )
    return ResolvedWatermark(path, overlay, snapshot(relative, filename, origin, overlay))
