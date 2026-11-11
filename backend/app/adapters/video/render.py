"""ffmpeg argument and filter-graph builders for clip rendering (FR-RND-01..10).

Everything that builds a command returns an argument list (NFR-S4). Filter graphs are strings
handed to `-filter_complex`; every path that goes into one is escaped by `escape_filter_value`.
Auxiliary files (ASS subtitles, sendcmd script) are written into a work directory and ffmpeg
runs with that directory as its working directory, so the graph only holds bare file names.
"""

import contextlib
import subprocess
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

from app.adapters.video.ffmpeg import MediaToolError, run_ffmpeg_progress, run_ffprobe
from app.core.render_plan import OUTPUT_HEIGHT, OUTPUT_WIDTH, Layout, parse_loudnorm_json
from app.core.shots import parse_scene_cuts
from app.core.watermark import WatermarkOverlay, overlay_graph

# Sampled frames are 640x480 (4:3, stretched): twice the detector's 320x240 input so there are
# enough pixels around a mouth to measure talking. The detector halves them itself.
FACE_FRAME_W = 640
FACE_FRAME_H = 480
SCENE_FRAME_W = 320
SCENE_FRAME_H = 180
CAPTIONS_FILE = "captions.ass"
CROP_COMMANDS_FILE = "crop.cmd"
_BASE = ["ffmpeg", "-hide_banner", "-nostdin", "-y"]


def escape_filter_value(value: str) -> str:
    """Escape a value for use inside a filter option, two levels deep (ffmpeg-filters(1),
    "Notes on filtergraph escaping"): first the option level (`\\`, `'`, `:`), then the graph
    level (`\\`, `'`, `,`, `;`, `[`, `]`)."""
    level1 = "".join(f"\\{c}" if c in "\\':" else c for c in value)
    return "".join(f"\\{c}" if c in "\\',;[]" else c for c in level1)


def format_sendcmd(target: str, xs: Sequence[float], fps: float) -> str:
    """A sendcmd script moving crop filter `target` (name@id) to `xs[i]` at frame i. Only frames
    where the whole-pixel position changes get a line (crop positions are integers)."""
    lines: list[str] = []
    last: int | None = None
    for i, x in enumerate(xs):
        px = round(x)
        if px != last:
            lines.append(f"{i / fps:.4f} {target} x {px};")
            last = px
    return "\n".join(lines) + "\n"


def _ass_filter(fonts_dir: str | Path) -> str:
    return f"ass=filename={CAPTIONS_FILE}:fontsdir={escape_filter_value(str(fonts_dir))}"


def fit_blur_graph(fps: int) -> str:
    """Full frame, scaled to fit, centred over a blurred scale-to-fill copy (FR-RND-03).
    The blur runs on a 4x smaller copy and is scaled back up: cheap, and softer."""
    w, h = OUTPUT_WIDTH, OUTPUT_HEIGHT
    return (
        f"[0:v]fps={fps},split=2[bg0][fg0];"
        f"[bg0]scale={w // 4}:{h // 4}:force_original_aspect_ratio=increase,"
        f"crop={w // 4}:{h // 4},boxblur=luma_radius=12:luma_power=2,"
        f"scale={w}:{h},setsar=1[bg];"
        f"[fg0]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
        f"setsar=1[fg];"
        f"[bg][fg]overlay=(W-w)/2:(H-h)/2[comp]"
    )


def auto_crop_graph(fps: int, crop_w: int, crop_h: int, x0: int, moving: bool) -> str:
    """9:16 window of the full-height frame, moved by sendcmd commands over time."""
    send = f"sendcmd=f={CROP_COMMANDS_FILE}," if moving else ""
    return (
        f"[0:v]fps={fps},{send}crop@c=w={crop_w}:h={crop_h}:x={x0}:y=0,"
        f"scale={OUTPUT_WIDTH}:{OUTPUT_HEIGHT}:flags=bicubic,setsar=1[comp]"
    )


def split_graph(fps: int, crop_w: int, crop_h: int, xa: int, xb: int, moving: bool) -> str:
    """Two 9:8 panels, left speaker on top, right speaker below."""
    panel_h = OUTPUT_HEIGHT // 2
    send = f"sendcmd=f={CROP_COMMANDS_FILE}," if moving else ""
    return (
        f"[0:v]fps={fps},{send}split=2[a0][b0];"
        f"[a0]crop@a=w={crop_w}:h={crop_h}:x={xa}:y=0,"
        f"scale={OUTPUT_WIDTH}:{panel_h}:flags=bicubic,setsar=1[top];"
        f"[b0]crop@b=w={crop_w}:h={crop_h}:x={xb}:y=0,"
        f"scale={OUTPUT_WIDTH}:{panel_h}:flags=bicubic,setsar=1[bot];"
        f"[top][bot]vstack=inputs=2[comp]"
    )


def build_filter_complex(
    layout_graph: str,
    fonts_dir: str | Path,
    *,
    captions: bool = True,
    watermark: WatermarkOverlay | None = None,
) -> str:
    """Layout graph (ends in [comp]) followed by the burned-in captions, producing [v].
    With a watermark the captioned frame is [cap] and the watermark image (input 1) is laid
    over it last, so it sits above the captions and the headline (FR-CMP-05)."""
    ass = f"[comp]{_ass_filter(fonts_dir)}" if captions else "[comp]null"
    if watermark is None:
        return f"{layout_graph};{ass}[v]"
    return f"{layout_graph};{ass}[cap];{overlay_graph(watermark)}"


@dataclass(frozen=True)
class EncodeSettings:
    preset: str = "veryfast"
    crf: int = 21
    audio_bitrate: str = "160k"
    threads: int = 0


def loudnorm_filter(
    target_lufs: float,
    true_peak_db: float,
    measured: dict[str, float] | None = None,
) -> str:
    """EBU R128 normalisation (FR-RND-07). With a first-pass measurement the second pass is
    linear (gain only, no dynamics change); without one it falls back to single-pass."""
    base = f"loudnorm=I={target_lufs:g}:TP={true_peak_db:g}:LRA=11"
    if measured:
        base += (
            f":measured_I={measured['input_i']:.2f}:measured_TP={measured['input_tp']:.2f}"
            f":measured_LRA={measured['input_lra']:.2f}"
            f":measured_thresh={measured['input_thresh']:.2f}"
            f":offset={measured['target_offset']:.2f}:linear=true"
        )
    return base + ",aresample=48000"


def build_render_args(
    src: str | Path,
    dst: str | Path,
    *,
    start_s: float,
    duration_s: float,
    filter_complex: str,
    audio_filter: str | None,
    encode: EncodeSettings,
    watermark_path: str | Path | None = None,
) -> list[str]:
    """Cut + reframe + captions + encode in one pass. `-ss` before `-i` seeks to the previous
    keyframe and, because the output is re-encoded, decodes forward to the exact frame (FR-RND-01).
    `-f mp4` lets `dst` carry a temp name. A None `audio_filter` means the source has no audio.
    A `watermark_path` becomes input 1 (`[1:v]` in the graph, FR-CMP-05)."""
    args = [
        *_BASE,
        "-v",
        "error",
        "-ss",
        f"{start_s:.3f}",
        "-i",
        str(src),
    ]
    if watermark_path is not None:
        args += ["-i", str(watermark_path)]
    args += [
        "-t",
        f"{duration_s:.3f}",
        "-filter_complex",
        filter_complex,
        "-map",
        "[v]",
    ]
    if audio_filter is None:
        args += ["-an"]
    else:
        args += ["-map", "0:a:0", "-af", audio_filter]
    args += [
        "-c:v",
        "libx264",
        "-preset",
        encode.preset,
        "-crf",
        str(encode.crf),
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
    ]
    if encode.threads > 0:
        args += ["-threads", str(encode.threads)]
    if audio_filter is not None:
        args += ["-c:a", "aac", "-b:a", encode.audio_bitrate, "-ac", "2", "-ar", "48000"]
    args += ["-movflags", "+faststart", "-f", "mp4", "-progress", "pipe:1", "-nostats", str(dst)]
    return args


def build_loudnorm_measure_args(
    src: str | Path, *, start_s: float, duration_s: float, target_lufs: float, true_peak_db: float
) -> list[str]:
    """First loudnorm pass over the clip range: audio only, prints a JSON block on stderr."""
    return [
        *_BASE,
        "-v",
        "info",
        "-ss",
        f"{start_s:.3f}",
        "-i",
        str(src),
        "-t",
        f"{duration_s:.3f}",
        "-vn",
        "-map",
        "0:a:0",
        "-af",
        f"loudnorm=I={target_lufs:g}:TP={true_peak_db:g}:LRA=11:print_format=json",
        "-f",
        "null",
        "-",
    ]


def build_alpha_args(src: str | Path) -> list[str]:
    """The image's alpha channel as raw gray bytes on stdout (255 for an image without alpha)."""
    return [
        *_BASE,
        "-v",
        "error",
        "-i",
        str(src),
        "-frames:v",
        "1",
        "-vf",
        "format=rgba,alphaextract",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "gray",
        "-",
    ]


def read_image_alpha(src: str | Path, *, timeout: float = 60) -> tuple[bytes, int, int]:
    """(alpha bytes, width, height) of an image."""
    try:
        probe = run_ffprobe(src)
    except OSError as exc:
        raise MediaToolError("ffprobe cannot run on this worker") from exc
    stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), None)
    if stream is None or not stream.get("width") or not stream.get("height"):
        raise MediaToolError("the watermark file is not an image")
    width, height = int(stream["width"]), int(stream["height"])
    try:
        result = subprocess.run(  # noqa: S603
            build_alpha_args(src), capture_output=True, timeout=timeout, check=False
        )
    except OSError as exc:
        raise MediaToolError("ffmpeg cannot run on this worker") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError(f"ffmpeg timed out after {timeout:.0f}s") from exc
    if result.returncode != 0 or len(result.stdout) != width * height:
        raise MediaToolError("ffmpeg could not read the watermark image")
    return result.stdout, width, height


def build_thumbnail_args(src: str | Path, dst: str | Path, *, time_s: float) -> list[str]:
    """One JPEG frame of the finished clip, so it shows the burned-in hook and captions."""
    return [
        *_BASE,
        "-v",
        "error",
        "-ss",
        f"{time_s:.3f}",
        "-i",
        str(src),
        "-frames:v",
        "1",
        "-q:v",
        "3",
        "-f",
        "image2",
        "-vcodec",
        "mjpeg",
        str(dst),
    ]


def build_face_frames_args(
    src: str | Path, *, start_s: float, duration_s: float, sample_fps: float
) -> list[str]:
    """Sampled frames as raw RGB at 640x480 on stdout. The frame is stretched to 4:3 (no
    letterbox): the detector reports boxes normalised to its input, so they map straight back."""
    return [
        *_BASE,
        "-v",
        "error",
        "-ss",
        f"{start_s:.3f}",
        "-i",
        str(src),
        "-t",
        f"{duration_s:.3f}",
        "-an",
        "-vf",
        f"fps={sample_fps:g}:round=up:start_time=0,scale={FACE_FRAME_W}:{FACE_FRAME_H}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]


def build_scene_cut_args(
    src: str | Path, *, start_s: float, duration_s: float, threshold: float
) -> list[str]:
    """Camera-cut detection over the clip range: every frame whose scene score beats the
    threshold is printed by showinfo (stderr) with its exact `pts_time`, relative to the clip
    start. Frames are reduced to 320x180 first, so this costs little more than decoding."""
    return [
        *_BASE,
        "-v",
        "info",
        "-ss",
        f"{start_s:.3f}",
        "-i",
        str(src),
        "-t",
        f"{duration_s:.3f}",
        "-an",
        "-vf",
        f"scale={SCENE_FRAME_W}:{SCENE_FRAME_H},select='gt(scene,{threshold:g})',showinfo",
        "-f",
        "null",
        "-",
    ]


def detect_scene_cuts(
    src: str | Path,
    *,
    start_s: float,
    duration_s: float,
    threshold: float,
    timeout: float = 300,
) -> list[float]:
    """Cut times (seconds from the clip start) in the clip range."""
    args = build_scene_cut_args(src, start_s=start_s, duration_s=duration_s, threshold=threshold)
    try:
        result = subprocess.run(  # noqa: S603
            args, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        raise MediaToolError("ffmpeg is not installed on this worker") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError(f"ffmpeg timed out after {timeout:.0f}s") from exc
    if result.returncode != 0:
        detail = (result.stderr.strip().splitlines() or ["unknown error"])[-1]
        raise MediaToolError(f"ffmpeg could not scan for camera cuts: {detail}")
    return parse_scene_cuts(result.stderr)


def run_render(
    args: list[str],
    *,
    workdir: Path,
    duration_s: float,
    on_progress: Callable[[float], None] | None,
    timeout: float,
) -> None:
    detail = run_ffmpeg_progress(
        args, duration_s=duration_s, on_progress=on_progress, timeout=timeout, cwd=workdir
    )
    if detail is not None:
        raise MediaToolError(f"ffmpeg could not render the clip: {detail}")


def measure_loudness(
    src: str | Path,
    *,
    start_s: float,
    duration_s: float,
    target_lufs: float,
    true_peak_db: float,
    timeout: float = 600,
) -> dict[str, float] | None:
    """First loudnorm pass. None when the audio cannot be measured (silence); the caller then
    normalises in a single pass."""
    args = build_loudnorm_measure_args(
        src,
        start_s=start_s,
        duration_s=duration_s,
        target_lufs=target_lufs,
        true_peak_db=true_peak_db,
    )
    try:
        result = subprocess.run(  # noqa: S603
            args, capture_output=True, text=True, timeout=timeout, check=False
        )
    except FileNotFoundError as exc:
        raise MediaToolError("ffmpeg is not installed on this worker") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError(f"ffmpeg timed out after {timeout:.0f}s") from exc
    if result.returncode != 0:
        detail = (result.stderr.strip().splitlines() or ["unknown error"])[-1]
        raise MediaToolError(f"ffmpeg could not measure the loudness: {detail}")
    return parse_loudnorm_json(result.stderr)


def extract_thumbnail(
    src: str | Path, dst: str | Path, *, time_s: float, timeout: float = 120
) -> None:
    try:
        result = subprocess.run(  # noqa: S603
            build_thumbnail_args(src, dst, time_s=time_s),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError as exc:
        raise MediaToolError("ffmpeg is not installed on this worker") from exc
    except subprocess.TimeoutExpired as exc:
        raise MediaToolError(f"ffmpeg timed out after {timeout:.0f}s") from exc
    if result.returncode != 0 or not Path(dst).exists():
        detail = (result.stderr.strip().splitlines() or ["no frame was produced"])[-1]
        raise MediaToolError(f"ffmpeg could not make the thumbnail: {detail}")


def iter_face_frames(
    src: str | Path,
    *,
    start_s: float,
    duration_s: float,
    sample_fps: float,
    timeout: float = 600,
) -> Iterator[bytes]:
    """Yield raw RGB frames (640x480x3 bytes each), one per sample, in time order."""
    import time

    size = FACE_FRAME_W * FACE_FRAME_H * 3
    try:
        proc = subprocess.Popen(  # noqa: S603
            build_face_frames_args(
                src, start_s=start_s, duration_s=duration_s, sample_fps=sample_fps
            ),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    except OSError as exc:
        raise MediaToolError("ffmpeg is not installed on this worker") from exc
    assert proc.stdout is not None  # noqa: S101 - PIPE was requested above
    deadline = time.monotonic() + timeout
    try:
        while True:
            if time.monotonic() > deadline:
                raise MediaToolError(f"ffmpeg timed out after {timeout:.0f}s")
            data = proc.stdout.read(size)
            if len(data) < size:
                break
            yield data
    finally:
        with contextlib.suppress(OSError):
            proc.kill()
        proc.wait()
        proc.stdout.close()


__all__ = [
    "CAPTIONS_FILE",
    "CROP_COMMANDS_FILE",
    "EncodeSettings",
    "Layout",
    "auto_crop_graph",
    "build_filter_complex",
    "build_scene_cut_args",
    "detect_scene_cuts",
    "build_render_args",
    "escape_filter_value",
    "extract_thumbnail",
    "fit_blur_graph",
    "format_sendcmd",
    "iter_face_frames",
    "loudnorm_filter",
    "measure_loudness",
    "run_render",
    "split_graph",
]
