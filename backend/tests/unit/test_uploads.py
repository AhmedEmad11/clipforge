"""FR-SRC-01: upload validation, offsets and sizes."""

import pytest

from app.core.progress import ProgressThrottle
from app.core.uploads import (
    OffsetMismatchError,
    UploadError,
    check_chunk_start,
    max_chunk_length,
    validate_filename,
    validate_total_size,
)


@pytest.mark.parametrize(
    ("name", "expected"),
    [("a.mp4", ".mp4"), ("A.MOV", ".mov"), ("x.y.MKV", ".mkv"), ("d/e\\f.webm", ".webm")],
)
def test_valid_filenames(name: str, expected: str) -> None:
    assert validate_filename(name)[1] == expected


@pytest.mark.parametrize("name", ["a.exe", "noext", "", "   ", ".mp4x", "a.mp4.txt", "dir/"])
def test_invalid_filenames(name: str) -> None:
    with pytest.raises(UploadError):
        validate_filename(name)


def test_filename_strips_directories() -> None:
    assert validate_filename("../../etc/evil.mp4")[0] == "evil.mp4"


def test_total_size_limits() -> None:
    validate_total_size(1, 10)
    validate_total_size(10, 10)
    with pytest.raises(UploadError):
        validate_total_size(0, 10)
    with pytest.raises(UploadError):
        validate_total_size(11, 10)


def test_chunk_offset_rules() -> None:
    check_chunk_start(0, 0, 100)
    check_chunk_start(40, 40, 100)
    with pytest.raises(OffsetMismatchError) as info:
        check_chunk_start(40, 0, 100)
    assert info.value.received == 40
    with pytest.raises(OffsetMismatchError):
        check_chunk_start(40, 50, 100)
    with pytest.raises(UploadError, match="complete"):
        check_chunk_start(100, 100, 100)


def test_max_chunk_length() -> None:
    assert max_chunk_length(0, 100, 64) == 64
    assert max_chunk_length(90, 100, 64) == 10
    assert max_chunk_length(100, 100, 64) == 0


def test_progress_throttle() -> None:
    now = [0.0]
    throttle = ProgressThrottle(1.0, 0.01, clock=lambda: now[0])
    assert throttle.should_report(0.0)
    now[0] = 0.5
    assert not throttle.should_report(0.5)  # too soon
    now[0] = 1.5
    assert not throttle.should_report(0.001)  # under 1% change
    assert throttle.should_report(0.2)
    now[0] = 3.0
    assert throttle.should_report(9.0)  # clamped to 1.0
