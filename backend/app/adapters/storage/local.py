"""Local-disk storage rooted at settings.media_dir."""

import contextlib
import errno
import logging
import os
import shutil
import tempfile
from pathlib import Path
from uuid import UUID

log = logging.getLogger(__name__)


class LocalStorage:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def source_dir(self, source_id: UUID) -> Path:
        return self.root / "sources" / str(source_id)

    def ensure_source_dir(self, source_id: UUID) -> Path:
        path = self.source_dir(source_id)
        path.mkdir(parents=True, exist_ok=True)
        return path

    def source_dir_exists(self, source_id: UUID) -> bool:
        return self.source_dir(source_id).is_dir()

    def clip_dir(self, source_id: UUID, clip_id: UUID) -> Path:
        """Renders of one clip: sources/{source}/clips/{clip}/v{n}.mp4 (ADR 0008)."""
        return self.source_dir(source_id) / "clips" / str(clip_id)

    def part_path(self, source_id: UUID) -> Path:
        return self.source_dir(source_id) / "upload.part"

    def original_path(self, source_id: UUID, ext: str) -> Path:
        return self.source_dir(source_id) / f"original{ext.lower()}"

    def relative(self, path: Path) -> str:
        return path.relative_to(self.root).as_posix()

    def resolve(self, relative_path: str) -> Path:
        path = (self.root / relative_path).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError("path escapes the media directory")
        return path

    def atomic_write_bytes(self, path: Path, data: bytes) -> None:
        """Write to a temp file in the same directory, fsync, then os.replace."""
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(data)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp_name, path)
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(tmp_name)
            raise

    def atomic_move(self, src: Path, dest: Path) -> None:
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(src, dest)

    def import_file(self, src: Path, dest: Path) -> None:
        """Move a file from outside the media dir into it (FR-SRC-09).

        os.rename when on the same filesystem; on EXDEV copy to a temp name beside dest, rename it
        into place, then delete the original (so dest never holds a partial file).
        """
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.rename(src, dest)
        except OSError as exc:
            if exc.errno != errno.EXDEV:
                raise
            log.warning("inbox and media are on different filesystems; copying %s", src.name)
            tmp = dest.with_name(f".{dest.name}.copy")
            try:
                shutil.copyfile(src, tmp)
                os.replace(tmp, dest)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(tmp)
                raise
            os.unlink(src)

    def delete_source(self, source_id: UUID) -> None:
        shutil.rmtree(self.source_dir(source_id), ignore_errors=True)

    def campaign_dir(self, campaign_id: UUID) -> Path:
        """Rules files and the watermark of a campaign: campaigns/{id}/ (FR-CMP-12)."""
        return self.root / "campaigns" / str(campaign_id)

    def delete_campaign(self, campaign_id: UUID) -> None:
        shutil.rmtree(self.campaign_dir(campaign_id), ignore_errors=True)

    def disk_usage(self, source_id: UUID) -> int:
        total = 0
        for dirpath, _dirs, files in os.walk(self.source_dir(source_id)):
            for name in files:
                with contextlib.suppress(OSError):
                    total += (Path(dirpath) / name).stat().st_size
        return total
