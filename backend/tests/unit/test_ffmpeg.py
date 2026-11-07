import subprocess

import pytest

from app.adapters.video import ffmpeg


def test_version_args_are_a_list() -> None:
    args = ffmpeg.build_version_args()
    assert isinstance(args, list)
    assert args[0] == "ffmpeg"


def test_version_parses_first_line(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(args: list[str], **kw: object) -> subprocess.CompletedProcess[str]:
        assert kw.get("shell") is None
        return subprocess.CompletedProcess(args, 0, stdout="ffmpeg version 7.1\nmore\n")

    monkeypatch.setattr(subprocess, "run", fake_run)
    assert ffmpeg.ffmpeg_version() == "ffmpeg version 7.1"


def test_version_none_when_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "run", boom)
    assert ffmpeg.ffmpeg_version() is None


def test_nfr_u2_ffprobe_error_hides_container_path(monkeypatch: pytest.MonkeyPatch) -> None:
    path = "/data/media/sources/abc/original.mp4"

    def fake_run(*_args: object, **_kwargs: object) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr=f"{path}: Invalid data found\n"
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    with pytest.raises(ffmpeg.MediaToolError) as excinfo:
        ffmpeg.run_ffprobe(path)
    assert str(excinfo.value) == "ffprobe could not read the file: Invalid data found"
