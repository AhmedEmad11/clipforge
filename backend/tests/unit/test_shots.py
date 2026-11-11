"""Camera cuts: parsing ffmpeg scene output and splitting a clip into shots (FR-RND-02)."""

from app.adapters.video import render as vr
from app.core import shots as sh

SHOWINFO = """\
[Parsed_showinfo_2 @ 0x1] config in time_base: 1/30000, frame_rate: 30000/1001
[Parsed_showinfo_2 @ 0x1] n:   0 pts: 228250 pts_time:7.60833 duration:  1001 fmt:yuv420p
[Parsed_showinfo_2 @ 0x1] n:   1 pts: 263285 pts_time:8.77617 duration:  1001 fmt:yuv420p
frame=    2 fps=0.0 q=-0.0 size=N/A time=00:00:08.80 bitrate=N/A speed=17.6x
"""

METADATA = """\
[Parsed_metadata_2 @ 0x1] frame:0    pts:228250  pts_time:7.608333
[Parsed_metadata_2 @ 0x1] lavfi.scene_score=0.484036
[Parsed_metadata_2 @ 0x1] frame:1    pts:263285  pts_time:8.776167
"""


def test_fr_rnd_02_parse_scene_cuts_from_showinfo() -> None:
    assert sh.parse_scene_cuts(SHOWINFO) == [7.6083, 8.7762]


def test_fr_rnd_02_parse_scene_cuts_from_metadata_print() -> None:
    assert sh.parse_scene_cuts(METADATA) == [7.6083, 8.7762]


def test_fr_rnd_02_parse_scene_cuts_ignores_noise_and_duplicates() -> None:
    assert sh.parse_scene_cuts("") == []
    assert sh.parse_scene_cuts("no timing here\nlavfi.scene_score=0.5") == []
    assert sh.parse_scene_cuts("pts_time:2.5\npts_time:1.0\npts_time:2.5") == [1.0, 2.5]


def test_fr_rnd_02_split_shots_covers_the_clip() -> None:
    shots = sh.split_shots([7.6, 8.8, 19.5], 34.0)
    assert [(s.start, s.end) for s in shots] == [(0.0, 7.6), (7.6, 8.8), (8.8, 19.5), (19.5, 34.0)]


def test_fr_rnd_02_split_shots_without_cuts_is_one_shot() -> None:
    assert [(s.start, s.end) for s in sh.split_shots([], 12.0)] == [(0.0, 12.0)]


def test_fr_rnd_02_split_shots_drops_flashes_and_edge_cuts() -> None:
    shots = sh.split_shots([0.1, 5.0, 5.2, 11.9, 40.0], 12.0, min_shot_s=0.4)
    assert [(s.start, s.end) for s in shots] == [(0.0, 5.0), (5.0, 12.0)]


def test_fr_rnd_02_shot_index_is_half_open() -> None:
    shots = sh.split_shots([5.0], 10.0)
    assert [sh.shot_index(shots, t) for t in (0.0, 4.99, 5.0, 9.9, 12.0)] == [0, 0, 1, 1, 1]


def test_fr_rnd_02_scene_args_scan_the_clip_range_with_a_threshold() -> None:
    args = vr.build_scene_cut_args("/m/o.mp4", start_s=5, duration_s=10, threshold=0.3)
    assert args[args.index("-ss") + 1] == "5.000" and args.index("-ss") < args.index("-i")
    assert "select='gt(scene,0.3)'" in args[args.index("-vf") + 1]
    assert "showinfo" in args[args.index("-vf") + 1]
    assert args[args.index("-f") + 1] == "null" and all(isinstance(a, str) for a in args)
