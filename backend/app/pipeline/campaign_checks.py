"""Campaign rule checks for a rendered clip version (FR-CMP-09, FR-CMP-10).

DB access around the pure rules in app.core.campaign_rules. The result is stored on the version
(`rule_results`); the review service reads it, and refreshes it when the owner keeps the clip.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.core import captions as cap
from app.core.campaign_rules import (
    CheckInput,
    DetectionLimits,
    detection_limits,
    evaluate,
    failures,
    parse_checklist,
)
from app.core.campaigns import rules_block
from app.models.base import utcnow
from app.models.campaign import Campaign
from app.models.clip import ClipVersion
from app.models.source import Source
from app.models.transcript import TranscriptWord


def version_text(session: Session, source_id: Any, version: ClipVersion) -> tuple[str, str, bool]:
    """(spoken text, caption text, captions present) of a version, edits included."""
    rows = session.scalars(
        select(TranscriptWord)
        .where(
            TranscriptWord.source_id == source_id,
            TranscriptWord.end_s >= version.start_s,
            TranscriptWord.start_s <= version.end_s,
        )
        .order_by(TranscriptWord.idx)
    )
    words = [cap.CaptionWord(w.idx, w.start_s, w.end_s, w.text) for w in rows]
    clip_words = cap.words_for_clip(words, version.start_s, version.end_s)
    shown = cap.apply_overrides(
        clip_words, cap.CaptionOverrides.from_json(version.caption_overrides)
    )
    return (
        " ".join(w.text for w in clip_words),
        " ".join(w.text for w in shown),
        bool(shown),
    )


def evaluate_version(
    session: Session, version: ClipVersion, source: Source, campaign: Campaign | None = None
) -> dict[str, Any] | None:
    """Check a version against its campaign's checklist and store the result on it (the caller
    commits). None, and nothing stored, for a video without a campaign."""
    if campaign is None and source.campaign_id is not None:
        campaign = session.get(Campaign, source.campaign_id)
    if campaign is None:
        version.rule_results = None
        return None
    checklist = parse_checklist(campaign.checklist)
    spoken, captions, present = version_text(session, source.id, version)
    results = evaluate(
        checklist,
        CheckInput(
            duration_s=version.duration_s or (version.end_s - version.start_s),
            watermark_applied=version.watermark is not None,
            captions_present=present,
            spoken_text=spoken,
            caption_text=captions,
            headline=version.hook_text,
            manual_checks={k: bool(v) for k, v in (version.manual_checks or {}).items()},
        ),
    )
    payload: dict[str, Any] = {
        "passed": not failures(results),
        "evaluated_at": _iso(utcnow()),
        "results": [r.to_json() for r in results],
    }
    version.rule_results = payload
    return payload


def _iso(value: datetime) -> str:
    return value.isoformat()


@dataclass(frozen=True)
class CampaignContext:
    """What detection needs to know about a source's campaign (FR-CMP-08)."""

    name: str
    rules: str  # rules block for the prompt, already trimmed to the budget
    limits: DetectionLimits


def default_limits(settings: Settings) -> DetectionLimits:
    return DetectionLimits(settings.clip_min_s, settings.clip_max_s, settings.clip_overrun_s)


def campaign_context(
    session: Session, source_id: UUID, settings: Settings
) -> CampaignContext | None:
    """The campaign rules and length limits for a source, or None when it has no campaign."""
    source = session.get(Source, source_id)
    campaign = session.get(Campaign, source.campaign_id) if source and source.campaign_id else None
    if campaign is None:
        return None
    return CampaignContext(
        name=campaign.name,
        rules=rules_block(
            campaign.name,
            campaign.rules_text,
            [(f.filename, f.extracted_text or "") for f in campaign.files],
            settings.campaign_rules_max_chars,
        ),
        limits=detection_limits(
            parse_checklist(campaign.checklist),
            min_s=settings.clip_min_s,
            max_s=settings.clip_max_s,
            overrun_s=settings.clip_overrun_s,
        ),
    )
