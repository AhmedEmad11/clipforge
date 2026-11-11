"""Inbox classification and stability rules (FR-SRC-07, FR-SRC-08). Pure: no I/O."""

import posixpath
from dataclasses import dataclass
from enum import StrEnum

from app.core.campaigns import CAMPAIGN_NAME_MAX_LENGTH
from app.core.enums import PERMISSION_NOTE_MAX_LENGTH, PermissionType, SourceLanguage
from app.core.uploads import ALLOWED_EXTENSIONS

OWN_NOTE = "Own content (inbox/own)"
README_NAME = "README.txt"
IGNORED_SUFFIXES = (".part", ".crdownload", ".tmp", ".download", "zone.identifier")


class InboxKind(StrEnum):
    AUTO = "auto"
    NEEDS_PERMISSION = "needs_permission"
    UNSUPPORTED = "unsupported"
    IGNORED = "ignored"


@dataclass(frozen=True)
class InboxClassification:
    kind: InboxKind
    permission_type: PermissionType | None = None
    permission_note: str | None = None
    reason: str | None = None
    language: SourceLanguage | None = None  # None: the caller applies default_language
    # inbox/campaign/<name>/...: the campaign this video links to (FR-CMP-04), created if missing.
    campaign_name: str | None = None


def language_from_folder(name: str) -> SourceLanguage | None:
    """'ar' / 'en' (any case) name a language folder; anything else is not one."""
    try:
        return SourceLanguage(name.strip().lower())
    except ValueError:
        return None


def clean_note(note: str) -> str:
    """Strip and truncate a folder name so it satisfies the permission note rules."""
    return note.strip()[:PERMISSION_NOTE_MAX_LENGTH].strip()


def is_ignored_name(name: str) -> bool:
    lower = name.lower()
    return (
        name.startswith(".")
        or name.startswith("~$")
        or lower == README_NAME.lower()
        or lower.endswith(IGNORED_SUFFIXES)
    )


def classify(relative_path: str) -> InboxClassification:
    """Classify a '/'-separated path relative to the inbox root."""
    parts = [p for p in relative_path.replace("\\", "/").split("/") if p]
    if not parts:
        return InboxClassification(InboxKind.IGNORED, reason="Empty path")
    if any(is_ignored_name(p) for p in parts):
        return InboxClassification(InboxKind.IGNORED, reason="Hidden, partial or system file")
    name = parts[-1]
    ext = posixpath.splitext(name)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        return InboxClassification(
            InboxKind.UNSUPPORTED,
            reason=f"Unsupported file type '{ext or name}'. Allowed: {allowed}",
        )
    top = parts[0].lower()
    if top == "own" and len(parts) >= 2:
        # A language folder only counts when something (the file) follows it.
        language = language_from_folder(parts[1]) if len(parts) >= 3 else None
        return InboxClassification(
            InboxKind.AUTO, PermissionType.OWN_CONTENT, OWN_NOTE, language=language
        )
    if top in ("campaign", "other") and len(parts) >= 3:
        note = clean_note(parts[1])
        if note:
            ptype = (
                PermissionType.CAMPAIGN_OR_CREATOR_PERMISSION
                if top == "campaign"
                else PermissionType.OTHER
            )
            language = language_from_folder(parts[2]) if len(parts) >= 4 else None
            return InboxClassification(
                InboxKind.AUTO,
                ptype,
                note,
                language=language,
                campaign_name=" ".join(note.split())[:CAMPAIGN_NAME_MAX_LENGTH]
                if top == "campaign"
                else None,
            )
    return InboxClassification(
        InboxKind.NEEDS_PERMISSION,
        reason="Not in own/, campaign/<name>/ or other/<note>/. Set a permission to import it.",
    )


def is_stable(
    previous: tuple[int, float] | None,
    current: tuple[int, float],
    unchanged_since: float | None,
    now: float,
    stable_s: float,
) -> tuple[bool, float]:
    """Decide whether a file stopped changing.

    previous/current are (size, mtime). Returns (stable, new unchanged_since). The clock restarts
    whenever size or mtime differ from the previous scan.
    """
    if previous != current or unchanged_since is None:
        return False, now
    return now - unchanged_since >= stable_s, unchanged_since


def validate_relative_path(relative_path: str) -> str:
    """Normalize a client-supplied inbox path; reject absolute paths, '..' and empty parts."""
    raw = relative_path.replace("\\", "/")
    if not raw.strip() or raw.startswith("/") or "\x00" in raw:
        raise ValueError("Invalid inbox path")
    parts = raw.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError("Invalid inbox path")
    return "/".join(parts)


README_TEXT = """ClipForge inbox
Drop video files (mp4, mov, mkv, webm) into the folders below. ClipForge imports them
once they stop growing, and MOVES them into its own storage, so this folder empties itself.

  own/               your own videos
  campaign/<name>/   videos for the campaign <name>: they link to the campaign of that name,
                     which ClipForge creates (active, no rules) if it does not exist yet
  other/<note>/      anything else, with a short note as the folder name

Language: ClipForge supports Arabic and English. Put the video in an ar/ or en/ folder
right after the permission folder to say what language is spoken:

  own/ar/video.mp4              campaign/<name>/ar/video.mp4
  own/en/video.mp4              other/<note>/en/video.mp4

Without an ar/ or en/ folder the language is English. The language is never guessed from
the audio; you can change it later on the video page (that re-runs the transcription).

Files placed anywhere else are not imported automatically: open ClipForge, Videos page,
and set the permission for each one. Hidden, partial and unsupported files are ignored.
"""
