"""Versioned prompt templates (FR-HLT-07). Templates are plain text files with `{{name}}`
placeholders (not str.format, because the prompts contain JSON braces)."""

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

PROMPTS_DIR = Path(__file__).parent / "highlights"
# v2 (2026-11-08): the title is the clip subject as an on-screen headline; never end mid-sentence.
PROMPT_VERSION = "highlights-v2"  # Gemma window prompt: highlights/v2.txt
BUNDLE_VERSION = "claude-bundle-v2"  # Ask Claude bundle: highlights/claude_bundle_v2.md
# v3 (2026-11-11): the same prompts plus the campaign rules block and the campaign's length limits
# (FR-CMP-08). Used only for videos in a campaign; other videos keep v2 and produce the same
# output as before.
PROMPT_VERSION_CAMPAIGN = "highlights-v3"  # highlights/v3.txt
BUNDLE_VERSION_CAMPAIGN = "claude-bundle-v3"  # highlights/claude_bundle_v3.md
SCHEMA_FILE = PROMPTS_DIR / "candidates.schema.json"
HOOKS_DIR = Path(__file__).parent / "hooks"
HOOKS_PROMPT_VERSION = "hooks-v2"  # hooks/v2.txt
HOOKS_SCHEMA_FILE = HOOKS_DIR / "hooks.schema.json"
CHECKLIST_DIR = Path(__file__).parent / "campaign_checklist"
CHECKLIST_PROMPT_VERSION = "campaign-checklist-v1"  # campaign_checklist/v1.txt
CHECKLIST_SCHEMA_FILE = CHECKLIST_DIR / "checklist.schema.json"
_PLACEHOLDER = re.compile(r"\{\{(\w+)\}\}")


@cache
def _read(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def render(template: str, values: dict[str, object]) -> str:
    """Replace every `{{name}}`; an unknown or missing name is a programming error."""
    names = set(_PLACEHOLDER.findall(template))
    missing = names - values.keys()
    if missing:
        raise KeyError(f"missing prompt values: {', '.join(sorted(missing))}")
    return _PLACEHOLDER.sub(lambda m: str(values[m.group(1)]), template)


def load_schema() -> dict[str, Any]:
    data = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)  # noqa: S101
    return data


def load_hooks_schema() -> dict[str, Any]:
    data = json.loads(HOOKS_SCHEMA_FILE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)  # noqa: S101
    return data


def load_checklist_schema() -> dict[str, Any]:
    data = json.loads(CHECKLIST_SCHEMA_FILE.read_text(encoding="utf-8"))
    assert isinstance(data, dict)  # noqa: S101
    return data


def render_checklist_prompt(*, rules: str) -> str:
    return render((CHECKLIST_DIR / "v1.txt").read_text(encoding="utf-8"), {"rules": rules})


def render_hooks_prompt(
    *, transcript: str, language: str, count: int, max_chars: int, current_hook: str | None
) -> str:
    note = f' (its current hook is: "{current_hook}")' if current_hook else ""
    return render(
        (HOOKS_DIR / "v2.txt").read_text(encoding="utf-8"),
        {
            "transcript": transcript,
            "language": language,
            "count": count,
            "max_chars": max_chars,
            "current_hook_note": note,
        },
    )


def schema_text() -> str:
    return json.dumps(load_schema(), indent=2)


def aim_range(min_s: float, max_s: float) -> tuple[str, str]:
    """The length to aim for inside [min_s, max_s]: from 40% to 75% of the way up."""
    span = max_s - min_s
    return f"{round(min_s + span * 0.4):g}", f"{round(min_s + span * 0.75):g}"


def ending_rule(max_s: float, overrun_s: float) -> str:
    if overrun_s > 0:
        return (
            "Never end while the speaker is mid-sentence: if the last sentence runs a few "
            f"seconds past {max_s:g} seconds, end where that sentence ends."
        )
    return (
        f"The clip must never be longer than {max_s:g} seconds, so end on the last complete "
        "sentence that fits."
    )


def render_window_prompt(
    *,
    transcript: str,
    first_word: int,
    last_word: int,
    start_s: float,
    end_s: float,
    min_s: float,
    max_s: float,
    max_candidates: int,
    campaign_rules: str | None = None,
    overrun_s: float = 0.0,
) -> str:
    if campaign_rules is not None:
        aim_lo, aim_hi = aim_range(min_s, max_s)
        return render(
            _read("v3.txt"),
            {
                "transcript": transcript,
                "first_word": first_word,
                "last_word": last_word,
                "window_start": _mmss(start_s),
                "window_end": _mmss(end_s),
                "min_s": f"{min_s:g}",
                "max_s": f"{max_s:g}",
                "max_candidates": max_candidates,
                "campaign_rules": campaign_rules,
                "aim_lo": aim_lo,
                "aim_hi": aim_hi,
                "ending_rule": ending_rule(max_s, overrun_s),
            },
        )
    return render(
        _read("v2.txt"),
        {
            "transcript": transcript,
            "first_word": first_word,
            "last_word": last_word,
            "window_start": _mmss(start_s),
            "window_end": _mmss(end_s),
            "min_s": f"{min_s:g}",
            "max_s": f"{max_s:g}",
            "max_candidates": max_candidates,
        },
    )


def render_claude_bundle(
    *,
    title: str,
    duration: str,
    transcript: str,
    picks: str,
    min_s: float,
    max_s: float,
    top_n: int,
    first_word: int,
    last_word: int,
    campaign_rules: str | None = None,
    overrun_s: float = 0.0,
) -> str:
    if campaign_rules is not None:
        aim_lo, aim_hi = aim_range(min_s, max_s)
        return render(
            _read("claude_bundle_v3.md"),
            {
                "version": BUNDLE_VERSION_CAMPAIGN,
                "title": title,
                "duration": duration,
                "transcript": transcript,
                "picks": picks,
                "schema": schema_text(),
                "min_s": f"{min_s:g}",
                "max_s": f"{max_s:g}",
                "top_n": top_n,
                "first_word": first_word,
                "last_word": last_word,
                "campaign_rules": campaign_rules,
                "aim_lo": aim_lo,
                "aim_hi": aim_hi,
                "ending_rule": ending_rule(max_s, overrun_s),
            },
        )
    return render(
        _read("claude_bundle_v2.md"),
        {
            "version": BUNDLE_VERSION,
            "title": title,
            "duration": duration,
            "transcript": transcript,
            "picks": picks,
            "schema": schema_text(),
            "min_s": f"{min_s:g}",
            "max_s": f"{max_s:g}",
            "top_n": top_n,
            "first_word": first_word,
            "last_word": last_word,
        },
    )


def _mmss(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"
