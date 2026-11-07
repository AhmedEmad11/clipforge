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


def test_fr_trn_01_extract_audio_args() -> None:
    args = ffmpeg.build_extract_audio_args("/m/original.mp4", "/m/audio.tmp.wav")
    assert all(isinstance(a, str) for a in args)
    assert args[0] == "ffmpeg"
    assert args[args.index("-ar") + 1] == "16000"
    assert args[args.index("-ac") + 1] == "1"
    assert args[args.index("-c:a") + 1] == "pcm_s16le"
    assert args[args.index("-f") + 1] == "wav"
    assert args[args.index("-i") + 1] == "/m/original.mp4"
    assert args[args.index("-map") + 1] == "0:a:0"
    assert "-vn" in args
    assert args[-1] == "/m/audio.tmp.wav"


def test_parse_progress_line() -> None:
    assert ffmpeg.parse_progress_line("out_time_us=5000000\n", 10) == 0.5
    assert ffmpeg.parse_progress_line("out_time_us=50000000\n", 10) == 1.0
    assert ffmpeg.parse_progress_line("out_time_us=N/A\n", 10) is None
    assert ffmpeg.parse_progress_line("progress=continue\n", 10) is None
    assert ffmpeg.parse_progress_line("out_time_us=5\n", None) is None


def test_extract_audio_reports_missing_ffmpeg(monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(*a: object, **k: object) -> None:
        raise FileNotFoundError

    monkeypatch.setattr(subprocess, "Popen", boom)
    with pytest.raises(ffmpeg.MediaToolError, match="not installed"):
        ffmpeg.run_extract_audio("a.mp4", "b.wav")
