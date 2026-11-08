"""Face detector port (FR-RND-02). The default implementation is UltraFace (ONNX); MediaPipe or
another detector can replace it behind this interface."""

from typing import Protocol

from app.core.reframe import FaceBox


class FaceDetectorUnavailable(RuntimeError):
    """The detector's runtime (onnxruntime, numpy) or model file is missing on this worker."""


class FaceDetector(Protocol):
    def detect(self, frame_rgb: bytes, width: int, height: int) -> list[FaceBox]:
        """Faces in one RGB24 frame, boxes normalised to 0..1 of the frame."""
        ...
