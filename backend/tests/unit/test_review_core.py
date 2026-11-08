"""Pure review and log rules: file names, status changes, link validation, snapping
(FR-REV-02/07/09, FR-LOG-04/05, NFR-S3)."""

import io
import json
import zipfile
from pathlib import Path

import pytest

from app.core.review import (
    apply_status,
    output_filename,
    output_state,
    sanitize_filename,
    snap_selection_to_words,
    snap_word_range,
    status_after_link,
    title_from_text,
    validate_post_url,
    wants_output,
)
from app.prompts.loader import HOOKS_SCHEMA_FILE, render_hooks_prompt
from app.schemas.hooks import HookOutputError, hooks_json_schema, parse_hooks
from app.services.zipstream import stream_zip


class TestFilenames:
    def test_fr_rev_09_sanitize_removes_separators_and_control_chars(self) -> None:
        assert sanitize_filename('a/b\\c:d*e?"f<g>h|i\x00j') == "a b c d e f g h i j"

    def test_fr_rev_09_sanitize_keeps_arabic_and_collapses_spaces(self) -> None:
        assert sanitize_filename("  لماذا   تركت وظيفتي؟ ") == "لماذا تركت وظيفتي؟"

    @pytest.mark.parametrize("raw", ["", "   ", "...", "///"])
    def test_fr_rev_09_sanitize_falls_back_when_nothing_is_left(self, raw: str) -> None:
        assert sanitize_filename(raw, fallback="clip") == "clip"

    def test_fr_rev_09_sanitize_strips_dots_and_truncates(self) -> None:
        assert sanitize_filename("..hidden.") == "hidden"
        assert len(sanitize_filename("x" * 200, max_len=60)) == 60

    def test_fr_rev_09_sanitize_avoids_reserved_windows_names(self) -> None:
        assert sanitize_filename("CON") == "_CON"
        assert sanitize_filename("nul.txt") == "_nul.txt"

    def test_fr_rev_09_output_filename_is_numbered(self) -> None:
        assert output_filename(3, "Why I quit: a story") == "03-Why I quit a story.mp4"
        assert apply_status("rejected", "kept", "boring").reject_reason is None

    def test_fr_log_02_any_status_may_follow_any_other(self) -> None:
        for old in ("to_review", "kept", "rejected", "posted"):
            for new in ("to_review", "kept", "rejected", "posted"):
                assert apply_status(old, new, None).status == new
        assert not apply_status("kept", "kept", None).changed

    def test_fr_rev_09_only_kept_and_posted_have_an_output_file(self) -> None:
        assert [wants_output(s) for s in ("to_review", "kept", "rejected", "posted")] == [
            False,
            True,
            False,
            True,
        ]
        assert output_state("kept", None) == "pending"
        assert output_state("kept", "a/01-x.mp4") == "copied"
        assert output_state("rejected", "a/01-x.mp4") == "none"

    def test_fr_log_05_first_link_means_posted(self) -> None:
        assert status_after_link("rejected") == "posted"


class TestPostUrl:
    def test_fr_log_04_accepts_http_and_https(self) -> None:
        assert validate_post_url(" https://www.tiktok.com/@me/video/1 ") == (
            "https://www.tiktok.com/@me/video/1"
        )
        assert validate_post_url("http://example.com/x")

    @pytest.mark.parametrize(
        "url",
        [
            "javascript:alert(1)",
            "file:///etc/passwd",
            "ftp://example.com/x",
            "https://user:pw@example.com/x",
            "https://exa mple.com",
            "not a url",
            "",
            "https://" + "a" * 2100 + ".com",
        ],
    )
    def test_nfr_s3_rejects_bad_links(self, url: str) -> None:
        with pytest.raises(ValueError):  # noqa: PT011
            validate_post_url(url)


class TestSnapping:
    WORDS = [(i, i * 1.0 + 0.1, i * 1.0 + 0.8) for i in range(10)]

    def test_fr_rev_07_time_range_snaps_to_nearest_word_edges(self) -> None:
        snapped = snap_selection_to_words(self.WORDS, 2.4, 6.6)
        assert snapped is not None
        assert (snapped.start_word, snapped.end_word) == (2, 6)
        assert (snapped.start_s, snapped.end_s) == (2.1, 6.8)

    def test_fr_rev_07_end_never_precedes_start(self) -> None:
        snapped = snap_selection_to_words(self.WORDS, 5.0, 5.01)
        assert snapped is not None
        assert snapped.end_word >= snapped.start_word

    def test_fr_rev_07_no_words_gives_none(self) -> None:
        assert snap_selection_to_words([], 0, 5) is None

    def test_fr_rev_07_word_range_uses_word_times_and_swaps(self) -> None:
        snapped = snap_word_range(self.WORDS, 5, 2)
        assert snapped is not None
        assert (snapped.start_s, snapped.end_s) == (2.1, 5.8)
        assert snap_word_range(self.WORDS, 2, 99) is None

    def test_default_title_from_first_words(self) -> None:
        assert title_from_text("one two three") == "one two three"
        assert title_from_text("a b c d e f g h i j") == "a b c d e f g h..."
        assert title_from_text("") == "Manual clip"


class TestHooksContract:
    def test_fr_rev_05_schema_file_matches_model(self) -> None:
        assert json.loads(HOOKS_SCHEMA_FILE.read_text()) == hooks_json_schema()

    def test_fr_rev_05_parse_accepts_exactly_three_distinct_hooks(self) -> None:
        assert parse_hooks('{"hooks": ["a", " b ", "c"]}').hooks == ["a", "b", "c"]
        for bad in (
            '{"hooks": ["a", "b"]}',
            '{"hooks": ["a", "A", "c"]}',
            "nope",
            "",
            '{"hooks": ["", "b", "c"]}',
        ):
            with pytest.raises(HookOutputError):
                parse_hooks(bad)

    def test_fr_rev_05_prompt_is_filled(self) -> None:
        text = render_hooks_prompt(
            transcript="hello world",
            language="English",
            count=3,
            max_chars=150,
            current_hook="Old hook",
        )
        assert "hello world" in text
        assert "Old hook" in text
        assert "{{" not in text


class TestZipStream:
    def test_fr_rev_08_streams_a_valid_stored_zip(self, tmp_path: Path) -> None:
        a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
        a.write_bytes(b"A" * 3_000_000)  # more than one 1 MB chunk
        b.write_bytes(b"BB")
        chunks = list(stream_zip([(a, "01-a.mp4"), (b, "dir/02-b.mp4")]))
        assert len(chunks) > 2  # streamed, not one blob
        with zipfile.ZipFile(io.BytesIO(b"".join(chunks))) as zf:
            assert zf.testzip() is None
            assert zf.namelist() == ["01-a.mp4", "dir/02-b.mp4"]
            assert zf.read("01-a.mp4") == a.read_bytes()
            assert all(i.compress_type == zipfile.ZIP_STORED for i in zf.infolist())
