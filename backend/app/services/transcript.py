"""Read side of the transcript and playback of the original media (FR-TRN-04)."""

from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend
from app.models.source import Source
from app.models.transcript import TranscriptSegment, TranscriptWord
from app.schemas.transcript import TranscriptOut, TranscriptSegmentOut, TranscriptWordOut
from app.services.errors import NotFoundError

MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
}


@dataclass
class TranscriptService:
    session: Session
    storage: StorageBackend

    def _source(self, source_id: UUID) -> Source:
        source = self.session.get(Source, source_id)
        if source is None:
            raise NotFoundError("Source not found. It may have been deleted; reload the list.")
        return source

    def get_transcript(self, source_id: UUID) -> TranscriptOut:
        source = self._source(source_id)
        segments = self.session.scalars(
            select(TranscriptSegment)
            .where(TranscriptSegment.source_id == source_id)
            .order_by(TranscriptSegment.idx)
        ).all()
        # An empty transcript (silent audio) is still a transcript once the model is recorded.
        if not segments and source.transcript_model is None:
            raise NotFoundError(
                "This source has no transcript yet. "
                "Wait for Transcribe to finish, or retry it from the source page."
            )
        words_by_segment: dict[UUID, list[TranscriptWordOut]] = {}
        rows = self.session.execute(
            select(
                TranscriptWord.segment_id,
                TranscriptWord.idx,
                TranscriptWord.start_s,
                TranscriptWord.end_s,
                TranscriptWord.text,
                TranscriptWord.prob,
            )
            .where(TranscriptWord.source_id == source_id)
            .order_by(TranscriptWord.idx)
        )
        for segment_id, idx, start_s, end_s, text, prob in rows:
            words_by_segment.setdefault(segment_id, []).append(
                TranscriptWordOut(idx=idx, start_s=start_s, end_s=end_s, text=text, prob=prob)
            )
        return TranscriptOut(
            language=source.language,
            model=source.transcript_model,
            segments=[
                TranscriptSegmentOut(
                    idx=seg.idx,
                    start_s=seg.start_s,
                    end_s=seg.end_s,
                    text=seg.text,
                    speaker=seg.speaker,
                    words=words_by_segment.get(seg.id, []),
                )
                for seg in segments
            ],
        )

    def media_file(self, source_id: UUID) -> tuple[Path, str]:
        source = self._source(source_id)
        if not source.file_path:
            raise NotFoundError(
                "This source has no media file yet. Wait for the upload or download to finish."
            )
        path = self.storage.resolve(source.file_path)
        if not path.is_file():
            raise NotFoundError(
                "The media file is missing on disk. Delete this source and add it again."
            )
        return path, MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")
