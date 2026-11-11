"""Campaign rules that need no I/O (FR-CMP-01..05, FR-CMP-08): link and file validation,
watermark settings, text extraction and the rules block that goes into prompts."""

from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from app.core.urls import UrlError, validate_url_syntax

CAMPAIGN_NAME_MAX_LENGTH = 200
LINK_MAX_LENGTH = 2000
MAX_RULE_FILE_BYTES = 20 * 1024 * 1024
MAX_WATERMARK_BYTES = 5 * 1024 * 1024
# Text read from a TXT or MD file is capped, so a huge log file cannot bloat the database.
MAX_EXTRACTED_CHARS = 200_000
TEXT_EXTENSIONS = frozenset({".txt", ".md"})
RULE_FILE_EXTENSIONS = frozenset({".pdf", ".txt", ".md", ".png", ".jpg", ".jpeg", ".webp"})
WATERMARK_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})

CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


class CampaignStatus(StrEnum):
    ACTIVE = "active"
    ENDED = "ended"


class WatermarkMode(StrEnum):
    CAMPAIGN = "campaign"
    CUSTOM = "custom"
    NONE = "none"


class WatermarkPosition(StrEnum):
    TOP_LEFT = "top_left"
    TOP_CENTER = "top_center"
    TOP_RIGHT = "top_right"
    BOTTOM_LEFT = "bottom_left"
    BOTTOM_CENTER = "bottom_center"
    BOTTOM_RIGHT = "bottom_right"


DEFAULT_WATERMARK_POSITION = WatermarkPosition.BOTTOM_RIGHT
DEFAULT_WATERMARK_WIDTH_PCT = 20.0
DEFAULT_WATERMARK_OPACITY = 0.85
DEFAULT_WATERMARK_MARGIN_PX = 40


class CampaignError(ValueError):
    """A campaign input is invalid; the message tells the owner what to change."""


def clean_campaign_name(name: str) -> str:
    """Collapse whitespace and cap the length (inbox folder names are free text)."""
    cleaned = " ".join(name.split())[:CAMPAIGN_NAME_MAX_LENGTH].strip()
    if not cleaned:
        raise CampaignError("The campaign name is empty. Type a name.")
    return cleaned


def validate_campaign_link(link: str) -> str:
    """http or https only, no credentials. The link is stored and shown, never fetched."""
    cleaned = link.strip()
    if len(cleaned) > LINK_MAX_LENGTH:
        raise CampaignError(f"The link is longer than {LINK_MAX_LENGTH} characters.")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise CampaignError("The link must not contain spaces.")
    try:
        validate_url_syntax(cleaned)
    except UrlError as exc:
        raise CampaignError(
            f"The campaign link is not valid: {exc}. Use an http or https link."
        ) from exc
    return cleaned


def content_type_for(ext: str) -> str:
    return CONTENT_TYPES.get(ext.lower(), "application/octet-stream")


def check_file_signature(ext: str, data: bytes) -> None:
    """Reject a file whose first bytes do not match its extension (a renamed .exe, say)."""
    head = data[:16]
    ok = True
    if ext == ".pdf":
        ok = data[:1024].lstrip().startswith(b"%PDF")
    elif ext == ".png":
        ok = head.startswith(b"\x89PNG\r\n\x1a\n")
    elif ext in (".jpg", ".jpeg"):
        ok = head.startswith(b"\xff\xd8\xff")
    elif ext == ".webp":
        ok = head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    elif ext in TEXT_EXTENSIONS:
        ok = b"\x00" not in data[:4096]
    if not ok:
        raise CampaignError(
            f"The file content does not look like a {ext} file. Check the file and upload it again."
        )


def validate_size(size: int, limit: int, what: str) -> None:
    if size <= 0:
        raise CampaignError(f"The {what} is empty. Choose a file with content.")
    if size > limit:
        raise CampaignError(
            f"The {what} is {size / 1024 / 1024:.1f} MB, over the {limit // 1024 // 1024} MB "
            "limit. Choose a smaller file."
        )


def extract_text(data: bytes) -> str:
    """Decode a TXT or MD file (UTF-8, with or without BOM; undecodable bytes are replaced)."""
    text = data.decode("utf-8-sig", errors="replace").replace("\r\n", "\n").replace("\x00", "")
    return text[:MAX_EXTRACTED_CHARS].strip()


@dataclass(frozen=True)
class WatermarkSettings:
    position: str = DEFAULT_WATERMARK_POSITION
    width_pct: float = DEFAULT_WATERMARK_WIDTH_PCT
    opacity: float = DEFAULT_WATERMARK_OPACITY
    margin_px: int = DEFAULT_WATERMARK_MARGIN_PX

    def validate(self) -> "WatermarkSettings":
        try:
            WatermarkPosition(self.position)
        except ValueError as exc:
            choices = ", ".join(p.value for p in WatermarkPosition)
            raise CampaignError(
                f"Unknown watermark position '{self.position}'. Choose one of: {choices}."
            ) from exc
        if not 1 <= self.width_pct <= 100:
            raise CampaignError("The watermark width must be between 1% and 100% of the frame.")
        if not 0.05 <= self.opacity <= 1:
            raise CampaignError("The watermark opacity must be between 0.05 and 1.")
        if not 0 <= self.margin_px <= 500:
            raise CampaignError("The watermark margin must be between 0 and 500 pixels.")
        return self


def trim_text(text: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 12)].rstrip() + " [trimmed]"


def rules_block(
    name: str, rules_text: str | None, files: Sequence[tuple[str, str]], max_chars: int
) -> str:
    """The campaign rules for a prompt: the written rules first, then the text of each TXT or MD
    file, cut to `max_chars` in total (FR-CMP-08). `files` is (filename, extracted_text)."""
    parts: list[str] = []
    remaining = max(0, max_chars)
    sections: list[tuple[str, str]] = []
    if (rules_text or "").strip():
        sections.append(("Rules", (rules_text or "").strip()))
    for filename, text in files:
        if text.strip():
            sections.append((f"File {filename}", text.strip()))
    for title, body in sections:
        if remaining <= len(title) + 20:
            break
        chunk = trim_text(body, remaining - len(title) - 4)
        parts.append(f"{title}:\n{chunk}")
        remaining -= len(title) + len(chunk) + 4
    if not parts:
        return f'Campaign "{name}": no written rules were provided.'
    return f'Campaign "{name}" rules:\n\n' + "\n\n".join(parts)
