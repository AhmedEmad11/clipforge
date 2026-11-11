"""UltraFace RFB-320 face detector on onnxruntime (MIT licence, see assets/models).

numpy and onnxruntime are imported lazily: they exist only in the worker-gpu image (they come
with faster-whisper), so the API and CPU worker never import them.

Model contract (verified): input `input` [1,3,240,320] float32 RGB, (pixel-127)/128, CHW;
outputs `scores` [1,4420,2] (column 1 = face probability) and `boxes` [1,4420,4] with decoded,
normalised x1,y1,x2,y2.
"""

from pathlib import Path
from typing import Any

from app.adapters.face.base import FaceDetectorUnavailable
from app.core.reframe import FaceBox, nms

MODEL_PATH = Path(__file__).resolve().parents[2] / "assets" / "models" / "ultraface-rfb-320.onnx"
INPUT_W = 320
INPUT_H = 240


class UltraFaceDetector:
    def __init__(
        self,
        model_path: Path = MODEL_PATH,
        *,
        min_confidence: float = 0.6,
        nms_iou: float = 0.3,
    ) -> None:
        try:
            import numpy as np
            import onnxruntime as ort
        except ImportError as exc:
            raise FaceDetectorUnavailable(
                "face detection needs onnxruntime and numpy, which this worker does not have"
            ) from exc
        if not model_path.is_file():
            raise FaceDetectorUnavailable(f"the face model file is missing: {model_path.name}")
        options = ort.SessionOptions()
        options.log_severity_level = 3  # the model triggers harmless warnings
        self._np: Any = np
        self._session = ort.InferenceSession(
            str(model_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self._input_name = self._session.get_inputs()[0].name
        self._min_confidence = min_confidence
        self._nms_iou = nms_iou

    def detect(self, frame_rgb: bytes, width: int, height: int) -> list[FaceBox]:
        np = self._np
        k = width // INPUT_W
        if k < 1 or (width, height) != (INPUT_W * k, INPUT_H * k):
            raise ValueError(
                f"UltraFace expects {INPUT_W}x{INPUT_H} frames or an integer multiple of "
                f"that, got {width}x{height}"
            )
        frame = np.frombuffer(frame_rgb, dtype=np.uint8).reshape(height, width, 3)
        if k > 1:  # box-filter down to the model input
            frame = frame.reshape(INPUT_H, k, INPUT_W, k, 3).astype(np.float32).mean(axis=(1, 3))
        tensor = ((frame.astype(np.float32) - 127.0) / 128.0).transpose(2, 0, 1)[None]
        scores, boxes = self._session.run(None, {self._input_name: tensor})
        face_prob = scores[0, :, 1]
        keep = np.nonzero(face_prob >= self._min_confidence)[0]
        candidates = [
            FaceBox(
                float(min(max(boxes[0, i, 0], 0.0), 1.0)),
                float(min(max(boxes[0, i, 1], 0.0), 1.0)),
                float(min(max(boxes[0, i, 2], 0.0), 1.0)),
                float(min(max(boxes[0, i, 3], 0.0), 1.0)),
                float(face_prob[i]),
            )
            for i in keep
        ]
        return nms(candidates, self._nms_iou)
