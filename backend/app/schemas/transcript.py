from pydantic import BaseModel


class TranscriptWordOut(BaseModel):
    idx: int
    start_s: float
    end_s: float
    text: str
    prob: float | None


class TranscriptSegmentOut(BaseModel):
    idx: int
    start_s: float
    end_s: float
    text: str
    speaker: str | None
    words: list[TranscriptWordOut]


class TranscriptOut(BaseModel):
    language: str | None
    model: str | None
    segments: list[TranscriptSegmentOut]
