"""Inbox integration: FR-SRC-07..09 against real Postgres and Redis."""

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.config import get_settings
from app.db import get_engine
from app.models.source import Source
from app.pipeline.stages import get_registry
from app.services.inbox import InboxService, InboxTracker, ensure_inbox_layout
from tests.integration.helpers import make_client

pytestmark = pytest.mark.integration

OLD = 1_000_000_000.0  # an mtime far in the past: counts as settled for the API


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def inbox(app_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    root = tmp_path / "inbox"
    root.mkdir()
    monkeypatch.setenv("CLIPFORGE_INBOX_DIR", str(root))
    monkeypatch.setenv("CLIPFORGE_INBOX_STABLE_S", "10")
    from tests.conftest import clear_caches

    clear_caches()
    ensure_inbox_layout(root)
    return root


def put(root: Path, rel: str, data: bytes = b"video-bytes") -> Path:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    os.utime(path, (OLD, OLD))
    return path


def scan(tracker: InboxTracker, clock: Clock | None = None, advance: float = 0) -> int:
    if clock:
        clock.now += advance
    with Session(get_engine()) as session:
        svc = InboxService(session, get_settings(), get_storage(), get_registry())
        return svc.scan_once(tracker)


def sources() -> list[Source]:
    with Session(get_engine()) as session:
        return list(session.query(Source).order_by(Source.created_at))


def two_scans(tracker: InboxTracker, clock: Clock) -> int:
    scan(tracker, clock)
    return scan(tracker, clock, advance=11)


def test_layout_and_readme(inbox: Path) -> None:
    assert {p.name for p in inbox.iterdir()} == {"own", "campaign", "other", "README.txt"}
    readme = inbox / "README.txt"
    assert "ar/" in readme.read_text() and "English" in readme.read_text()
    readme.write_text("custom")
    ensure_inbox_layout(inbox)
    assert readme.read_text() == "custom"
    readme.write_text("ClipForge inbox\nold text without language folders")
    ensure_inbox_layout(inbox)  # our own stale README is refreshed (FR-SRC-10)
    assert "ar/" in readme.read_text()


@pytest.mark.parametrize(
    ("rel", "ptype", "note"),
    [
        ("own/a.mp4", "own_content", "Own content (inbox/own)"),
        ("campaign/Summer Cup/deep/b.mov", "campaign_or_creator_permission", "Summer Cup"),
        ("other/Bob licence/c.mkv", "other", "Bob licence"),
    ],
)
def test_fr_src_07_08_09_auto_import_moves_file(
    inbox: Path, rel: str, ptype: str, note: str
) -> None:
    src = put(inbox, rel, b"x" * 1234)
    inode = src.stat().st_ino
    clock = Clock()
    tracker = InboxTracker(clock=clock)
    assert two_scans(tracker, clock) == 1
    [source] = sources()
    assert (source.permission_type, source.permission_note) == (ptype, note)
    assert source.origin == "inbox"
    assert source.size_bytes == 1234
    assert source.original_filename == Path(rel).name
    assert not src.exists()
    assert src.parent.is_dir()  # folders are kept
    moved = get_storage().resolve(source.file_path or "")
    assert moved.read_bytes() == b"x" * 1234
    assert moved.stat().st_ino == inode  # renamed, not copied
    assert scan(tracker, clock, advance=11) == 0
    assert len(sources()) == 1


@pytest.mark.parametrize(
    ("rel", "language"),
    [
        ("own/ar/a.mp4", "ar"),
        ("own/a.mp4", "en"),
        ("campaign/Cup/AR/deep/b.mov", "ar"),
        ("other/Bob/en/c.mkv", "en"),
        ("other/Bob/c.mkv", "en"),
    ],
)
def test_fr_src_10_auto_import_stores_language(inbox: Path, rel: str, language: str) -> None:
    put(inbox, rel)
    clock = Clock()
    assert two_scans(InboxTracker(clock=clock), clock) == 1
    [source] = sources()
    assert source.language == language


def test_fr_src_10_default_language_setting_applies(
    inbox: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.conftest import clear_caches

    monkeypatch.setenv("CLIPFORGE_DEFAULT_LANGUAGE", "ar")
    clear_caches()
    put(inbox, "own/a.mp4")
    put(inbox, "own/en/b.mp4")
    clock = Clock()
    assert two_scans(InboxTracker(clock=clock), clock) == 2
    assert {s.original_filename: s.language for s in sources()} == {"a.mp4": "ar", "b.mp4": "en"}


def test_fr_src_10_manual_import_language(inbox: Path) -> None:
    put(inbox, "loose.mp4")
    put(inbox, "loose2.mp4")
    client = make_client()
    base = {"permission_type": "other", "permission_note": "ok"}
    arabic = client.post(
        "/api/inbox/import", json={**base, "relative_path": "loose.mp4", "language": "ar"}
    )
    default = client.post("/api/inbox/import", json={**base, "relative_path": "loose2.mp4"})
    assert arabic.json()["language"] == "ar"
    assert default.json()["language"] == "en"
    bad = client.post(
        "/api/inbox/import", json={**base, "relative_path": "loose2.mp4", "language": "fr"}
    )
    assert bad.status_code == 422


def test_fr_src_07_unstable_file_waits(inbox: Path) -> None:
    src = put(inbox, "own/a.mp4", b"1")
    clock = Clock()
    tracker = InboxTracker(clock=clock)
    assert scan(tracker, clock) == 0  # first sight
    assert scan(tracker, clock, advance=5) == 0  # not long enough
    src.write_bytes(b"12")  # still growing: clock restarts
    assert scan(tracker, clock, advance=6) == 0
    assert scan(tracker, clock, advance=6) == 0
    assert scan(tracker, clock, advance=5) == 1
    assert len(sources()) == 1


def test_ignored_and_unsupported_stay(inbox: Path) -> None:
    put(inbox, "own/.hidden.mp4")
    put(inbox, "own/a.mp4:Zone.Identifier")
    put(inbox, "own/a.mp4.part")
    put(inbox, "own/notes.txt")
    clock = Clock()
    tracker = InboxTracker(clock=clock)
    assert two_scans(tracker, clock) == 0
    assert sources() == []
    client = make_client()
    items = client.get("/api/inbox").json()["items"]
    assert [(i["relative_path"], i["status"]) for i in items] == [("own/notes.txt", "unsupported")]
    assert "Unsupported" in items[0]["reason"]


def test_vanished_file_is_handled(inbox: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = put(inbox, "own/a.mp4")
    clock = Clock()
    tracker = InboxTracker(clock=clock)
    scan(tracker, clock)
    real_stat = Path.stat

    def vanishing(self: Path, **kw: bool) -> os.stat_result:
        if self == src:
            src.unlink()
        return real_stat(self, **kw)

    monkeypatch.setattr(Path, "stat", vanishing)
    assert scan(tracker, clock, advance=11) == 0
    monkeypatch.undo()
    assert sources() == []


def test_failed_commit_moves_file_back(inbox: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    src = put(inbox, "own/a.mp4")
    monkeypatch.setattr(
        Session, "commit", lambda self: (_ for _ in ()).throw(IntegrityError("x", {}, Exception()))
    )
    clock = Clock()
    tracker = InboxTracker(clock=clock)
    scan(tracker, clock)
    assert scan(tracker, clock, advance=11) == 0
    monkeypatch.undo()
    assert src.exists()
    assert sources() == []
    media = Path(get_settings().media_dir) / "sources"
    assert not media.exists() or list(media.iterdir()) == []


def test_root_file_needs_permission_then_api_import(inbox: Path) -> None:
    src = put(inbox, "loose.mp4", b"abc")
    clock = Clock()
    tracker = InboxTracker(clock=clock)
    assert two_scans(tracker, clock) == 0
    client = make_client()
    body = client.get("/api/inbox").json()
    assert body["inbox_path_hint"]
    assert [(i["relative_path"], i["status"]) for i in body["items"]] == [
        ("loose.mp4", "needs_permission")
    ]
    res = client.post(
        "/api/inbox/import",
        json={
            "relative_path": "loose.mp4",
            "permission_type": "other",
            "permission_note": "  friend said ok  ",
        },
    )
    assert res.status_code == 201, res.text
    detail = res.json()
    assert detail["origin"] == "inbox"
    assert detail["permission_note"] == "friend said ok"
    assert [s["stage"] for s in detail["stages"]] == ["probe"]
    assert not src.exists()
    assert client.get("/api/inbox").json()["items"] == []
    gone = client.post(
        "/api/inbox/import",
        json={"relative_path": "loose.mp4", "permission_type": "other", "permission_note": "n"},
    )
    assert gone.status_code == 404


def test_recent_file_listed_as_waiting_and_not_importable(inbox: Path) -> None:
    (inbox / "new.mp4").write_bytes(b"1")
    client = make_client()
    [item] = client.get("/api/inbox").json()["items"]
    assert item["status"] == "waiting"
    res = client.post(
        "/api/inbox/import",
        json={"relative_path": "new.mp4", "permission_type": "own_content", "permission_note": "n"},
    )
    assert res.status_code == 409


@pytest.mark.parametrize(
    "bad", ["../escape.mp4", "/etc/passwd", "own/../../x.mp4", "", "link/x.mp4", "linkfile.mp4"]
)
def test_path_traversal_and_symlinks_rejected(inbox: Path, tmp_path: Path, bad: str) -> None:
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "x.mp4").write_bytes(b"secret")
    (inbox / "link").symlink_to(outside, target_is_directory=True)
    (inbox / "linkfile.mp4").symlink_to(outside / "x.mp4")
    client = make_client()
    res = client.post(
        "/api/inbox/import",
        json={"relative_path": bad, "permission_type": "own_content", "permission_note": "n"},
    )
    assert res.status_code in (404, 422)
    assert (outside / "x.mp4").exists()
    assert sources() == []


def test_import_rejects_unsupported_and_bad_permission(inbox: Path) -> None:
    put(inbox, "a.txt")
    put(inbox, "b.mp4")
    client = make_client()
    base = {"permission_type": "own_content", "permission_note": "n"}
    assert (
        client.post("/api/inbox/import", json={**base, "relative_path": "a.txt"}).status_code == 422
    )
    assert (
        client.post(
            "/api/inbox/import", json={**base, "relative_path": "b.mp4", "permission_note": " "}
        )
    ).status_code == 422
    assert (
        client.post(
            "/api/inbox/import", json={**base, "relative_path": "b.mp4", "permission_type": "x"}
        )
    ).status_code == 422


def test_delete_inbox_source_removes_file(inbox: Path) -> None:
    put(inbox, "own/a.mp4")
    clock = Clock()
    tracker = InboxTracker(clock=clock)
    two_scans(tracker, clock)
    [source] = sources()
    path = get_storage().resolve(source.file_path or "")
    assert path.exists()
    assert make_client().delete(f"/api/sources/{source.id}").status_code == 204
    assert not path.exists()


def test_migration_0005_backfills_language(database_url: str) -> None:
    backend = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    cfg.attributes["url"] = database_url
    engine = create_engine(database_url)

    def insert(language: str | None) -> None:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO sources (id, origin, permission_type, permission_note, status, "
                    "language, created_at, updated_at) "
                    "VALUES (:id, 'upload', 'other', 'n', 'ready', :lang, now(), now())"
                ),
                {"id": uuid.uuid4(), "lang": language},
            )

    command.upgrade(cfg, "head")
    command.downgrade(cfg, "0004")
    insert(None)
    insert("fr")
    insert("ar")
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT language FROM sources ORDER BY language")).scalars().all()
    assert sorted(rows) == ["ar", "en", "en"]
    with pytest.raises(IntegrityError):
        insert("fr")
    insert("en")
    engine.dispose()


def test_migration_0003_up_down(database_url: str) -> None:
    backend = Path(__file__).resolve().parents[2]
    cfg = Config(str(backend / "alembic.ini"))
    cfg.set_main_option("script_location", str(backend / "migrations"))
    cfg.attributes["url"] = database_url
    engine = create_engine(database_url)

    def insert(origin: str) -> None:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO sources (id, origin, permission_type, permission_note, status, "
                    "created_at, updated_at) VALUES (:id, :o, 'other', 'n', 'ready', now(), now())"
                ),
                {"id": uuid.uuid4(), "o": origin},
            )

    command.upgrade(cfg, "head")
    insert("inbox")
    command.downgrade(cfg, "0002")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT origin FROM sources")).scalar_one() == "upload"
    with pytest.raises(IntegrityError):
        insert("inbox")
    command.upgrade(cfg, "head")
    insert("inbox")
    engine.dispose()
