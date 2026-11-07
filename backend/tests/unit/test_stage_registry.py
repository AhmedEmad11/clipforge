"""NFR-M1 / NFR-R2: registry ordering and retry backoff."""

import pytest

from app.config import Settings
from app.pipeline.registry import StageDef, StageRegistry
from app.pipeline.stages import build_registry


def _noop(_ctx: object) -> dict[str, object]:
    return {}


def test_real_registry_order() -> None:
    registry = build_registry(Settings())
    tail = ["extract_audio", "transcribe", "analyze_audio", "detect_highlights"]
    assert registry.stages_for("url") == ["download", "probe", *tail]
    assert registry.stages_for("upload") == ["probe", *tail]
    assert registry.stages_for("inbox") == ["probe", *tail]
    assert registry.order_index("download") < registry.order_index("probe")
    assert registry.order_index("extract_audio") < registry.order_index("transcribe")
    assert registry.get("probe").next == ("extract_audio",)
    assert registry.get("extract_audio").next == ("transcribe",)
    assert registry.get("transcribe").next == ("analyze_audio",)
    assert registry.get("analyze_audio").next == ("detect_highlights",)
    assert registry.get("analyze_audio").queue == "default"
    assert registry.get("detect_highlights").next == ()
    assert registry.get("detect_highlights").queue == "gpu"  # never overlaps Whisper (FR-HLT-13)
    assert registry.get("transcribe").queue == "gpu"
    assert registry.get("transcribe").max_attempts == 2
    assert registry.get("extract_audio").queue == "default"
    assert registry.get("download").queue == "default"


def test_duplicate_and_unknown() -> None:
    registry = StageRegistry()
    stage = StageDef(name="a", label="A", func=_noop)
    registry.register(stage)
    with pytest.raises(ValueError, match="already"):
        registry.register(stage)
    with pytest.raises(KeyError):
        registry.get("zzz")


def test_validate_catches_unknown_successor() -> None:
    registry = StageRegistry()
    registry.register(StageDef(name="download", label="D", func=_noop, next=("ghost",)))
    with pytest.raises(ValueError, match="ghost"):
        registry.validate()


def test_retry_delay() -> None:
    stage = StageDef(name="x", label="X", func=_noop, backoff_s=(10, 60))
    assert stage.retry_delay_s(1) == 10
    assert stage.retry_delay_s(2) == 60
    assert stage.retry_delay_s(9) == 60
    assert stage.retry_delay_s(1, scale=0) == 0
    assert StageDef(name="y", label="Y", func=_noop, backoff_s=()).retry_delay_s(1) == 0
