"""Validation rules for resumable chunked uploads (FR-SRC-01). Pure: no I/O."""

import posixpath

ALLOWED_EXTENSIONS = frozenset({".mp4", ".mov", ".mkv", ".webm"})


class UploadError(ValueError):
    """The upload request is invalid."""


class OffsetMismatchError(UploadError):
    def __init__(self, received: int, offset: int) -> None:
        super().__init__(
            f"Chunk offset {offset} does not match the {received} bytes already received. "
            f"Resume from offset {received}."
        )
        self.received = received
        self.offset = offset


def validate_filename(
    filename: str, allowed: frozenset[str] = ALLOWED_EXTENSIONS
) -> tuple[str, str]:
    """Return (safe_name, lowercase_extension) or raise UploadError. `allowed` defaults to the
    video types; campaign files pass their own set (FR-CMP-02)."""
    name = posixpath.basename(filename.replace("\\", "/")).strip()
    if not name:
        raise UploadError("Filename is empty")
    ext = posixpath.splitext(name)[1].lower()
    if ext not in allowed:
        listing = ", ".join(sorted(allowed))
        raise UploadError(f"Unsupported file type '{ext or name}'. Allowed: {listing}")
    return name, ext


def validate_total_size(size_bytes: int, max_bytes: int) -> None:
    if size_bytes <= 0:
        raise UploadError("File size must be greater than zero")
    if size_bytes > max_bytes:
        raise UploadError(
            f"File is {size_bytes} bytes, which exceeds the limit of {max_bytes} bytes"
        )


def check_chunk_start(received: int, offset: int, total: int) -> None:
    """Validate the offset before reading the chunk body."""
    if offset != received:
        raise OffsetMismatchError(received, offset)
    if received >= total:
        raise UploadError("All bytes were already received. Call the complete endpoint.")


def max_chunk_length(received: int, total: int, chunk_cap: int) -> int:
    """How many bytes the next chunk may contain."""
    return max(0, min(chunk_cap, total - received))
