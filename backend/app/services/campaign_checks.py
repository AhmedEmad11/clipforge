"""Campaign rule checks in Review: manual ticks, re-checking and the Keep guard
(FR-CMP-09, FR-CMP-10). Keep is only ever decided here, for the button, the shortcut and the API."""

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.core.campaign_rules import parse_checklist
from app.core.render_plan import RenderStatus
from app.models.campaign import Campaign
from app.models.clip import Clip, ClipVersion
from app.models.source import Source
from app.pipeline.campaign_checks import evaluate_version
from app.schemas.campaigns import ManualChecksIn
from app.schemas.clips import ClipVersionOut
from app.services.clips import current_version, version_out
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError

OVERRIDE_MAX_LENGTH = 500


class RulesBlockedError(ConflictError):
    """Keep refused because campaign checks fail (409). The body lists the failed rules."""

    def __init__(self, detail: str, failed: list[dict[str, Any]]) -> None:
        super().__init__(
            detail, {"code": "campaign_rules_failed", "failed_rules": failed, "can_override": True}
        )


def _list_rules(failed: list[dict[str, Any]]) -> str:
    return "; ".join(f"{r['label']}: {r['reason']}" for r in failed[:4]) + (
        f" (and {len(failed) - 4} more)" if len(failed) > 4 else ""
    )


@dataclass
class CampaignCheckService:
    session: Session

    def _campaign_of(self, clip: Clip) -> Campaign | None:
        source = self.session.get(Source, clip.source_id)
        return (
            self.session.get(Campaign, source.campaign_id)
            if source and source.campaign_id
            else None
        )

    def guard_keep(self, clip: Clip, override_reason: str | None) -> None:
        """Raise RulesBlockedError when the clip's current version fails a check of its campaign
        and no override reason is given. With a reason the override is stored on the version."""
        campaign = self._campaign_of(clip)
        if campaign is None or parse_checklist(campaign.checklist).is_empty:
            return
        source = self.session.get(Source, clip.source_id)
        version = current_version(clip)
        reason = (override_reason or "").strip()
        failed: list[dict[str, Any]]
        if version is None or version.render_status != RenderStatus.DONE or source is None:
            failed = [
                {
                    "rule": "render",
                    "label": "Rendered clip",
                    "ok": False,
                    "reason": "The clip has not finished rendering, so it has not been checked.",
                }
            ]
        else:
            results = evaluate_version(self.session, version, source, campaign)
            failed = [r for r in (results or {}).get("results", []) if not r["ok"]]
        if not failed:
            return
        if not reason:
            count = len(failed)
            raise RulesBlockedError(
                f"Keep is blocked: {count} campaign rule{'s' if count != 1 else ''} fail "
                f"({_list_rules(failed)}). Fix them (re-cut the clip or tick the manual "
                "checks), or keep it anyway with a reason.",
                failed,
            )
        if version is not None:
            version.rules_override_reason = reason[:OVERRIDE_MAX_LENGTH]

    # ---- per version ---------------------------------------------------------------------

    def _version(self, version_id: UUID) -> tuple[ClipVersion, Clip, Source]:
        version = self.session.get(ClipVersion, version_id)
        if version is None:
            raise NotFoundError(
                "Clip version not found. It may have been deleted; reload the clip."
            )
        clip = self.session.get(Clip, version.clip_id)
        source = self.session.get(Source, clip.source_id) if clip else None
        if clip is None or source is None:
            raise NotFoundError("Clip not found. It may have been deleted; reload the page.")
        return version, clip, source

    def _recheck(self, version: ClipVersion, source: Source) -> None:
        if version.render_status == RenderStatus.DONE:
            evaluate_version(self.session, version, source)

    def set_manual_checks(self, version_id: UUID, body: ManualChecksIn) -> ClipVersionOut:
        """Tick or untick manual checks of one version, then check it again."""
        version, clip, source = self._version(version_id)
        campaign = self._campaign_of(clip)
        if campaign is None:
            raise InvalidRequestError(
                "This clip's video has no campaign, so there are no manual checks. "
                "Link the video to a campaign first."
            )
        valid = {c.id for c in parse_checklist(campaign.checklist).manual_checks}
        unknown = sorted(set(body.checks) - valid)
        if unknown:
            raise InvalidRequestError(
                f"Unknown manual check '{unknown[0]}'. Reload the clip and pick a listed check."
            )
        merged = {k: bool(v) for k, v in (version.manual_checks or {}).items()}
        merged.update(body.checks)
        version.manual_checks = merged
        self._recheck(version, source)
        self.session.commit()
        return version_out(version)

    def recheck(self, version_id: UUID) -> ClipVersionOut:
        """Run the checks again against the campaign's current checklist."""
        version, _clip, source = self._version(version_id)
        if source.campaign_id is None:
            raise InvalidRequestError(
                "This clip's video has no campaign, so there is nothing to check. "
                "Link the video to a campaign first."
            )
        if version.render_status != RenderStatus.DONE:
            raise ConflictError(
                "This version has not finished rendering, so it cannot be checked yet. "
                "Wait for the render."
            )
        self._recheck(version, source)
        self.session.commit()
        return version_out(version)
