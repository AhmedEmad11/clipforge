"""Who to frame (FR-RND-02): follow one person per shot, and the active speaker within it.

Pure decisions on face samples (boxes plus the mouth-activity number from `core/mouth.py`).
A shot is a stretch between two camera cuts. Within a shot, faces are tracked by position,
the first subject is the person talking most in the opening seconds (largest face when nobody
is), and the subject changes only when another face's smoothed activity clearly dominates for
a minimum time. Times are seconds relative to the clip start.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

from app.core.reframe import FaceBox, FaceSample
from app.core.shots import Shot, shot_index


@dataclass(frozen=True)
class SpeakerParams:
    follow_active_speaker: bool = True
    match_distance: float = 0.12  # max x distance (0..1) to call a face the same person
    smooth_s: float = 1.2  # activity smoothing window, mostly looking back
    initial_s: float = 1.5  # opening window that picks a shot's first subject
    activity_floor: float = 1.2  # smoothed grey-level change that counts as talking
    dominance: float = 1.6  # a challenger needs this many times the subject's activity
    min_switch_s: float = 1.2  # ... for at least this long
    cooldown_s: float = 1.5  # no second switch this soon after one (no ping-pong)
    lost_s: float = 1.0  # subject unseen this long: take the best visible face instead
    hard_cut_widths: float = 0.5  # switch further apart than this (crop widths) jumps
    speech_pad_s: float = 0.3  # activity counts this far outside a spoken word
    cut_ambiguity_s: float = 0.005  # float slack: a sample this close to a cut may show either shot


@dataclass
class SubjectPlan:
    centres: list[float | None]  # followed face x (0..1) per sample, None: not seen
    subjects: list[int | None]  # followed track id per sample (for traces and tests)
    breaks: list[float] = field(default_factory=list)  # hard jumps inside shots
    pans: list[float] = field(default_factory=list)  # fast pans inside shots


@dataclass
class _Track:
    tid: int
    last_cx: float
    last_t: float
    seen: dict[int, tuple[FaceBox, float]] = field(default_factory=dict)  # sample -> (box, act)


def speech_intervals(
    words: Sequence[tuple[float, float]], *, max_gap_s: float = 0.5
) -> list[tuple[float, float]]:
    """Merge word times into spoken stretches (gaps up to `max_gap_s` stay inside one)."""
    out: list[tuple[float, float]] = []
    for start, end in sorted(words):
        if out and start - out[-1][1] <= max_gap_s:
            out[-1] = (out[-1][0], max(out[-1][1], end))
        else:
            out.append((start, end))
    return out


def _speaking(t: float, spans: Sequence[tuple[float, float]], pad: float) -> bool:
    return any(a - pad <= t <= b + pad for a, b in spans)


def drop_samples_near_cuts(
    samples: Sequence[FaceSample], cuts: Sequence[float], ambiguity_s: float
) -> list[FaceSample]:
    """A sample whose frame may belong to either side of a cut loses its faces (sampling picks
    the frame nearest to the nominal time, so one within ambiguity_s of a cut is a coin toss)."""
    return [
        FaceSample(s.t, ()) if any(abs(s.t - c) <= ambiguity_s for c in cuts) and s.faces else s
        for s in samples
    ]


def _gate(sample: FaceSample, speech: Sequence[tuple[float, float]], pad: float) -> FaceSample:
    if _speaking(sample.t, speech, pad):
        return sample
    return FaceSample(sample.t, tuple(replace(f, activity=0.0) for f in sample.faces))


def _associate(
    indices: Sequence[int], samples: Sequence[FaceSample], params: SpeakerParams
) -> list[_Track]:
    tracks: list[_Track] = []
    for i in indices:
        t = samples[i].t
        faces = list(samples[i].faces)
        live = [tr for tr in tracks if t - tr.last_t <= params.lost_s]
        pairs = sorted(
            (abs(f.cx - tr.last_cx), fi, tr.tid)
            for fi, f in enumerate(faces)
            for tr in live
            if abs(f.cx - tr.last_cx) <= params.match_distance
        )
        used_faces: set[int] = set()
        used_tracks: set[int] = set()
        by_tid = {tr.tid: tr for tr in tracks}
        for _d, fi, tid in pairs:
            if fi in used_faces or tid in used_tracks:
                continue
            used_faces.add(fi)
            used_tracks.add(tid)
            tr = by_tid[tid]
            tr.seen[i] = (faces[fi], faces[fi].activity)
            tr.last_cx, tr.last_t = faces[fi].cx, t
        for fi, f in enumerate(faces):
            if fi not in used_faces:
                tr = _Track(len(tracks), f.cx, t)
                tr.seen[i] = (f, f.activity)
                tracks.append(tr)
    return tracks


def _smoothed(track: _Track, i: int, samples: Sequence[FaceSample], params: SpeakerParams) -> float:
    t = samples[i].t
    lo, hi = t - 0.75 * params.smooth_s, t + 0.25 * params.smooth_s
    vals = [act for j, (_b, act) in track.seen.items() if lo <= samples[j].t <= hi]
    return sum(vals) / len(vals) if vals else 0.0


def _largest(tracks: Sequence[_Track], i: int) -> _Track | None:
    here = [tr for tr in tracks if i in tr.seen]
    return max(here, key=lambda tr: tr.seen[i][0].area * tr.seen[i][0].score, default=None)


def _follow_shot(
    indices: list[int],
    samples: Sequence[FaceSample],
    shot: Shot,
    crop_frac: float,
    params: SpeakerParams,
    plan: SubjectPlan,
) -> None:
    tracks = _associate(indices, samples, params)
    if not tracks:
        return
    first_with_face = next((i for i in indices if any(i in tr.seen for tr in tracks)), None)
    if first_with_face is None:
        return

    # First subject: the most active face in the opening window, else the largest.
    window = [i for i in indices if samples[i].t < shot.start + params.initial_s]
    subject: _Track | None = None
    if params.follow_active_speaker:
        best, best_score = None, params.activity_floor
        for tr in tracks:
            acts = [tr.seen[i][1] for i in window if i in tr.seen]
            if len(acts) >= max(2, len(window) // 2):
                score = sum(acts) / len(acts)
                if score >= best_score:
                    best, best_score = tr, score
        subject = best
    fallback = _largest(tracks, first_with_face)
    if subject is None:
        subject = fallback
    if subject is None:  # pragma: no cover - first_with_face guarantees a track
        return

    last_switch_t = -math.inf
    cand: _Track | None = None
    cand_since = -1
    first_seen = min(subject.seen)
    last_seen_t = samples[first_seen].t
    last_cx = subject.seen[first_seen][0].cx
    pending: list[int] = []  # samples since the candidate started, may be relabelled
    for i in indices:
        t = samples[i].t
        if i in subject.seen:
            last_seen_t, last_cx = t, subject.seen[i][0].cx
        elif t - last_seen_t > params.lost_s:
            # The subject left: take the best visible face (a new person on screen).
            nxt = _largest(tracks, i)
            if nxt is not None:
                _mark_switch(plan, samples, indices, i, subject, nxt, last_cx, crop_frac, params)
                subject, cand, pending = nxt, None, []
                last_seen_t, last_cx = t, nxt.seen[i][0].cx
                last_switch_t = t
        if params.follow_active_speaker and i in subject.seen:
            mine = _smoothed(subject, i, samples, params)
            challenger, c_act = None, 0.0
            for tr in tracks:
                if tr is subject or i not in tr.seen:
                    continue
                act = _smoothed(tr, i, samples, params)
                if act > c_act:
                    challenger, c_act = tr, act
            wins = (
                challenger is not None
                and c_act >= params.activity_floor
                and c_act >= params.dominance * max(mine, 1e-6)
            )
            if wins and challenger is not None:
                if cand is not challenger:
                    cand, cand_since, pending = challenger, i, []
                pending.append(i)
                since_t = samples[cand_since].t
                if t - since_t >= params.min_switch_s - 1e-9 and (
                    t - last_switch_t >= params.cooldown_s
                ):
                    old_cx = (
                        subject.seen[cand_since][0].cx if cand_since in subject.seen else last_cx
                    )
                    _mark_switch(
                        plan,
                        samples,
                        indices,
                        cand_since,
                        subject,
                        challenger,
                        old_cx,
                        crop_frac,
                        params,
                    )
                    for j in pending:  # backdate: the crop moves when the talking began
                        plan.subjects[j] = challenger.tid
                        plan.centres[j] = challenger.seen[j][0].cx if j in challenger.seen else None
                    subject, cand, pending = challenger, None, []
                    last_switch_t = since_t
                    last_cx = subject.seen[i][0].cx
            else:
                cand, pending = None, []
        if i in subject.seen:
            plan.subjects[i] = subject.tid
            plan.centres[i] = subject.seen[i][0].cx


def _mark_switch(
    plan: SubjectPlan,
    samples: Sequence[FaceSample],
    indices: Sequence[int],
    at: int,
    old: _Track,
    new: _Track,
    old_cx: float,
    crop_frac: float,
    params: SpeakerParams,
) -> None:
    new_cx = new.seen[at][0].cx if at in new.seen else old_cx
    pos = indices.index(at)
    t = samples[at].t
    prev_t = samples[indices[pos - 1]].t if pos > 0 else t
    when = (prev_t + t) / 2 if pos > 0 else t
    if abs(new_cx - old_cx) > params.hard_cut_widths * crop_frac:
        plan.breaks.append(when)
    else:
        plan.pans.append(when)


def track_subject(
    samples: Sequence[FaceSample],
    shots: Sequence[Shot],
    *,
    crop_frac: float,
    params: SpeakerParams,
    speech: Sequence[tuple[float, float]] | None = None,
) -> SubjectPlan:
    """The followed face per sample. `crop_frac` is the crop width as a share of the frame
    width; `speech` are spoken stretches (clip-relative) or None to ignore speech."""
    cuts = [s.start for s in shots[1:]]
    work = drop_samples_near_cuts(samples, cuts, params.cut_ambiguity_s)
    if speech is not None:  # nobody talking: no activity, so no reason to switch
        work = [_gate(s, speech, params.speech_pad_s) for s in work]
    plan = SubjectPlan([None] * len(work), [None] * len(work))
    groups: dict[int, list[int]] = {}
    for i, s in enumerate(work):
        groups.setdefault(shot_index(shots, s.t), []).append(i)
    for k, indices in groups.items():
        _follow_shot(indices, work, shots[k], crop_frac, params, plan)
    return plan
