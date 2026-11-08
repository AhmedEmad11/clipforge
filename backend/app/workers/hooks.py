"""RQ entrypoint for hook alternatives (queue `gpu`: it shares the GPU with Whisper and
highlight detection, so the three never run at once, FR-HLT-13)."""

from typing import Any
from uuid import UUID

from app.pipeline.hooks import execute_hook_alternatives


def run_hook_alternatives_job(run_id: str) -> dict[str, Any]:
    return execute_hook_alternatives(UUID(run_id))
