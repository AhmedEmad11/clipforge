"""The UltraFace adapter (FR-RND-02). Needs onnxruntime + numpy, which only the worker-gpu image
has, so these skip on the host. Also checks that the API side never imports them."""

import importlib.util
import subprocess
import sys

import pytest

from app.adapters.face import FaceDetectorUnavailable
from app.adapters.face import ultraface as uf

HAS_RUNTIME = (
    importlib.util.find_spec("onnxruntime") is not None
    and importlib.util.find_spec("numpy") is not None
)


def test_fr_rnd_02_api_and_cpu_worker_never_import_numpy_or_onnxruntime() -> None:
    code = (
        "import sys, app.main, app.workers.render, app.workers.stages, app.adapters.face\n"
        "bad = [m for m in ('numpy', 'onnxruntime') if m in sys.modules]\n"
        "sys.exit(1 if bad else 0)\n"
    )
    result = subprocess.run(  # noqa: S603
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(HAS_RUNTIME, reason="onnxruntime is installed here")
def test_fr_rnd_02_missing_runtime_is_reported_not_crashed() -> None:
    with pytest.raises(FaceDetectorUnavailable):
        uf.UltraFaceDetector()


@pytest.mark.skipif(not HAS_RUNTIME, reason="needs onnxruntime and numpy")
def test_fr_rnd_02_model_runs_and_finds_nothing_in_a_black_frame() -> None:
    detector = uf.UltraFaceDetector()
    frame = bytes(uf.INPUT_W * uf.INPUT_H * 3)
    assert detector.detect(frame, uf.INPUT_W, uf.INPUT_H) == []
    with pytest.raises(ValueError, match="320x240"):
        detector.detect(frame, 100, 100)


@pytest.mark.skipif(not HAS_RUNTIME, reason="needs onnxruntime and numpy")
def test_fr_rnd_02_missing_model_file_is_reported(tmp_path: pytest.TempPathFactory) -> None:
    with pytest.raises(FaceDetectorUnavailable, match="missing"):
        uf.UltraFaceDetector(tmp_path / "nope.onnx")  # type: ignore[operator]
