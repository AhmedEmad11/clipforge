"""Campaigns: CRUD, rules files, watermark, source linking and inbox auto-link
(FR-CMP-01, 02, 04, 05, 06, 12) against real Postgres."""

import json
import os
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.storage import get_storage
from app.config import get_settings
from app.db import get_engine
from app.models.campaign import Campaign
from app.models.source import Source
from app.pipeline.stages import get_registry
from app.services.inbox import InboxService, InboxTracker, ensure_inbox_layout
from tests.integration.helpers import make_client

pytestmark = pytest.mark.integration

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
RAW = {"content-type": "application/octet-stream"}


@pytest.fixture
def client(app_env: Path) -> TestClient:
    return make_client()


def make_campaign(client: TestClient, name: str = "Summer Cup", **extra: Any) -> dict[str, Any]:
    res = client.post("/api/campaigns", json={"name": name, **extra})
    assert res.status_code == 201, res.text
    body: dict[str, Any] = res.json()
    return body


def new_url_source(client: TestClient, **extra: Any) -> dict[str, Any]:
    body = {
        "url": "https://example.com/v.mp4",
        "permission_type": "campaign_or_creator_permission",
        **extra,
    }
    return body


def test_fr_cmp_01_crud_and_case_insensitive_unique_name(client: TestClient) -> None:
    c = make_campaign(
        client,
        link="https://clips.example.com/brief/1",
        deadline="2026-12-31",
        notes="n",
        rules_text="No swearing.",
    )
    assert c["status"] == "active" and c["checklist"]["banned_phrases"] == []
    assert client.post("/api/campaigns", json={"name": "summer CUP"}).status_code == 409
    other = make_campaign(client, "Winter")
    clash = client.patch(f"/api/campaigns/{other['id']}", json={"name": " SUMMER cup "})
    assert clash.status_code == 409 and "already exists" in clash.json()["detail"]
    patched = client.patch(
        f"/api/campaigns/{c['id']}",
        json={"status": "ended", "link": None, "rules_text": "New rules", "name": "Summer Cup 2"},
    )
    assert patched.status_code == 200
    body = patched.json()
    assert (body["status"], body["link"], body["rules_text"], body["name"]) == (
        "ended",
        None,
        "New rules",
        "Summer Cup 2",
    )
    listed = client.get("/api/campaigns").json()["items"]
    assert sorted(i["name"] for i in listed) == ["Summer Cup 2", "Winter"]
    assert (
        client.get("/api/campaigns", params={"status": "ended"}).json()["items"][0]["id"]
        == (c["id"])
    )
    assert client.get("/api/campaigns/00000000-0000-0000-0000-000000000000").status_code == 404


def test_fr_cmp_01_link_must_be_http_and_is_never_fetched(client: TestClient) -> None:
    res = client.post("/api/campaigns", json={"name": "X", "link": "ftp://example.com"})
    assert res.status_code == 422 and "http" in res.json()["detail"]
    res = client.post("/api/campaigns", json={"name": "Y", "link": "https://localhost:1/never"})
    assert res.status_code == 201  # stored only: nothing is fetched, so no network is needed


def test_fr_cmp_02_files_upload_list_download_delete(client: TestClient, app_env: Path) -> None:
    c = make_campaign(client)
    cid = c["id"]
    up = client.post(
        f"/api/campaigns/{cid}/files",
        params={"filename": "rules.md"},
        content=b"# Rules\nNo logos",
        headers=RAW,
    )
    assert up.status_code == 201, up.text
    f = up.json()
    assert (f["has_text"], f["content_type"], f["size_bytes"]) == (True, "text/markdown", 16)
    pdf = client.post(
        f"/api/campaigns/{cid}/files",
        params={"filename": "brief.pdf"},
        content=b"%PDF-1.4 body",
        headers=RAW,
    ).json()
    assert pdf["has_text"] is False  # PDFs are reference only (FR-CMP-02)
    # stored under the media folder (FR-CMP-12)
    stored = app_env / "campaigns" / cid / "files"
    assert len(list(stored.iterdir())) == 2
    detail = client.get(f"/api/campaigns/{cid}").json()
    assert detail["files"][0]["filename"] == "rules.md"
    dl = client.get(f.get("download_url"))
    assert dl.status_code == 200 and dl.content == b"# Rules\nNo logos"
    assert "attachment" in dl.headers["content-disposition"]
    assert client.delete(f"/api/campaigns/{cid}/files/{f['id']}").status_code == 204
    assert client.get(f["download_url"]).status_code == 404
    assert len(list(stored.iterdir())) == 1


@pytest.mark.parametrize(
    ("name", "data", "status"),
    [
        ("evil.exe", b"MZ", 422),
        ("fake.png", b"not a png", 422),
        ("empty.txt", b"", 422),
    ],
)
def test_fr_cmp_02_bad_files_are_refused(
    client: TestClient, name: str, data: bytes, status: int
) -> None:
    cid = make_campaign(client)["id"]
    res = client.post(
        f"/api/campaigns/{cid}/files", params={"filename": name}, content=data, headers=RAW
    )
    assert res.status_code == status and res.json()["detail"]


def test_fr_cmp_02_file_over_20_mb_is_refused(client: TestClient) -> None:
    cid = make_campaign(client)["id"]
    res = client.post(
        f"/api/campaigns/{cid}/files",
        params={"filename": "big.txt"},
        content=b"a" * (20 * 1024 * 1024 + 1),
        headers=RAW,
    )
    assert res.status_code == 413 and "20 MB" in res.json()["detail"]


def test_fr_cmp_05_watermark_upload_settings_delete(client: TestClient, app_env: Path) -> None:
    cid = make_campaign(client)["id"]
    res = client.put(
        f"/api/campaigns/{cid}/watermark",
        params={"filename": "logo.png"},
        content=PNG,
        headers=RAW,
    )
    assert res.status_code == 200, res.text
    wm = res.json()["watermark"]
    assert wm["present"] and wm["settings"] == {
        "position": "bottom_right",
        "width_pct": 20.0,
        "opacity": 0.85,
        "margin_px": 40,
    }
    assert (app_env / "campaigns" / cid / "watermark.png").read_bytes() == PNG
    img = client.get(wm["url"])
    assert img.status_code == 200 and img.headers["content-type"] == "image/png"
    upd = client.patch(
        f"/api/campaigns/{cid}/watermark", json={"position": "top_left", "width_pct": 30}
    )
    assert upd.json()["watermark"]["settings"]["position"] == "top_left"
    assert upd.json()["watermark"]["settings"]["opacity"] == 0.85
    bad = client.patch(f"/api/campaigns/{cid}/watermark", json={"opacity": 3})
    assert bad.status_code == 422
    big = client.put(
        f"/api/campaigns/{cid}/watermark",
        params={"filename": "big.png"},
        content=PNG + b"0" * (5 * 1024 * 1024),
        headers=RAW,
    )
    assert big.status_code == 413
    swapped = client.put(
        f"/api/campaigns/{cid}/watermark",
        params={"filename": "logo.webp"},
        content=b"RIFF\x00\x00\x00\x00WEBPVP8 xx",
        headers=RAW,
    )
    assert swapped.status_code == 200
    assert not (app_env / "campaigns" / cid / "watermark.png").exists()  # the old image is gone
    gone = client.delete(f"/api/campaigns/{cid}/watermark").json()
    assert gone["watermark"]["present"] is False and gone["has_watermark"] is False


def test_fr_cmp_01_delete_refused_while_videos_are_linked(
    client: TestClient, app_env: Path
) -> None:
    c = make_campaign(client)
    src = client.post("/api/sources", json=new_url_source(client, campaign_id=c["id"]))
    assert src.status_code == 201, src.text
    res = client.delete(f"/api/campaigns/{c['id']}")
    assert res.status_code == 409
    assert "Ended" in res.json()["detail"] and "1 video is linked" in res.json()["detail"]
    other = make_campaign(client, "Empty")
    assert client.delete(f"/api/campaigns/{other['id']}").status_code == 204
    assert client.get(f"/api/campaigns/{other['id']}").status_code == 404


def test_fr_cmp_04_source_links_to_campaign_and_note_defaults_to_its_name(
    client: TestClient,
) -> None:
    c = make_campaign(client, "Summer Cup")
    res = client.post("/api/sources", json=new_url_source(client, campaign_id=c["id"]))
    body = res.json()
    assert (body["campaign_id"], body["campaign_name"], body["watermark_mode"]) == (
        c["id"],
        "Summer Cup",
        "campaign",
    )
    assert body["permission_note"] == "Summer Cup"
    explicit = client.post(
        "/api/sources",
        json=new_url_source(client, campaign_id=c["id"], permission_note="Email from Sam"),
    ).json()
    assert explicit["permission_note"] == "Email from Sam"
    no_note = client.post("/api/sources", json=new_url_source(client))
    assert no_note.status_code == 422 and "permission note" in no_note.json()["detail"]
    missing = client.post(
        "/api/sources",
        json=new_url_source(client, campaign_id="00000000-0000-0000-0000-000000000000"),
    )
    assert missing.status_code == 422
    upload = client.post(
        "/api/sources/uploads",
        json={
            "filename": "a.mp4",
            "size_bytes": 10,
            "permission_type": "campaign_or_creator_permission",
            "campaign_id": c["id"],
        },
    )
    assert upload.status_code == 201, upload.text
    sources = {s["id"]: s for s in client.get("/api/sources").json()["items"]}
    assert sources[upload.json()["source_id"]]["campaign_name"] == "Summer Cup"
    assert client.get(f"/api/campaigns/{c['id']}").json()["source_count"] == 3


def test_fr_cmp_04_06_patch_source_campaign_and_watermark_override(
    client: TestClient, app_env: Path
) -> None:
    c = make_campaign(client)
    sid = client.post("/api/sources", json=new_url_source(client, permission_note="x")).json()["id"]
    patched = client.patch(
        f"/api/sources/{sid}",
        json={"campaign_id": c["id"], "watermark_mode": "none"},
    ).json()
    assert (patched["campaign_id"], patched["watermark_mode"]) == (c["id"], "none")
    mine = client.put(
        f"/api/sources/{sid}/watermark", params={"filename": "own.png"}, content=PNG, headers=RAW
    )
    assert mine.status_code == 200, mine.text
    wm = mine.json()["custom_watermark"]
    assert mine.json()["watermark_mode"] == "custom" and wm["present"]
    assert (app_env / "sources" / sid / "watermark.png").exists()
    assert client.get(wm["url"]).status_code == 200
    tuned = client.patch(
        f"/api/sources/{sid}", json={"watermark_settings": {"position": "top_center"}}
    ).json()
    assert tuned["custom_watermark"]["settings"]["position"] == "top_center"
    assert client.patch(f"/api/sources/{sid}", json={"watermark_mode": "bogus"}).status_code == 422
    cleared = client.patch(f"/api/sources/{sid}", json={"campaign_id": None}).json()
    assert cleared["campaign_id"] is None and cleared["campaign_name"] is None
    back = client.delete(f"/api/sources/{sid}/watermark").json()
    assert back["watermark_mode"] == "campaign" and not back["custom_watermark"]["present"]
    assert not (app_env / "sources" / sid / "watermark.png").exists()


def test_fr_cmp_04_inbox_campaign_folder_links_and_creates_campaign(
    client: TestClient, app_env: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    root = tmp_path / "inbox"
    root.mkdir()
    monkeypatch.setenv("CLIPFORGE_INBOX_DIR", str(root))
    monkeypatch.setenv("CLIPFORGE_INBOX_STABLE_S", "10")
    from tests.conftest import clear_caches

    clear_caches()
    ensure_inbox_layout(root)
    existing = make_campaign(client, "Summer Cup")
    for rel in ("campaign/summer cup/en/a.mp4", "campaign/Brand New/b.mp4", "own/c.mp4"):
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"video")
        os.utime(path, (1_000_000_000.0, 1_000_000_000.0))
    tracker = InboxTracker(clock=lambda: 1000.0)
    imported = 0
    with Session(get_engine()) as session:
        svc = InboxService(session, get_settings(), get_storage(), get_registry())
        svc.scan_once(tracker)
        tracker.clock = lambda: 1020.0
        imported = svc.scan_once(tracker)
    assert imported == 3
    with Session(get_engine()) as session:
        names = {c.name: c for c in session.scalars(select(Campaign))}
        assert set(names) == {"Summer Cup", "Brand New"}  # matched ignoring case, one new
        assert names["Summer Cup"].id.hex == existing["id"].replace("-", "")
        assert names["Brand New"].status == "active" and names["Brand New"].checklist == {}
        links = {s.original_filename: s.campaign_id for s in session.scalars(select(Source))}
        assert links["a.mp4"] == names["Summer Cup"].id
        assert links["b.mp4"] == names["Brand New"].id
        assert links["c.mp4"] is None


def test_fr_cmp_12_campaign_media_lives_under_the_media_folder(
    client: TestClient, app_env: Path
) -> None:
    cid = make_campaign(client)["id"]
    client.post(
        f"/api/campaigns/{cid}/files", params={"filename": "r.txt"}, content=b"x", headers=RAW
    )
    client.put(
        f"/api/campaigns/{cid}/watermark", params={"filename": "w.png"}, content=PNG, headers=RAW
    )
    files = sorted(
        p.relative_to(app_env).parts[:2] for p in (app_env / "campaigns").rglob("*") if p.is_file()
    )
    assert all(parts[0] == "campaigns" and parts[1] == cid for parts in files)
    assert client.delete(f"/api/campaigns/{cid}").status_code == 204
    assert not (app_env / "campaigns" / cid).exists()


class DraftLLM:
    def __init__(self, replies: list[str]) -> None:
        self.replies = replies
        self.prompts: list[str] = []
        self.unloaded = 0

    def list_models(self) -> list[str]:
        return ["fake"]

    def generate_structured(self, prompt: str, schema: dict[str, Any]) -> Any:
        from app.adapters.llm.base import GenerationResult

        self.prompts.append(prompt)
        assert "manual_checks" in schema["properties"]
        return GenerationResult(self.replies.pop(0), "fake-gemma", 0.1)

    def unload_all(self) -> list[str]:
        self.unloaded += 1
        return []


def run_draft(client: TestClient, cid: str) -> dict[str, Any]:
    from tests.integration.helpers import run_worker

    started = client.post(f"/api/campaigns/{cid}/checklist-draft")
    assert started.status_code == 202, started.text
    job_id = started.json()["job_id"]
    assert client.get(f"/api/campaigns/{cid}/checklist-draft/{job_id}").json()["status"] == (
        "queued"
    )
    run_worker()
    body: dict[str, Any] = client.get(f"/api/campaigns/{cid}/checklist-draft/{job_id}").json()
    return body


def test_fr_cmp_03_gemma_draft_is_returned_and_never_saved(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    llm = DraftLLM(
        [
            "garbage",  # invalid first, valid after the retry (FR-HLT-08)
            json.dumps(
                {
                    "min_s": 15,
                    "max_s": 45,
                    "watermark_required": True,
                    "captions_required": True,
                    "banned_phrases": ["gambling"],
                    "manual_checks": [{"id": "tag", "label": "Use #SummerCup"}],
                }
            ),
        ]
    )
    monkeypatch.setattr("app.pipeline.campaign_checklist.create_provider", lambda s: llm)
    c = make_campaign(client, rules_text="Clips 15 to 45 seconds. No gambling talk.")
    client.post(
        f"/api/campaigns/{c['id']}/files",
        params={"filename": "extra.txt"},
        content=b"Always use #SummerCup",
        headers=RAW,
    )
    client.post(
        f"/api/campaigns/{c['id']}/files",
        params={"filename": "brief.pdf"},
        content=b"%PDF-1.4 SECRETPDF",
        headers=RAW,
    )
    out = run_draft(client, c["id"])
    assert out["status"] == "done" and out["model"] == "fake-gemma"
    assert out["draft"]["max_s"] == 45 and out["draft"]["manual_checks"][0]["id"] == "tag"
    assert len(llm.prompts) == 2 and "rejected" in llm.prompts[1]
    assert "No gambling talk" in llm.prompts[0] and "#SummerCup" in llm.prompts[0]
    assert "SECRETPDF" not in llm.prompts[0]  # PDFs are not read (FR-CMP-02)
    assert llm.unloaded == 1
    saved = client.get(f"/api/campaigns/{c['id']}").json()["checklist"]
    assert saved["max_s"] is None and saved["banned_phrases"] == []  # not saved
    saved = client.patch(f"/api/campaigns/{c['id']}", json={"checklist": out["draft"]}).json()
    assert saved["checklist"]["banned_phrases"] == ["gambling"]


def test_fr_cmp_03_draft_failures_say_what_to_do(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    c = make_campaign(client)
    no_rules = client.post(f"/api/campaigns/{c['id']}/checklist-draft")
    assert no_rules.status_code == 422 and "Paste the rules" in no_rules.json()["detail"]
    client.patch(f"/api/campaigns/{c['id']}", json={"rules_text": "Be nice"})
    llm = DraftLLM(["bad", "bad", "bad"])
    monkeypatch.setattr("app.pipeline.campaign_checklist.create_provider", lambda s: llm)
    out = run_draft(client, c["id"])
    assert out["status"] == "failed" and "invalid output after 3 tries" in out["error"]
    assert (
        client.get(f"/api/campaigns/{c['id']}/checklist-draft/checklist-draft-x").status_code == 404
    )
