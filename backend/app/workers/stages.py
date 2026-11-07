"""RQ entrypoint for pipeline stages."""

from typing import Any
from uuid import UUID

from app.pipeline.runner import execute_stage


def run_stage(source_id: str, stage: str) -> dict[str, Any]:
    return execute_stage(UUID(source_id), stage)
