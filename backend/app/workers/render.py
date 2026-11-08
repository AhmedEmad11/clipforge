"""RQ entrypoint for clip renders (queue `render`, served by the worker-render service)."""

from typing import Any
from uuid import UUID

from app.pipeline.render import execute_render


def run_render_job(version_id: str) -> dict[str, Any]:
    return execute_render(UUID(version_id))
