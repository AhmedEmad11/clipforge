"""The output folder for kept clips (FR-REV-09, ADR 0009).

A clip that is kept (or posted) has a copy of its current finished render at
`{output_dir}/<video name>/<NN>-<title>.mp4`. The relative path is stored on the clip the first
time and never changes, so the file keeps its name across re-cuts: a re-cut replaces the file in
place once the new version has finished rendering. Moving the clip back to to_review or to
rejected removes the file. Copies go to a temp name first and are renamed into place, so a
reader never sees half a file.
"""

import contextlib
import logging
import os
import shutil
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core.render_plan import RenderStatus
from app.core.review import (
    output_filename,
    output_folder_name,
    parse_clip_number,
    pick_clip_number,
    source_display_name,
    wants_output,
)
from app.models.candidate import Candidate
from app.models.clip import Clip, ClipVersion
from app.models.source import Source

log = logging.getLogger(__name__)


def resolve_output(settings: Settings, relative_path: str) -> Path:
    """Absolute path inside the output folder; ValueError if it would escape it."""
    root = Path(settings.output_dir).resolve()
    path = (root / relative_path).resolve()
    if not path.is_relative_to(root):
        raise ValueError("path escapes the output directory")
    return path


def latest_done_version(clip: Clip) -> ClipVersion | None:
    done = [v for v in clip.versions if v.render_status == RenderStatus.DONE and v.output_path]
    return max(done, key=lambda v: v.version, default=None)


def assign_output_path(session: Session, clip: Clip) -> str:
    """Pick `<folder>/<NN>-<title>.mp4` for a clip that has none yet."""
    source = session.get(Source, clip.source_id)
    if source is None:
        raise LookupError("source not found")
    # Serialize concurrent keeps of the same video so they get different numbers.
    session.execute(select(Source.id).where(Source.id == source.id).with_for_update())
    mine = [
        p
        for p in session.scalars(
            select(Clip.output_path).where(
                Clip.source_id == source.id, Clip.output_path.is_not(None), Clip.id != clip.id
            )
        )
        if p
    ]
    if mine:
        folder = mine[0].rsplit("/", 1)[0]
    else:
        others = [
            p.rsplit("/", 1)[0]
            for p in session.scalars(
                select(Clip.output_path).where(
                    Clip.source_id != source.id, Clip.output_path.is_not(None)
                )
            )
            if p and "/" in p
        ]
        folder = output_folder_name(
            source_display_name(source.original_filename, source.url), others, str(source.id)
        )
    used = [n for p in mine if (n := parse_clip_number(p.rsplit("/", 1)[-1])) is not None]
    title = clip.title
    if not title and clip.candidate_id:
        cand = session.get(Candidate, clip.candidate_id)
        title = cand.title if cand else None
    return f"{folder}/{output_filename(pick_clip_number(used), title or 'clip')}"


def copy_atomic(src: Path, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(f".{dest.name}.part")
    try:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dest)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise


def remove_output_file(settings: Settings, relative_path: str) -> None:
    """Delete the copy and its folder when that is left empty. Never raises."""
    try:
        path = resolve_output(settings, relative_path)
        path.unlink(missing_ok=True)
        with contextlib.suppress(OSError):  # not empty: other clips live there
            path.parent.rmdir()
    except (OSError, ValueError):
        log.warning("could not remove output file %s", relative_path, exc_info=True)


def sync_output(
    session: Session, clip: Clip, settings: Settings, storage: StorageBackend
) -> str | None:
    """Make the output folder match the clip's status. Updates `clip.output_path` (the caller
    commits). Returns an error message for the owner when the copy failed, else None. A kept
    clip without a finished render stays pending and is copied when the render finishes."""
    if not wants_output(clip.status):
        if clip.output_path:
            remove_output_file(settings, clip.output_path)
            clip.output_path = None
        return None
    version = latest_done_version(clip)
    if version is None or not version.output_path:
        return None
    try:
        src = storage.resolve(version.output_path)
        if not src.is_file():
            raise FileNotFoundError(src.name)
        rel = clip.output_path or assign_output_path(session, clip)
        copy_atomic(src, resolve_output(settings, rel))
    except (OSError, ValueError, LookupError) as exc:
        log.warning("could not copy clip %s to the output folder", clip.id, exc_info=True)
        return (
            f"The clip is marked as kept, but copying it to the output folder failed "
            f"({exc.__class__.__name__}: {exc}). Check that the folder is writable and has free "
            "space, then mark the clip as kept again."
        )
    clip.output_path = rel
    return None


def sync_after_render(
    session: Session, clip_id: UUID, settings: Settings, storage: StorageBackend
) -> str | None:
    """Called when a version finished rendering: replace the clip's file in the output folder if
    the clip is kept or posted (FR-REV-09). Commits."""
    clip = session.scalars(
        select(Clip).where(Clip.id == clip_id).options(selectinload(Clip.versions))
    ).one_or_none()
    if clip is None or not wants_output(clip.status):
        return None
    error = sync_output(session, clip, settings, storage)
    session.commit()
    return error
