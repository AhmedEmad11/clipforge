"""RQ job entrypoints."""

import socket
from typing import Any

from app.adapters.video.ffmpeg import ffmpeg_version


def ping(payload: str) -> dict[str, Any]:
    """No-op job proving the queue, worker image and ffmpeg work."""
    return {
        "payload": payload,
        "worker": socket.gethostname(),
        "ffmpeg": ffmpeg_version(),
    }
