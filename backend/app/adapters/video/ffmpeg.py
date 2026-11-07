"""Single wrapper around the ffmpeg CLI. Always argument lists, never shell strings."""

import subprocess


def build_version_args() -> list[str]:
    return ["ffmpeg", "-hide_banner", "-version"]


def ffmpeg_version() -> str | None:
    """Return the first line of `ffmpeg -version`, or None if ffmpeg is unavailable."""
    try:
        result = subprocess.run(  # noqa: S603
            build_version_args(), capture_output=True, text=True, timeout=10, check=True
        )
    except (OSError, subprocess.SubprocessError):
        return None
    lines = result.stdout.splitlines()
    return lines[0] if lines else None
