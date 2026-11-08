"""Versioned prompt templates (FR-HLT-07). Templates are plain text files with `{{name}}`
placeholders (not str.format, because the prompts contain JSON braces)."""

import json
import re
from functools import cache
from pathlib import Path
from typing import Any

PROMPTS_DIR = Path(__file__).parent / "highlights"
PROMPT_VERSION = "highlights-v1"  # Gemma window prompt: highlights/v1.txt
BUNDLE_VERSION = "claude-bundle-v1"  # Ask Claude bundle: highlights/claude_bundle_v1.md
SCHEMA_FILE = PROMPTS_DIR / "candidates.schema.json"
HOOKS_DIR = Path(__file__).parent / "hooks"
HOOKS_PROMPT_VERSION = "hooks-v1"  # hooks/v1.txt
HOOKS_SCHEMA_FILE = HOOKS_DIR / "hooks.schema.json"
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


def render_hooks_prompt(
    *, transcript: str, language: str, count: int, max_chars: int, current_hook: str | None
) -> str:
    note = f' (its current hook is: "{current_hook}")' if current_hook else ""
    return render(
        (HOOKS_DIR / "v1.txt").read_text(encoding="utf-8"),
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
) -> str:
    return render(
        _read("v1.txt"),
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
) -> str:
    return render(
        _read("claude_bundle_v1.md"),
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
