"""Inbox scanning and import (FR-SRC-07..09).

Crash safety: the Source id is chosen first, the file is renamed to sources/{id}/original.<ext>
and only then is the row committed. A crash between the two leaves an orphan directory in media
(the video is safe, no duplicate source can exist); a crash before the rename leaves the file in the
inbox and no row. A failed commit moves the file back.
"""

import contextlib
import logging
import os
import posixpath
import time
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.orm import Session

from app.adapters.storage import StorageBackend
from app.config import Settings
from app.core.enums import SourceLanguage, SourceOrigin, SourceStatus
from app.core.inbox import (
    README_TEXT,
    InboxKind,
    classify,
    is_ignored_name,
    is_stable,
    validate_relative_path,
)
from app.models.source import Source
from app.pipeline.registry import ENTRY_STAGES, StageRegistry
from app.pipeline.runner import RunnerDeps, enqueue_stage
from app.schemas.inbox import InboxImport, InboxItem, InboxItemStatus, InboxList
from app.schemas.sources import SourceDetail
from app.services.campaigns import get_or_create_by_name
from app.services.errors import ConflictError, InvalidRequestError, NotFoundError
from app.services.sources import SourceService

log = logging.getLogger(__name__)

SUBFOLDERS = ("own", "campaign", "other")


@dataclass(frozen=True)
class InboxFile:
    relative_path: str
    size: int
    mtime: float


def ensure_inbox_layout(inbox_dir: str | Path) -> None:
    root = Path(inbox_dir)
    for name in SUBFOLDERS:
        (root / name).mkdir(parents=True, exist_ok=True)
    readme = root / "README.txt"
    # Refresh our own README when its text changed (e.g. language folders), never a custom one.
    if not readme.exists() or readme.read_text(encoding="utf-8").startswith(README_TEXT[:15]):
        readme.write_text(README_TEXT, encoding="utf-8")


def walk_inbox(root: Path) -> Iterator[InboxFile]:
    """Regular files under root. Hidden entries and symlinks are skipped; vanishing is tolerated."""
    stack = [""]
    while stack:
        rel_dir = stack.pop()
        try:
            entries = list(os.scandir(root / rel_dir if rel_dir else root))
        except OSError:
            continue
        for entry in entries:
            rel = f"{rel_dir}/{entry.name}" if rel_dir else entry.name
            try:
                if entry.is_symlink():
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if not entry.name.startswith("."):
                        stack.append(rel)
                    continue
                if not entry.is_file(follow_symlinks=False) or is_ignored_name(entry.name):
                    continue
                st = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            yield InboxFile(rel, st.st_size, st.st_mtime)


@dataclass
class InboxTracker:
    """Long-lived scanner memory: (size, mtime, unchanged_since) per path."""

    clock: Callable[[], float] = time.time
    _seen: dict[str, tuple[int, float, float | None]] = field(default_factory=dict)

    def observe(self, f: InboxFile, stable_s: float) -> bool:
        prev = self._seen.get(f.relative_path)
        previous = (prev[0], prev[1]) if prev else None
        stable, since = is_stable(
            previous, (f.size, f.mtime), prev[2] if prev else None, self.clock(), stable_s
        )
        self._seen[f.relative_path] = (f.size, f.mtime, since)
        return stable

    def prune(self, present: set[str]) -> None:
        for key in [k for k in self._seen if k not in present]:
            del self._seen[key]

    def forget(self, path: str) -> None:
        self._seen.pop(path, None)


@dataclass
class InboxService:
    session: Session
    settings: Settings
    storage: StorageBackend
    registry: StageRegistry

    @property
    def root(self) -> Path:
        return Path(self.settings.inbox_dir)

    def _deps(self) -> RunnerDeps:
        return RunnerDeps(
            session_factory=lambda: Session(bind=self.session.get_bind(), expire_on_commit=False),
            registry=self.registry,
            settings=self.settings,
            storage=self.storage,
        )

    # ---- listing (API) -------------------------------------------------
    def list_pending(self, now: float | None = None) -> InboxList:
        now = time.time() if now is None else now
        items: list[InboxItem] = []
        for f in sorted(walk_inbox(self.root), key=lambda x: x.relative_path):
            c = classify(f.relative_path)
            if c.kind == InboxKind.NEEDS_PERMISSION:
                waiting = now - f.mtime < self.settings.inbox_stable_s
                status = InboxItemStatus.WAITING if waiting else InboxItemStatus.NEEDS_PERMISSION
            elif c.kind == InboxKind.UNSUPPORTED:
                status = InboxItemStatus.UNSUPPORTED
            else:
                continue
            items.append(
                InboxItem(
                    relative_path=f.relative_path,
                    size_bytes=f.size,
                    modified_at=datetime.fromtimestamp(f.mtime, UTC),
                    status=status,
                    reason=c.reason,
                )
            )
        return InboxList(inbox_path_hint=self.settings.inbox_host_hint, items=items)

    # ---- manual import (API) -------------------------------------------
    def _safe_path(self, relative_path: str) -> Path:
        try:
            rel = validate_relative_path(relative_path)
        except ValueError as exc:
            raise InvalidRequestError(str(exc)) from exc
        real_root = os.path.realpath(self.root)
        candidate = os.path.join(real_root, *rel.split("/"))
        # Rejects symlinked files or directories anywhere on the path.
        if os.path.realpath(candidate) != candidate:
            raise InvalidRequestError(
                "Invalid inbox path. Reload the inbox list and choose the file again."
            )
        return Path(candidate)

    def import_manual(self, body: InboxImport) -> SourceDetail:
        src = self._safe_path(body.relative_path)
        rel = validate_relative_path(body.relative_path)
        try:
            st = src.stat()
        except OSError as exc:
            raise NotFoundError("That file is no longer in the inbox. Reload the list.") from exc
        if not src.is_file():
            raise NotFoundError("That file is no longer in the inbox. Reload the list.")
        c = classify(rel)
        if c.kind in (InboxKind.UNSUPPORTED, InboxKind.IGNORED):
            raise InvalidRequestError(
                c.reason
                or "This file cannot be imported. Check the file type and size, then try again."
            )
        if time.time() - st.st_mtime < self.settings.inbox_stable_s:
            raise ConflictError("The file is still being copied. Try again in a few seconds.")
        source = self._import(
            src,
            body.permission_type,
            body.permission_note,
            body.language or c.language or self.settings.default_language,
        )
        return self._detail(source)

    def _detail(self, source: Source) -> SourceDetail:
        return SourceService(self.session, self.settings, self.storage, self.registry).get_detail(
            source.id
        )

    # ---- shared import ---------------------------------------------------
    def _import(
        self,
        src: Path,
        permission_type: str,
        permission_note: str,
        language: SourceLanguage,
        campaign_name: str | None = None,
    ) -> Source:
        name = src.name
        ext = posixpath.splitext(name)[1].lower()
        source_id = uuid.uuid4()
        dest = self.storage.original_path(source_id, ext)
        try:
            self.storage.import_file(src, dest)
        except FileNotFoundError as exc:
            self.storage.delete_source(source_id)
            raise NotFoundError("That file is no longer in the inbox. Reload the list.") from exc
        try:
            campaign = get_or_create_by_name(self.session, campaign_name) if campaign_name else None
            source = Source(
                id=source_id,
                campaign_id=campaign.id if campaign else None,
                origin=SourceOrigin.INBOX,
                original_filename=name,
                file_path=self.storage.relative(dest),
                size_bytes=dest.stat().st_size,
                permission_type=permission_type,
                permission_note=permission_note,
                language=language,
                status=SourceStatus.PROCESSING,
            )
            self.session.add(source)
            self.session.commit()
        except BaseException:
            self.session.rollback()
            log.exception("could not record inbox source for %s; moving the file back", name)
            with contextlib.suppress(OSError):
                if not src.exists():
                    self.storage.import_file(dest, src)
            self.storage.delete_source(source_id)
            raise
        enqueue_stage(self.session, source_id, ENTRY_STAGES[SourceOrigin.INBOX], deps=self._deps())
        log.info("imported inbox file %s as source %s", name, source_id)
        return source

    # ---- scanner ---------------------------------------------------------
    def scan_once(self, tracker: InboxTracker) -> int:
        """One pass over the inbox. Returns how many files were imported."""
        files = list(walk_inbox(self.root))
        tracker.prune({f.relative_path for f in files})
        imported = 0
        for f in files:
            c = classify(f.relative_path)
            if c.kind != InboxKind.AUTO:
                continue
            if not tracker.observe(f, self.settings.inbox_stable_s):
                continue
            src = self.root / f.relative_path
            try:
                st = src.stat()
                if (st.st_size, st.st_mtime) != (f.size, f.mtime):
                    tracker.forget(f.relative_path)  # changed between walk and now
                    continue
                assert c.permission_type is not None and c.permission_note is not None  # noqa: S101
                self._import(
                    src,
                    c.permission_type,
                    c.permission_note,
                    c.language or self.settings.default_language,
                    c.campaign_name,
                )
                imported += 1
            except (FileNotFoundError, NotFoundError):
                log.info("inbox file vanished before import: %s", f.relative_path)
            except Exception:
                log.exception("inbox import failed for %s; will retry", f.relative_path)
                continue
            tracker.forget(f.relative_path)
        return imported
