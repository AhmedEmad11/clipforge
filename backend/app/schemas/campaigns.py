"""API shapes for campaigns, their files, checklist and watermark (FR-CMP-01..05)."""

import json
import re
from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    field_validator,
    model_validator,
)

from app.core.campaigns import (
    CAMPAIGN_NAME_MAX_LENGTH,
    DEFAULT_WATERMARK_MARGIN_PX,
    DEFAULT_WATERMARK_OPACITY,
    DEFAULT_WATERMARK_POSITION,
    DEFAULT_WATERMARK_WIDTH_PCT,
)

CampaignStatusT = Literal["active", "ended"]
WatermarkPositionT = Literal[
    "top_left", "top_center", "top_right", "bottom_left", "bottom_center", "bottom_right"
]
WatermarkModeT = Literal["campaign", "custom", "none"]
WatermarkOriginT = Literal["campaign", "source"]

MAX_PHRASES = 200
MAX_MANUAL_CHECKS = 50
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]*$")

Phrase = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class ManualCheckItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, StringConstraints(min_length=1, max_length=40)] = Field(
        description="Stable key (lower-case letters, digits, - and _)."
    )
    label: Label

    @field_validator("id")
    @classmethod
    def _slug(cls, value: str) -> str:
        if not _ID_RE.match(value):
            raise ValueError("use lower-case letters, digits, - and _ only")
        return value


class Checklist(BaseModel):
    """What a clip of the campaign is checked against (FR-CMP-03). Every field is optional."""

    model_config = ConfigDict(extra="forbid", title="CampaignChecklist")

    min_s: float | None = Field(default=None, gt=0, le=3600, description="Shortest clip, seconds.")
    max_s: float | None = Field(default=None, gt=0, le=3600, description="Longest clip, seconds.")
    watermark_required: bool = False
    captions_required: bool = False
    banned_phrases: list[Phrase] = Field(default_factory=list, max_length=MAX_PHRASES)
    manual_checks: list[ManualCheckItem] = Field(default_factory=list, max_length=MAX_MANUAL_CHECKS)

    @model_validator(mode="after")
    def _consistent(self) -> "Checklist":
        if self.min_s is not None and self.max_s is not None and self.min_s > self.max_s:
            raise ValueError("min_s must not be larger than max_s")
        ids = [c.id for c in self.manual_checks]
        if len(set(ids)) != len(ids):
            raise ValueError("manual check ids must be different")
        return self


def checklist_json_schema() -> dict[str, Any]:
    """The schema Gemma's draft is constrained to: every key must be present."""
    schema = Checklist.model_json_schema()
    schema["required"] = list(schema["properties"])
    return schema


class ChecklistOutputError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:40]


def parse_checklist_draft(text: str) -> Checklist:
    """Validate a model reply. Cosmetic problems (zero limits, ids that are not slugs, repeated
    phrases) are repaired first; anything else is reported for a retry."""
    body = text.strip()
    if not body:
        raise ChecklistOutputError(["The reply is empty."])
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise ChecklistOutputError([f"Not valid JSON: {exc.msg}."]) from exc
    if not isinstance(data, dict):
        raise ChecklistOutputError(["The reply must be a JSON object."])
    for key in ("min_s", "max_s"):
        value = data.get(key)
        if isinstance(value, int | float) and not isinstance(value, bool) and value <= 0:
            data[key] = None
    phrases = data.get("banned_phrases")
    if isinstance(phrases, list):
        seen: dict[str, str] = {}
        for p in phrases:
            if isinstance(p, str) and p.strip():
                seen.setdefault(p.strip().casefold(), p.strip())
        data["banned_phrases"] = list(seen.values())
    checks = data.get("manual_checks")
    if isinstance(checks, list):
        used: set[str] = set()
        fixed: list[Any] = []
        for item in checks:
            if not isinstance(item, dict):
                fixed.append(item)
                continue
            label = str(item.get("label") or item.get("id") or "").strip()
            base = _slug(str(item.get("id") or label)) or "check"
            ident, n = base, 2
            while ident in used:
                ident, n = f"{base[:36]}-{n}", n + 1
            used.add(ident)
            fixed.append({"id": ident, "label": label})
        data["manual_checks"] = fixed
    try:
        return Checklist.model_validate(data)
    except ValidationError as exc:
        raise ChecklistOutputError(
            [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
        ) from exc


class WatermarkSettingsIn(BaseModel):
    """Position and look of the watermark (FR-CMP-05). Fields left out keep their value."""

    model_config = ConfigDict(extra="forbid")

    position: WatermarkPositionT | None = None
    width_pct: float | None = Field(default=None, ge=1, le=100)
    opacity: float | None = Field(default=None, ge=0.05, le=1)
    margin_px: int | None = Field(default=None, ge=0, le=500)


class WatermarkSettingsOut(BaseModel):
    position: WatermarkPositionT = DEFAULT_WATERMARK_POSITION  # type: ignore[assignment]
    width_pct: float = DEFAULT_WATERMARK_WIDTH_PCT
    opacity: float = DEFAULT_WATERMARK_OPACITY
    margin_px: int = DEFAULT_WATERMARK_MARGIN_PX


class WatermarkOut(BaseModel):
    present: bool
    filename: str | None
    url: str | None = Field(description="Image download, set when a watermark is uploaded.")
    settings: WatermarkSettingsOut


class WatermarkSnapshot(BaseModel):
    """The watermark a clip version was rendered with (FR-CMP-07)."""

    path: str
    filename: str | None = None
    origin: WatermarkOriginT
    position: WatermarkPositionT
    width_pct: float
    opacity: float
    margin_px: int
    trim: list[int] | None = Field(
        default=None,
        description="[x, y, w, h] of the visible logo in the image when transparent padding "
        "was trimmed (FR-CMP-05); null when the whole image was used.",
    )


class RuleResultOut(BaseModel):
    rule: str = Field(
        description='"length", "watermark", "captions", "banned_phrases" or "manual:<id>".'
    )
    label: str
    ok: bool
    reason: str


class RuleChecksOut(BaseModel):
    """The checks of one clip version (FR-CMP-09). `passed` is true when no rule fails."""

    passed: bool
    evaluated_at: datetime
    results: list[RuleResultOut]


class ManualChecksIn(BaseModel):
    """Tick (true) or untick (false) manual checks of one clip version, by check id."""

    model_config = ConfigDict(extra="forbid")

    checks: dict[str, bool] = Field(min_length=1, max_length=MAX_MANUAL_CHECKS)


class KeepBlocked(BaseModel):
    """409 body when Keep is refused because campaign checks fail (FR-CMP-10)."""

    detail: str
    code: Literal["campaign_rules_failed"]
    failed_rules: list[RuleResultOut]
    can_override: bool = Field(description="Send override_reason with status=kept to keep anyway.")


class CampaignFileOut(BaseModel):
    id: UUID
    campaign_id: UUID
    filename: str
    content_type: str
    size_bytes: int
    has_text: bool = Field(description="Text was read from the file (TXT and MD only).")
    text_chars: int
    download_url: str
    created_at: datetime


_Name = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=CAMPAIGN_NAME_MAX_LENGTH)
]


class CampaignCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: _Name
    link: str | None = Field(default=None, max_length=2000)
    deadline: date | None = None
    status: CampaignStatusT = "active"
    notes: str | None = Field(default=None, max_length=20000)
    rules_text: str | None = Field(default=None, max_length=100000)
    checklist: Checklist | None = None


class CampaignPatch(BaseModel):
    """Fields left out are unchanged; `link`, `deadline`, `notes` and `rules_text` of null clear
    them. The checklist is replaced as a whole."""

    model_config = ConfigDict(extra="forbid")

    name: _Name | None = None
    link: str | None = Field(default=None, max_length=2000)
    deadline: date | None = None
    status: CampaignStatusT | None = None
    notes: str | None = Field(default=None, max_length=20000)
    rules_text: str | None = Field(default=None, max_length=100000)
    checklist: Checklist | None = None


class CampaignSummary(BaseModel):
    id: UUID
    name: str
    link: str | None
    deadline: date | None
    status: CampaignStatusT
    source_count: int
    file_count: int
    has_watermark: bool
    created_at: datetime


class CampaignOut(CampaignSummary):
    notes: str | None
    rules_text: str | None
    checklist: Checklist
    watermark: WatermarkOut
    files: list[CampaignFileOut]
    updated_at: datetime


class CampaignList(BaseModel):
    items: list[CampaignSummary]


class ChecklistDraftStart(BaseModel):
    job_id: str
    status: Literal["queued"] = "queued"


class ChecklistDraftOut(BaseModel):
    """Progress of a Gemma draft. The draft is never saved: send it back with a campaign PATCH
    once the owner confirms it (FR-CMP-03)."""

    job_id: str
    status: Literal["queued", "running", "done", "failed"]
    draft: Checklist | None = None
    model: str | None = None
    error: str | None = None


class CampaignRef(BaseModel):
    id: UUID
    name: str
