"""Raw-body uploads for small files (campaign files, watermarks): the file is the request body
and the name comes from the query string, so no multipart dependency is needed."""

from typing import Any

from fastapi import Request

from app.services.errors import PayloadTooLargeError

RAW_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {"application/octet-stream": {"schema": {"type": "string", "format": "binary"}}},
    }
}


def _too_large(limit: int, what: str) -> str:
    return f"The {what} is over the {limit // 1024 // 1024} MB limit. Choose a smaller file."


async def read_limited_body(request: Request, limit: int, what: str) -> bytes:
    """The request body, refused as soon as it passes `limit` bytes."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise PayloadTooLargeError(_too_large(limit, what))
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise PayloadTooLargeError(_too_large(limit, what))
        chunks.append(chunk)
    return b"".join(chunks)
