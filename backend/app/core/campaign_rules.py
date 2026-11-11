"""Campaign rules checklist and its evaluation (FR-CMP-03, FR-CMP-08, FR-CMP-09). Pure: no I/O.

The checklist is a plain dict in the database (`campaigns.checklist`):
  {"min_s": float|None, "max_s": float|None, "watermark_required": bool,
   "captions_required": bool, "banned_phrases": [str], "manual_checks": [{"id", "label"}]}
Every field may be missing or empty: campaign rules have no fixed format.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

LENGTH_TOLERANCE_S = 0.15  # encoder rounding: a 60.0 s limit accepts 60.1 s


@dataclass(frozen=True)
class ManualCheck:
    id: str
    label: str


@dataclass(frozen=True)
class Checklist:
    min_s: float | None = None
    max_s: float | None = None
    watermark_required: bool = False
    captions_required: bool = False
    banned_phrases: tuple[str, ...] = ()
    manual_checks: tuple[ManualCheck, ...] = ()

    @property
    def is_empty(self) -> bool:
        return not (
            self.min_s is not None
            or self.max_s is not None
            or self.watermark_required
            or self.captions_required
            or self.banned_phrases
            or self.manual_checks
        )


def _number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if value > 0 else None


def parse_checklist(data: Mapping[str, Any] | None) -> Checklist:
    """Tolerant reader for stored data: unknown or malformed fields are ignored."""
    data = data or {}
    phrases = [str(p).strip() for p in data.get("banned_phrases") or [] if str(p).strip()]
    checks: list[ManualCheck] = []
    for item in data.get("manual_checks") or []:
        if isinstance(item, Mapping) and str(item.get("id", "")).strip():
            label = str(item.get("label") or item["id"]).strip()
            checks.append(ManualCheck(str(item["id"]).strip(), label))
    return Checklist(
        min_s=_number(data.get("min_s")),
        max_s=_number(data.get("max_s")),
        watermark_required=bool(data.get("watermark_required")),
        captions_required=bool(data.get("captions_required")),
        banned_phrases=tuple(dict.fromkeys(phrases)),
        manual_checks=tuple(checks),
    )


@dataclass(frozen=True)
class RuleResult:
    rule: str  # "length" | "watermark" | "captions" | "banned_phrases" | "manual:<id>"
    label: str
    ok: bool
    reason: str

    def to_json(self) -> dict[str, Any]:
        return {"rule": self.rule, "label": self.label, "ok": self.ok, "reason": self.reason}


@dataclass(frozen=True)
class CheckInput:
    duration_s: float
    watermark_applied: bool
    captions_present: bool
    spoken_text: str
    caption_text: str
    headline: str | None
    manual_checks: Mapping[str, bool] = field(default_factory=dict)


def phrase_pattern(phrase: str) -> re.Pattern[str]:
    """Whole word or phrase, case-insensitive; inner spaces match any whitespace."""
    words = [re.escape(w) for w in phrase.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", re.IGNORECASE)


def find_banned(phrases: Sequence[str], texts: Mapping[str, str]) -> list[tuple[str, str]]:
    """(phrase, where) for each banned phrase found in a named text, in phrase order."""
    hits: list[tuple[str, str]] = []
    for phrase in phrases:
        if not phrase.split():
            continue
        pattern = phrase_pattern(phrase)
        for where, text in texts.items():
            if text and pattern.search(text):
                hits.append((phrase, where))
    return hits


def evaluate(checklist: Checklist, inp: CheckInput) -> list[RuleResult]:
    """One result per configured rule, in a stable order. An empty checklist gives []."""
    results: list[RuleResult] = []
    if checklist.min_s is not None or checklist.max_s is not None:
        lo, hi, d = checklist.min_s, checklist.max_s, inp.duration_s
        if lo is not None and d < lo - LENGTH_TOLERANCE_S:
            reason = f"{d:.1f}s is shorter than the minimum of {lo:g}s."
            ok = False
        elif hi is not None and d > hi + LENGTH_TOLERANCE_S:
            reason = f"{d:.1f}s is longer than the maximum of {hi:g}s."
            ok = False
        else:
            reason = f"{d:.1f}s is within the allowed length."
            ok = True
        results.append(RuleResult("length", "Clip length", ok, reason))
    if checklist.watermark_required:
        results.append(
            RuleResult(
                "watermark",
                "Watermark",
                inp.watermark_applied,
                "The watermark is on every frame."
                if inp.watermark_applied
                else "The clip has no watermark. Upload one to the campaign (or the video) "
                "and re-cut the clip.",
            )
        )
    if checklist.captions_required:
        results.append(
            RuleResult(
                "captions",
                "Captions",
                inp.captions_present,
                "Captions are burned in."
                if inp.captions_present
                else "The clip has no caption text. Check the transcript, then re-cut the clip.",
            )
        )
    if checklist.banned_phrases:
        hits = find_banned(
            checklist.banned_phrases,
            {
                "spoken words": inp.spoken_text,
                "captions": inp.caption_text,
                "headline": inp.headline or "",
            },
        )
        if hits:
            found = "; ".join(f'"{p}" in the {w}' for p, w in hits[:6])
            more = f" (and {len(hits) - 6} more)" if len(hits) > 6 else ""
            reason = f"Banned: {found}{more}. Trim the clip or edit the caption text and re-cut."
        else:
            reason = "No banned word or phrase was found."
        results.append(RuleResult("banned_phrases", "Banned words", not hits, reason))
    for check in checklist.manual_checks:
        ticked = bool(inp.manual_checks.get(check.id))
        results.append(
            RuleResult(
                f"manual:{check.id}",
                check.label,
                ticked,
                "Ticked by you." if ticked else "Not ticked yet. Tick it once you have checked.",
            )
        )
    return results


def failures(results: Sequence[RuleResult]) -> list[RuleResult]:
    return [r for r in results if not r.ok]


@dataclass(frozen=True)
class DetectionLimits:
    min_s: float
    max_s: float
    overrun_s: float


def detection_limits(
    checklist: Checklist | None, *, min_s: float, max_s: float, overrun_s: float
) -> DetectionLimits:
    """Clip length limits for highlight detection (FR-CMP-08). The checklist replaces the
    defaults it sets. When the campaign has a maximum the sentence overrun is dropped, so a clip
    can never run past it."""
    if checklist is None:
        return DetectionLimits(min_s, max_s, overrun_s)
    lo = checklist.min_s if checklist.min_s is not None else min_s
    hi = checklist.max_s if checklist.max_s is not None else max_s
    overrun = 0.0 if checklist.max_s is not None else overrun_s
    if lo > hi:
        if checklist.max_s is not None:
            lo = hi
        else:
            hi = lo
    return DetectionLimits(lo, hi, overrun)
