from app.adapters.face.base import FaceDetector, FaceDetectorUnavailable

__all__ = ["FaceDetector", "FaceDetectorUnavailable", "create_face_detector"]


def create_face_detector(min_confidence: float, nms_iou: float) -> FaceDetector:
    """The default detector. The import is lazy so numpy/onnxruntime load only when used."""
    from app.adapters.face.ultraface import UltraFaceDetector

    return UltraFaceDetector(min_confidence=min_confidence, nms_iou=nms_iou)
