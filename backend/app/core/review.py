"""Pure review and log rules (FR-REV-02/07/09, FR-LOG-02/04/05): file naming, status changes,
post-link validation and snapping a manual selection to word boundaries. No I/O."""

import re
import unicodedata
from bisect import bisect_left
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from urllib.parse import urlsplit

from app.core.render_plan import ClipStatus
from app.core.urls import UrlError, validate_url_syntax

MIN_CLIP_S = 1.0  # shortest clip the owner can cut or create
TIME_DECIMALS = 3  # times are stored to the millisecond; the UI steps by 0.1 s (FR-REV-03)
MAX_NOTES_LENGTH = 5000
MAX_REJECT_REASON_LENGTH = 500
MAX_LINK_URL_LENGTH = 2048


def round_time(seconds: float) -> float:
    return round(seconds, TIME_DECIMALS)


# --------------------------------------------------------------------------------------------
# File names (FR-REV-08, FR-REV-09)
# --------------------------------------------------------------------------------------------

_BAD_CHARS = re.compile(r'[\x00-\x1f\x7f/\\:*?"<>|]+')
_SPACES = re.compile(r"\s+")
_RESERVED = {
    "con",
    "prn",
    "aux",
    "nul",
    *(f"com{i}" for i in range(1, 10)),
    *(f"lpt{i}" for i in range(1, 10)),
}
_NUMBER_PREFIX = re.compile(r"^(\d+)-")
_VIDEO_EXTENSION = re.compile(r"\.(mp4|mkv|mov|webm|avi|m4v)$", re.IGNORECASE)


def sanitize_filename(text: str, *, max_len: int = 60, fallback: str = "clip") -> str:
    """A name that is safe on any file system: no separators, control or reserved characters,
    no leading or trailing dots and spaces, at most `max_len` characters. Letters of any
    script (for example Arabic) are kept."""
    cleaned = unicodedata.normalize("NFKC", text)
    cleaned = _BAD_CHARS.sub(" ", cleaned)
    cleaned = _SPACES.sub(" ", cleaned).strip(" .")
    cleaned = cleaned[:max_len].strip(" .")
    if not cleaned:
        return fallback
    if cleaned.split(".", 1)[0].lower() in _RESERVED:
        cleaned = f"_{cleaned}"
    return cleaned


def source_display_name(original_filename: str | None, url: str | None) -> str:
    """Human name of a source: its file name without extension, else the URL's host and path."""
    if original_filename and original_filename.strip():
        return _VIDEO_EXTENSION.sub("", original_filename.strip())
    if url:
        try:
            parts = urlsplit(url)
        except ValueError:
            return url
        tail = parts.path.rstrip("/").rsplit("/", 1)[-1]
        return f"{parts.hostname or ''} {tail}".strip() or url
    return "Untitled video"


def output_filename(number: int, title: str) -> str:
    """`NN-<safe title>.mp4`; the number keeps files of one video apart and in review order."""
    return f"{number:02d}-{sanitize_filename(title, max_len=60)}.mp4"


def parse_clip_number(filename: str) -> int | None:
    match = _NUMBER_PREFIX.match(filename)
    return int(match.group(1)) if match else None


def pick_clip_number(used: Iterable[int]) -> int:
    """Smallest number from 1 that no other clip of the video uses (stable once assigned)."""
    taken = set(used)
    number = 1
    while number in taken:
        number += 1
    return number


def output_folder_name(source_name: str, taken_by_others: Iterable[str], source_id: str) -> str:
    """Folder name for a video's kept clips. Two videos with the same name get a short id suffix
    so their clips never mix."""
    safe = sanitize_filename(source_name, max_len=80, fallback="video")
    if safe.lower() in {name.lower() for name in taken_by_others}:
        return f"{safe}-{source_id.replace('-', '')[:8]}"
    return safe


def unique_names(names: Sequence[str]) -> list[str]:
    """Make file names unique (case-insensitive) by inserting -2, -3... before the extension."""
    seen: set[str] = set()
    out: list[str] = []
    for name in names:
        stem, dot, ext = name.rpartition(".")
        if not dot:
            stem, ext = name, ""
        candidate, n = name, 1
        while candidate.lower() in seen:
            n += 1
            candidate = f"{stem}-{n}.{ext}" if ext else f"{stem}-{n}"
        seen.add(candidate.lower())
        out.append(candidate)
    return out


# --------------------------------------------------------------------------------------------
# Status (FR-REV-02, FR-LOG-02, FR-LOG-05)
# --------------------------------------------------------------------------------------------

#: Statuses for which the clip's MP4 lives in the output folder. `posted` keeps the file: a
#: clip the owner already published stays where they can find it.
OUTPUT_STATUSES = frozenset({ClipStatus.KEPT, ClipStatus.POSTED})


def wants_output(status: str) -> bool:
    return status in OUTPUT_STATUSES


@dataclass(frozen=True)
class StatusChange:
    status: str
    reject_reason: str | None
    changed: bool


def apply_status(current: str, requested: str, reject_reason: str | None) -> StatusChange:
    """Any status may follow any other (the owner can undo a decision, FR-LOG-05). A reason is
    only kept while the clip is rejected."""
    reason = (reject_reason or "").strip() or None if requested == ClipStatus.REJECTED else None
    return StatusChange(requested, reason, requested != current)


def output_state(status: str, output_path: str | None) -> str:
    """none: not in the output folder. pending: kept but no finished render yet. copied."""
    if not wants_output(status):
        return "none"
    return "copied" if output_path else "pending"


def status_after_link(current: str) -> str:
    """Adding a post link marks the clip posted (FR-LOG-05)."""
    return ClipStatus.POSTED


# --------------------------------------------------------------------------------------------
# Post links (FR-LOG-03/04, NFR-S3)
# --------------------------------------------------------------------------------------------


class Platform(StrEnum):
    TIKTOK = "tiktok"
    YOUTUBE_SHORTS = "youtube_shorts"
    INSTAGRAM_REELS = "instagram_reels"
    OTHER = "other"


def validate_post_url(url: str) -> str:
    """The cleaned URL, or ValueError with a message for the owner. Only http and https; no
    credentials. The URL is stored and shown, never fetched."""
    cleaned = url.strip()
    if len(cleaned) > MAX_LINK_URL_LENGTH:
        raise ValueError(f"The link is longer than {MAX_LINK_URL_LENGTH} characters.")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValueError("The link must not contain spaces.")
    try:
        cleaned, _host = validate_url_syntax(cleaned)
    except UrlError as exc:
        raise ValueError(
            f"This is not a valid link: {exc}. Paste a full http or https URL."
        ) from exc
    return cleaned


# --------------------------------------------------------------------------------------------
# Manual clips (FR-REV-07)
# --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SnappedRange:
    start_s: float
    end_s: float
    start_word: int
    end_word: int


def snap_selection_to_words(
    words: Sequence[tuple[int, float, float]], start_s: float, end_s: float
) -> SnappedRange | None:
    """Snap a time range to word boundaries: the start moves to the nearest word start and the
    end to the nearest word end. `words` is (idx, start_s, end_s) in order. Sentence and length
    rules are not applied (the owner chose this range). None when there are no words."""
    if not words:
        return None
    starts = [w[1] for w in words]
    ends = [w[2] for w in words]

    def nearest(values: list[float], target: float) -> int:
        pos = bisect_left(values, target)
        if pos == 0:
            return 0
        if pos == len(values):
            return len(values) - 1
        return pos if values[pos] - target < target - values[pos - 1] else pos - 1

    first = nearest(starts, start_s)
    last = max(nearest(ends, end_s), first)
    return SnappedRange(starts[first], ends[last], words[first][0], words[last][0])


def snap_word_range(
    words: Sequence[tuple[int, float, float]], start_word: int, end_word: int
) -> SnappedRange | None:
    """The time range of global word indices start_word..end_word (swapped if reversed).
    None when either index is not in `words`."""
    lo, hi = sorted((start_word, end_word))
    by_idx = {w[0]: w for w in words}
    if lo not in by_idx or hi not in by_idx:
        return None
    return SnappedRange(by_idx[lo][1], by_idx[hi][2], lo, hi)


def title_from_text(text: str, *, max_words: int = 8, max_len: int = 80) -> str:
    """A default title for a manual clip: its first words."""
    parts = text.split()
    title = " ".join(parts[:max_words])
    if len(parts) > max_words:
        title += "..."
    return title[:max_len].strip() or "Manual clip"
