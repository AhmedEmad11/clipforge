"""Stream a ZIP of MP4s without building it in memory or on disk (FR-REV-08).

MP4 is already compressed, so entries are STORED. The zip is written to a sink that is not
seekable, which makes zipfile use data descriptors; the sink hands back what was written after
every chunk, so memory stays at one chunk.
"""

import zipfile
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import IO, cast

CHUNK = 1024 * 1024


class _Sink:
    def __init__(self) -> None:
        self._parts: list[bytes] = []
        self._pos = 0

    def write(self, data: bytes) -> int:
        self._parts.append(bytes(data))
        self._pos += len(data)
        return len(data)

    def tell(self) -> int:
        return self._pos

    def flush(self) -> None:
        return None

    def drain(self) -> bytes:
        data = b"".join(self._parts)
        self._parts.clear()
        return data


def stream_zip(items: Sequence[tuple[Path, str]]) -> Iterator[bytes]:
    """Yield the bytes of a ZIP holding each (path, archive name)."""
    sink = _Sink()
    with zipfile.ZipFile(
        cast(IO[bytes], sink), mode="w", compression=zipfile.ZIP_STORED, allowZip64=True
    ) as zf:
        for path, arcname in items:
            info = zipfile.ZipInfo.from_file(path, arcname)
            info.compress_type = zipfile.ZIP_STORED
            with path.open("rb") as src, zf.open(info, mode="w", force_zip64=True) as dest:
                while chunk := src.read(CHUNK):
                    dest.write(chunk)
                    if data := sink.drain():
                        yield data
            if data := sink.drain():
                yield data
    if data := sink.drain():
        yield data
