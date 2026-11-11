"""Candidates: list, Ask Claude bundle export and import (FR-HLT-10/11)."""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core.highlights import format_segment_line, format_timestamp, speakable
from app.models.candidate import Candidate
from app.models.source import Source
from app.pipeline.campaign_checks import campaign_context, default_limits
from app.pipeline.highlights import (
    ScoringContext,
    build_candidate,
    load_segments,
    load_signals,
    merge_source,
    on_candidates_changed,
    render_new_clips,
    replace_origin,
    sort_key,
)
from app.prompts.loader import BUNDLE_VERSION, BUNDLE_VERSION_CAMPAIGN, render_claude_bundle
from app.schemas.highlights import CandidateOutputError, parse_candidates
from app.services.errors import ConflictError, ImportValidationError, NotFoundError

IMPORT_ORIGIN = "claude_import"
IMPORT_MODEL = "claude (manual import)"


@dataclass
class CandidateService:
    session: Session
    settings: Settings
    storage: StorageBackend

    def _source(self, source_id: UUID) -> Source:
        source = self.session.get(Source, source_id)
        if source is None:
            raise NotFoundError("Source not found. It may have been deleted; reload the list.")
        return source

    def list_candidates(self, source_id: UUID, include_all: bool = False) -> list[Candidate]:
        self._source(source_id)
        rows = list(self.session.scalars(select(Candidate).where(Candidate.source_id == source_id)))
        if not include_all:
            rows = [c for c in rows if c.kept]
        return sorted(rows, key=sort_key)

    def claude_bundle(self, source_id: UUID) -> tuple[str, str]:
        """(filename, markdown text) for the Ask Claude export (FR-HLT-10)."""
        source = self._source(source_id)
        segments = speakable(load_segments(self.session, source_id))
        if not segments:
            raise ConflictError(
                "This source has no transcript yet. Wait for transcription to finish."
            )
        picks = [
            c
            for c in self.list_candidates(source_id)
            if c.origin == "gemma"  # only Gemma's picks: the bundle is for a fresh second opinion
        ]
        pick_lines = [
            f"- words {c.start_word_idx}-{c.end_word_idx} "
            f"({format_timestamp(c.start_s)}-{format_timestamp(c.end_s)}), score {c.score:.0f}: "
            f"{c.title} | hook: {c.hook}"
            for c in picks
        ]
        title = source.original_filename or source.url or str(source.id)
        campaign = campaign_context(self.session, source_id, self.settings)
        limits = campaign.limits if campaign else default_limits(self.settings)
        text = render_claude_bundle(
            title=title,
            duration=format_timestamp(source.duration_s) if source.duration_s else "unknown",
            transcript="\n".join(format_segment_line(s) for s in segments),
            picks="\n".join(pick_lines) if pick_lines else "(none yet)",
            min_s=limits.min_s,
            max_s=limits.max_s,
            top_n=self.settings.highlight_top_n,
            first_word=segments[0].words[0].idx,
            last_word=segments[-1].words[-1].idx,
            campaign_rules=campaign.rules if campaign else None,
            overrun_s=limits.overrun_s,
        )
        return f"clipforge-claude-bundle-{str(source_id)[:8]}.md", text

    def import_candidates(self, source_id: UUID, content: str) -> list[Candidate]:
        """Validate, snap, score and store a Claude reply, then re-merge (FR-HLT-11)."""
        self._source(source_id)
        try:
            batch = parse_candidates(content, allow_fences=True)
        except CandidateOutputError as exc:
            raise ImportValidationError(exc.errors) from exc
        segments = load_segments(self.session, source_id)
        if not speakable(segments):
            raise ConflictError(
                "This source has no transcript yet. Wait for transcription to finish."
            )
        campaign = campaign_context(self.session, source_id, self.settings)
        scoring = ScoringContext.build(
            segments,
            load_signals(self.storage, source_id),
            self.settings,
            campaign.limits if campaign else None,
        )
        rows = [
            build_candidate(
                scoring,
                proposal,
                source_id=source_id,
                origin=IMPORT_ORIGIN,
                model=IMPORT_MODEL,
                prompt_version=BUNDLE_VERSION_CAMPAIGN if campaign else BUNDLE_VERSION,
            )
            for proposal in batch.candidates
        ]
        replace_origin(self.session, source_id, IMPORT_ORIGIN, rows)
        merged = merge_source(self.session, source_id, self.settings)
        new_versions = on_candidates_changed(self.session, source_id, self.settings)
        self.session.commit()
        render_new_clips(self.session, new_versions)
        return [c for c in merged if c.kept]
