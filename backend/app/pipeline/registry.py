"""Stage registry (NFR-M1). Adding a stage = one module + one `register` call.

To add `extract_audio` and `transcribe` in Phase 2:
  1. write `pipeline/stages/<name>.py` with `def run(ctx) -> dict`,
  2. add a StageDef for it in `pipeline/stages/__init__.py::build_registry`
     (queue "gpu" for Whisper),
  3. list it in `next` of its predecessor (e.g. probe.next = ("extract_audio",)).
Source status becomes `ready` when a stage without successors finishes.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from app.core.enums import SourceOrigin, SourceStatus

if TYPE_CHECKING:
    from app.pipeline.context import StageContext

StageFunc = Callable[["StageContext"], dict[str, Any]]

# First stage per source origin.
ENTRY_STAGES: dict[str, str] = {
    SourceOrigin.URL: "download",
    SourceOrigin.UPLOAD: "probe",
    SourceOrigin.INBOX: "probe",
}


@dataclass(frozen=True)
class StageDef:
    name: str
    label: str
    func: StageFunc
    queue: str = "default"
    timeout_s: int = 600
    max_attempts: int = 3
    backoff_s: tuple[int, ...] = (30, 120)
    next: tuple[str, ...] = ()
    running_source_status: str = SourceStatus.PROCESSING

    def retry_delay_s(self, failed_attempt: int, scale: float = 1.0) -> int:
        """Delay before the next attempt, given the attempt number that just failed."""
        if not self.backoff_s:
            return 0
        index = min(max(failed_attempt, 1) - 1, len(self.backoff_s) - 1)
        return round(self.backoff_s[index] * scale)


class StageRegistry:
    def __init__(self) -> None:
        self._stages: dict[str, StageDef] = {}

    def register(self, stage: StageDef) -> None:
        if stage.name in self._stages:
            raise ValueError(f"stage '{stage.name}' is already registered")
        self._stages[stage.name] = stage

    def get(self, name: str) -> StageDef:
        try:
            return self._stages[name]
        except KeyError:
            raise KeyError(f"unknown stage '{name}'") from None

    def __contains__(self, name: str) -> bool:
        return name in self._stages

    def validate(self) -> None:
        for stage in self._stages.values():
            for successor in stage.next:
                if successor not in self._stages:
                    raise ValueError(f"stage '{stage.name}' lists unknown successor '{successor}'")
        for entry in ENTRY_STAGES.values():
            if entry not in self._stages:
                raise ValueError(f"entry stage '{entry}' is not registered")

    def stages_for(self, origin: str) -> list[str]:
        """Stages reachable from the origin's entry stage, in pipeline (breadth-first) order."""
        entry = ENTRY_STAGES[origin]
        order: list[str] = []
        queue = [entry]
        while queue:
            name = queue.pop(0)
            if name in order:
                continue
            order.append(name)
            queue.extend(self.get(name).next)
        return order

    def order_index(self, name: str) -> int:
        """Global display order: URL pipeline first, then any stage only uploads use."""
        merged: list[str] = []
        for origin in (SourceOrigin.URL, SourceOrigin.UPLOAD, SourceOrigin.INBOX):
            for name_ in self.stages_for(origin):
                if name_ not in merged:
                    merged.append(name_)
        return merged.index(name) if name in merged else len(merged)
