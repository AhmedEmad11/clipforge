import pytest

from app.core.enums import PERMISSION_NOTE_MAX_LENGTH, PermissionType, SourceLanguage
from app.core.inbox import (
    InboxKind,
    classify,
    clean_note,
    is_stable,
    validate_relative_path,
)

OWN = PermissionType.OWN_CONTENT
CAMP = PermissionType.CAMPAIGN_OR_CREATOR_PERMISSION
OTHER = PermissionType.OTHER


@pytest.mark.parametrize(
    ("path", "ptype", "note"),
    [
        ("own/a.mp4", OWN, "Own content (inbox/own)"),
        ("own/deep/er/a.MKV", OWN, "Own content (inbox/own)"),
        ("campaign/Summer Cup/a.mov", CAMP, "Summer Cup"),
        ("campaign/Summer Cup/x/y/a.webm", CAMP, "Summer Cup"),
        ("other/Licensed by Bob/a.mp4", OTHER, "Licensed by Bob"),
    ],
)
def test_fr_src_08_auto(path: str, ptype: PermissionType, note: str) -> None:
    c = classify(path)
    assert (c.kind, c.permission_type, c.permission_note) == (InboxKind.AUTO, ptype, note)


@pytest.mark.parametrize(
    "path",
    ["a.mp4", "campaign/a.mp4", "other/a.mp4", "misc/a.mp4", "misc/sub/a.mp4", "OWN2/a.mp4"],
)
def test_fr_src_08_needs_permission(path: str) -> None:
    assert classify(path).kind == InboxKind.NEEDS_PERMISSION


@pytest.mark.parametrize(
    "path",
    [
        ".hidden.mp4",
        "own/.a.mp4",
        ".trash/own/a.mp4",
        "own/a.mp4:Zone.Identifier",
        "own/a.mp4Zone.Identifier",
        "own/a.mp4.part",
        "own/a.mp4.crdownload",
        "own/a.mp4.tmp",
        "own/~$a.mp4",
        "own/a.mp4.download",
        "README.txt",
        "readme.TXT",
        "campaign/.cache/a.mp4",
    ],
)
def test_fr_src_07_ignored(path: str) -> None:
    assert classify(path).kind == InboxKind.IGNORED


@pytest.mark.parametrize("path", ["own/a.avi", "a.txt", "campaign/x/noext"])
def test_fr_src_09_unsupported_has_reason(path: str) -> None:
    c = classify(path)
    assert c.kind == InboxKind.UNSUPPORTED
    assert c.reason


def test_note_truncated_and_stripped() -> None:
    long = "x" * 900
    c = classify(f"campaign/{long}/a.mp4")
    assert c.permission_note is not None
    assert len(c.permission_note) == PERMISSION_NOTE_MAX_LENGTH
    assert clean_note("  hi  ") == "hi"


def test_blank_note_folder_needs_permission() -> None:
    assert classify("campaign/   /a.mp4").kind == InboxKind.NEEDS_PERMISSION


def test_stability() -> None:
    assert is_stable(None, (10, 1.0), None, 100.0, 10) == (False, 100.0)
    assert is_stable((10, 1.0), (11, 1.0), 100.0, 105.0, 10) == (False, 105.0)
    assert is_stable((10, 1.0), (10, 2.0), 100.0, 105.0, 10) == (False, 105.0)
    assert is_stable((10, 1.0), (10, 1.0), 100.0, 105.0, 10) == (False, 100.0)
    assert is_stable((10, 1.0), (10, 1.0), 100.0, 110.0, 10) == (True, 100.0)


@pytest.mark.parametrize(
    "bad", ["", "/etc/passwd", "../x.mp4", "own/../../x.mp4", "own//a.mp4", "a\x00.mp4", "./a.mp4"]
)
def test_path_validation_rejects(bad: str) -> None:
    with pytest.raises(ValueError, match="Invalid"):
        validate_relative_path(bad)


def test_path_validation_ok() -> None:
    assert validate_relative_path("own\\a.mp4") == "own/a.mp4"


AR = SourceLanguage.AR
EN = SourceLanguage.EN


@pytest.mark.parametrize(
    ("path", "ptype", "language"),
    [
        ("own/ar/a.mp4", OWN, AR),
        ("own/en/a.mp4", OWN, EN),
        ("own/AR/deep/a.mp4", OWN, AR),
        ("own/En/a.mp4", OWN, EN),
        ("campaign/Summer Cup/ar/a.mp4", CAMP, AR),
        ("campaign/Summer Cup/EN/x/a.mp4", CAMP, EN),
        ("other/Bob licence/Ar/a.mkv", OTHER, AR),
        ("own/a.mp4", OWN, None),  # no language folder: the caller applies default_language
        ("own/foo/a.mp4", OWN, None),  # other nested folders keep working
        ("own/foo/ar/a.mp4", OWN, None),  # language folder must come right after the root
        ("campaign/Summer Cup/a.mp4", CAMP, None),
        ("campaign/Summer Cup/foo/ar/a.mp4", CAMP, None),
        ("other/Bob/fr/a.mp4", OTHER, None),  # unsupported language folder is just a folder
        ("own/ar.mp4", OWN, None),  # a file named ar is not a folder
    ],
)
def test_fr_src_10_language_folder(
    path: str, ptype: PermissionType, language: SourceLanguage | None
) -> None:
    c = classify(path)
    assert (c.kind, c.permission_type, c.language) == (InboxKind.AUTO, ptype, language)


@pytest.mark.parametrize("path", ["ar/a.mp4", "en/a.mp4", "loose/ar/a.mp4", "campaign/a.mp4"])
def test_fr_src_10_needs_permission_has_no_language(path: str) -> None:
    c = classify(path)
    assert (c.kind, c.language) == (InboxKind.NEEDS_PERMISSION, None)
