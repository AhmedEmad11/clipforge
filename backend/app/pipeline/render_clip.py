"""Renders one clip version to files (FR-RND-01..10). No database here: a `RenderJob` goes in,
files and a `RenderOutput` come out, so the runner (app.pipeline.render) owns state and
atomicity. The face detector and ffmpeg are the only things with side effects."""

import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from app.adapters.face import FaceDetector, FaceDetectorUnavailable, create_face_detector
from app.adapters.video import render as vr
from app.adapters.video.ffmpeg import MediaToolError, run_ffprobe
from app.config import Settings
from app.core import captions as cap
from app.core import mouth
from app.core import reframe as rf
from app.core import shots as sh
from app.core import speaker as sp
from app.core.render_plan import (
    OUTPUT_HEIGHT,
    OUTPUT_WIDTH,
    Layout,
    default_thumbnail_time,
    output_fps,
    platform_warnings,
)
from app.core.watermark import WatermarkOverlay
from app.pipeline.errors import StageError

ASSETS_DIR = Path(__file__).resolve().parents[1] / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"

ProgressFn = Callable[[float], None]
DetectorFactory = Callable[[float, float], FaceDetector]

# Share of the progress bar per phase.
_FACE_SHARE = 0.10
_AUDIO_SHARE = 0.05


@dataclass(frozen=True)
class RenderJob:
    source_path: Path
    src_w: int
    src_h: int
    src_fps: float | None
    has_audio: bool
    start_s: float
    end_s: float
    layout: str
    caption_style: str
    hook_text: str | None
    caption_overrides: dict[str, Any] | None
    thumbnail_time_s: float | None
    words: Sequence[cap.CaptionWord]  # source timeline
    workdir: Path
    out_video: Path
    out_thumbnail: Path
    # Campaign watermark (FR-CMP-05): the image on disk, how to place it, and what the version
    # records (FR-CMP-07). None: no watermark.
    watermark_path: Path | None = None
    watermark: WatermarkOverlay | None = None
    watermark_snapshot: dict[str, Any] | None = None
    notes: tuple[dict[str, Any], ...] = ()  # extra notes for the version's warnings


@dataclass
class RenderOutput:
    width: int
    height: int
    fps: float
    duration_s: float
    layout_used: str
    warnings: list[dict[str, Any]] = field(default_factory=list)
    thumbnail_time_s: float = 0.0
    loudness_mode: str = "two-pass"


def sample_faces(
    detector: FaceDetector,
    src: Path,
    *,
    start_s: float,
    duration_s: float,
    sample_fps: float,
    on_progress: ProgressFn | None = None,
    cuts: Sequence[float] = (),
    with_activity: bool = False,
) -> list[rf.FaceSample]:
    """Detect faces on frames sampled at `sample_fps` over the clip range. With `with_activity`
    each face also gets its talking evidence versus the previous sample (zero for the first
    sample of a shot: `cuts` are the camera-cut times, clip-relative)."""
    total = max(1, math.ceil(duration_s * sample_fps))
    samples: list[rf.FaceSample] = []
    frames = vr.iter_face_frames(src, start_s=start_s, duration_s=duration_s, sample_fps=sample_fps)
    prev: bytes | None = None
    for i, frame in enumerate(frames):
        boxes = detector.detect(frame, vr.FACE_FRAME_W, vr.FACE_FRAME_H)
        t = i / sample_fps
        if with_activity and prev is not None and not _cut_between(cuts, t - 1 / sample_fps, t):
            boxes = [
                replace(
                    b,
                    activity=mouth.mouth_activity(
                        prev, frame, vr.FACE_FRAME_W, vr.FACE_FRAME_H, (b.x1, b.y1, b.x2, b.y2)
                    ),
                )
                for b in boxes
            ]
        prev = frame
        samples.append(rf.FaceSample(t, tuple(boxes)))
        if on_progress and i % 10 == 0:
            on_progress(min(1.0, (i + 1) / total))
    return samples


def _cut_between(cuts: Sequence[float], t0: float, t1: float, slack: float = 0.005) -> bool:
    """A cut that the sample at t1 shows but the sample at t0 does not (sampling holds the last
    frame at or before each tick)."""
    return any(t0 + slack < c <= t1 + slack for c in cuts)


def _crop_params(settings: Settings) -> rf.CropParams:
    return rf.CropParams(
        ema_tau_s=settings.crop_ema_tau_s,
        dead_zone=settings.crop_dead_zone,
        max_speed=settings.crop_max_speed,
        hold_s=settings.crop_hold_s,
    )


def _speaker_params(settings: Settings) -> sp.SpeakerParams:
    return sp.SpeakerParams(follow_active_speaker=settings.follow_active_speaker)


@dataclass
class _Plan:
    layout: str
    graph: str
    commands: str | None
    notes: list[dict[str, Any]]


def _note(kind: str, message: str) -> dict[str, Any]:
    return {"kind": kind, "message": message}


def plan_layout(
    job: RenderJob,
    settings: Settings,
    fps: int,
    make_detector: DetectorFactory,
    report: ProgressFn,
) -> _Plan:
    """Choose and build the layout graph. Anything that cannot work degrades to a safer layout
    with a note on the version (never a failed render)."""
    notes: list[dict[str, Any]] = []
    layout = job.layout
    duration = job.end_s - job.start_s
    narrow = job.src_w / job.src_h <= 9 / 16 + 0.01
    if layout != Layout.FIT_BLUR and narrow:
        notes.append(_note("layout", "The source is already vertical, so the whole frame is used."))
        layout = Layout.FIT_BLUR
    if layout == Layout.SPLIT and job.src_w / job.src_h < 1.25:
        notes.append(_note("layout", "Split needs a wide source; used auto crop instead."))
        layout = Layout.AUTO_CROP
    if layout == Layout.FIT_BLUR:
        return _Plan(layout, vr.fit_blur_graph(fps), None, notes)

    samples: list[rf.FaceSample] = []
    cuts: list[float] = []
    try:
        cuts = vr.detect_scene_cuts(
            job.source_path,
            start_s=job.start_s,
            duration_s=duration,
            threshold=settings.scene_cut_threshold,
        )
    except MediaToolError as exc:
        notes.append(_note("reframe", f"Camera cuts could not be detected ({exc})."))
    try:
        detector = make_detector(settings.face_min_confidence, settings.face_nms_iou)
        samples = sample_faces(
            detector,
            job.source_path,
            start_s=job.start_s,
            duration_s=duration,
            sample_fps=settings.face_sample_fps,
            on_progress=lambda f: report(f * _FACE_SHARE),
            cuts=cuts,
            with_activity=settings.follow_active_speaker,
        )
    except FaceDetectorUnavailable as exc:
        notes.append(
            _note("reframe", f"Face detection is unavailable ({exc}); used a centre crop.")
        )
    times = [s.t for s in samples] or [0.0]
    params = _crop_params(settings)

    if layout == Layout.SPLIT:
        tracks = rf.split_tracks(samples)
        if tracks is None:
            notes.append(
                _note("layout", "Split needs two people on screen; used auto crop instead.")
            )
            layout = Layout.AUTO_CROP
        else:
            return _split_plan(job, settings, fps, times, tracks, params, notes, cuts)
    return _auto_crop_plan(job, settings, fps, times, samples, params, notes, cuts)


def _auto_crop_plan(
    job: RenderJob,
    settings: Settings,
    fps: int,
    times: list[float],
    samples: list[rf.FaceSample],
    params: rf.CropParams,
    notes: list[dict[str, Any]],
    cuts: Sequence[float] = (),
) -> _Plan:
    crop_w = rf.crop_width(job.src_h, rf.PORTRAIT_ASPECT, job.src_w)
    crop_h = job.src_h - job.src_h % 2
    duration = job.end_s - job.start_s
    shots = sh.split_shots(cuts, duration)
    subject = sp.track_subject(
        samples,
        shots,
        crop_frac=crop_w / job.src_w,
        params=_speaker_params(settings),
    )
    track = subject.centres if samples else [None]
    if not any(c is not None for c in track):
        if samples:
            notes.append(_note("reframe", "No face found; used a centre crop."))
        track = [None] * len(times)
    xs = rf.plan_crop_x(
        times,
        track,
        duration_s=duration,
        fps=fps,
        src_w=job.src_w,
        crop_w=crop_w,
        params=params,
        breaks=_cut_breaks(shots, fps) + subject.breaks,
        pans=subject.pans,
    )
    moving = len({round(x) for x in xs}) > 1
    graph = vr.auto_crop_graph(fps, crop_w, crop_h, round(xs[0]), moving)
    commands = vr.format_sendcmd("crop@c", xs, fps) if moving else None
    return _Plan(Layout.AUTO_CROP, graph, commands, notes)


def _cut_breaks(shots: Sequence[sh.Shot], fps: float) -> list[float]:
    """Crop-reset times at camera cuts, half an output frame early so the frame that first
    shows the new shot (the nearest source frame) already has the new position."""
    return [s.start - 0.5 / fps for s in shots[1:]]


def _split_plan(
    job: RenderJob,
    settings: Settings,
    fps: int,
    times: list[float],
    tracks: tuple[list[float | None], list[float | None]],
    params: rf.CropParams,
    notes: list[dict[str, Any]],
    cuts: Sequence[float] = (),
) -> _Plan:
    crop_w = rf.crop_width(job.src_h, rf.SPLIT_PANEL_ASPECT, job.src_w)
    crop_h = job.src_h - job.src_h % 2
    duration = job.end_s - job.start_s
    breaks = _cut_breaks(sh.split_shots(cuts, duration), fps)
    xa = rf.plan_crop_x(
        times,
        tracks[0],
        duration_s=duration,
        fps=fps,
        src_w=job.src_w,
        crop_w=crop_w,
        params=params,
        breaks=breaks,
    )
    xb = rf.plan_crop_x(
        times,
        tracks[1],
        duration_s=duration,
        fps=fps,
        src_w=job.src_w,
        crop_w=crop_w,
        params=params,
        breaks=breaks,
    )
    moving = len({round(x) for x in xa}) > 1 or len({round(x) for x in xb}) > 1
    graph = vr.split_graph(fps, crop_w, crop_h, round(xa[0]), round(xb[0]), moving)
    commands = None
    if moving:
        # sendcmd needs its lines in time order across both targets.
        lines = (
            vr.format_sendcmd("crop@a", xa, fps).splitlines()
            + vr.format_sendcmd("crop@b", xb, fps).splitlines()
        )
        commands = "\n".join(sorted(lines, key=lambda s: float(s.split()[0]))) + "\n"
    return _Plan(Layout.SPLIT, graph, commands, notes)


def render_clip(
    job: RenderJob,
    settings: Settings,
    report: ProgressFn,
    make_detector: DetectorFactory = create_face_detector,
) -> RenderOutput:
    """Cut, reframe, caption, normalise and encode one version, then grab its thumbnail."""
    duration = job.end_s - job.start_s
    fps = output_fps(job.src_fps)
    job.workdir.mkdir(parents=True, exist_ok=True)
    try:
        plan = plan_layout(job, settings, fps, make_detector, report)
        preset = cap.PRESETS.get(job.caption_style)
        if preset is None:
            raise StageError(
                f"unknown caption style '{job.caption_style}'",
                "Re-cut the clip and pick one of the listed caption styles.",
                retryable=False,
            )
        words = cap.apply_overrides(
            cap.words_for_clip(job.words, job.start_s, job.end_s),
            cap.CaptionOverrides.from_json(job.caption_overrides),
        )
        ass = cap.build_ass(
            words,
            preset,
            duration_s=duration,
            hook_text=job.hook_text,
            hook_seconds=settings.hook_seconds,
        )
        (job.workdir / vr.CAPTIONS_FILE).write_text(ass, encoding="utf-8")
        if plan.commands is not None:
            (job.workdir / vr.CROP_COMMANDS_FILE).write_text(plan.commands, encoding="utf-8")

        audio_filter: str | None = None
        loudness_mode = "none"
        if job.has_audio:
            measured = vr.measure_loudness(
                job.source_path,
                start_s=job.start_s,
                duration_s=duration,
                target_lufs=settings.render_target_lufs,
                true_peak_db=settings.render_true_peak_db,
            )
            loudness_mode = "two-pass" if measured else "single-pass"
            audio_filter = vr.loudnorm_filter(
                settings.render_target_lufs, settings.render_true_peak_db, measured
            )
        report(_FACE_SHARE + _AUDIO_SHARE)

        use_watermark = job.watermark if job.watermark_path is not None else None
        graph = vr.build_filter_complex(plan.graph, FONTS_DIR, watermark=use_watermark)
        args = vr.build_render_args(
            job.source_path,
            job.out_video,
            start_s=job.start_s,
            duration_s=duration,
            filter_complex=graph,
            audio_filter=audio_filter,
            encode=vr.EncodeSettings(
                settings.render_preset,
                settings.render_crf,
                settings.render_audio_bitrate,
                settings.render_threads,
            ),
            watermark_path=job.watermark_path if use_watermark is not None else None,
        )
        base = _FACE_SHARE + _AUDIO_SHARE
        last = [0.0, 0.0]

        def encode_progress(fraction: float) -> None:
            now = time.monotonic()
            if fraction - last[0] >= 0.02 and now - last[1] >= 1.0:
                last[0], last[1] = fraction, now
                report(base + fraction * (0.97 - base))

        vr.run_render(
            args,
            workdir=job.workdir,
            duration_s=duration,
            on_progress=encode_progress,
            timeout=settings.render_timeout_s,
        )
        info = _probe_output(job.out_video)
        thumb_t = default_thumbnail_time(
            info["duration"],
            job.thumbnail_time_s
            if job.thumbnail_time_s is not None
            else settings.thumbnail_default_s,
        )
        vr.extract_thumbnail(job.out_video, job.out_thumbnail, time_s=thumb_t)
    except MediaToolError as exc:
        raise StageError(
            str(exc),
            "Retry the render. If it keeps failing, re-cut with the Fit with blur layout.",
        ) from exc
    warnings = plan.notes + platform_warnings(info["duration"], settings.platform_limits)
    return RenderOutput(
        width=OUTPUT_WIDTH,
        height=OUTPUT_HEIGHT,
        fps=float(fps),
        duration_s=info["duration"],
        layout_used=plan.layout,
        warnings=warnings,
        thumbnail_time_s=thumb_t,
        loudness_mode=loudness_mode,
    )


def _probe_output(path: Path) -> dict[str, float]:
    """Confirm the file is a readable video of the expected size before it is marked done."""
    data = run_ffprobe(path)
    video = next((s for s in data.get("streams", []) if s.get("codec_type") == "video"), None)
    duration = float(data.get("format", {}).get("duration") or 0)
    if video is None or duration <= 0:
        raise MediaToolError("the rendered file has no video")
    if (video.get("width"), video.get("height")) != (OUTPUT_WIDTH, OUTPUT_HEIGHT):
        raise MediaToolError(
            f"the rendered file is {video.get('width')}x{video.get('height')}, "
            f"expected {OUTPUT_WIDTH}x{OUTPUT_HEIGHT}"
        )
    return {"duration": round(duration, 3)}
