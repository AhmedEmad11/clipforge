"""Contract for hook alternatives from the local LLM (FR-REV-05)."""

import json
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError

HOOK_COUNT = 3
MAX_HOOK_LENGTH = 150

Hook = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_HOOK_LENGTH)
]


class HookBatch(BaseModel):
    model_config = ConfigDict(extra="forbid", title="HookAlternatives")

    hooks: list[Hook] = Field(
        min_length=HOOK_COUNT,
        max_length=HOOK_COUNT,
        description="Alternative opening lines, each different in angle.",
    )


def hooks_json_schema() -> dict[str, Any]:
    return HookBatch.model_json_schema()


class HookOutputError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def parse_hooks(text: str) -> HookBatch:
    body = text.strip()
    if not body:
        raise HookOutputError(["The reply is empty."])
    try:
        data = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HookOutputError([f"Not valid JSON: {exc.msg}."]) from exc
    try:
        batch = HookBatch.model_validate(data)
    except ValidationError as exc:
        raise HookOutputError(
            [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()]
        ) from exc
    if len({h.casefold() for h in batch.hooks}) < len(batch.hooks):
        raise HookOutputError(["hooks: the alternatives must all be different."])
    return batch
