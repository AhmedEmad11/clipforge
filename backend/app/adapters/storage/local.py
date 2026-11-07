"""Local-disk storage rooted at settings.media_dir."""

import contextlib
import os
import shutil
import tempfile
from pathlib import Path
from uuid import UUID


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

    def delete_source(self, source_id: UUID) -> None:
        shutil.rmtree(self.source_dir(source_id), ignore_errors=True)

    def disk_usage(self, source_id: UUID) -> int:
        total = 0
        for dirpath, _dirs, files in os.walk(self.source_dir(source_id)):
            for name in files:
                with contextlib.suppress(OSError):
                    total += (Path(dirpath) / name).stat().st_size
        return total
