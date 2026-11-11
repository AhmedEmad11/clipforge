"""Pure campaign rules: FR-CMP-01, FR-CMP-02, FR-CMP-05, FR-CMP-08."""

import pytest

from app.core.campaigns import (
    CampaignError,
    WatermarkSettings,
    check_file_signature,
    clean_campaign_name,
    extract_text,
    rules_block,
    validate_campaign_link,
    validate_size,
)
from app.core.inbox import InboxKind, classify
from app.core.uploads import UploadError, validate_filename

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


def test_fr_cmp_01_link_accepts_http_and_https_only() -> None:
    assert validate_campaign_link(" https://example.com/brief?id=1 ") == (
        "https://example.com/brief?id=1"
    )
    for bad in ("ftp://example.com", "javascript:alert(1)", "https://u:p@example.com", "a b"):
        with pytest.raises(CampaignError):
            validate_campaign_link(bad)


def test_fr_cmp_01_name_is_cleaned_and_must_not_be_blank() -> None:
    assert clean_campaign_name("  Summer   Cup ") == "Summer Cup"
    with pytest.raises(CampaignError):
        clean_campaign_name("   ")


def test_fr_cmp_02_rule_file_types_reuse_the_upload_validator() -> None:
    from app.core.campaigns import RULE_FILE_EXTENSIONS

    assert validate_filename("C:\\docs\\Rules.PDF", RULE_FILE_EXTENSIONS) == ("Rules.PDF", ".pdf")
    with pytest.raises(UploadError):
        validate_filename("movie.mp4", RULE_FILE_EXTENSIONS)
    with pytest.raises(UploadError):
        validate_filename("tool.exe", RULE_FILE_EXTENSIONS)


def test_fr_cmp_02_size_limits() -> None:
    validate_size(20 * 1024 * 1024, 20 * 1024 * 1024, "file")
    with pytest.raises(CampaignError, match="20 MB"):
        validate_size(20 * 1024 * 1024 + 1, 20 * 1024 * 1024, "file")
    with pytest.raises(CampaignError):
        validate_size(0, 10, "file")


def test_fr_cmp_02_signature_must_match_extension() -> None:
    check_file_signature(".png", PNG)
    check_file_signature(".pdf", b"%PDF-1.7\n...")
    check_file_signature(".txt", "héllo".encode())
    check_file_signature(".webp", b"RIFF\x00\x00\x00\x00WEBPVP8 ")
    for ext, data in ((".png", b"MZ\x90\x00"), (".pdf", b"hello"), (".jpg", PNG)):
        with pytest.raises(CampaignError):
            check_file_signature(ext, data)


def test_fr_cmp_02_text_extraction_strips_bom_and_replaces_bad_bytes() -> None:
    assert extract_text(b"\xef\xbb\xbfNo swearing\r\nNo logos\n") == "No swearing\nNo logos"
    assert "\ufffd" in extract_text(b"bad \xff byte")


def test_fr_cmp_05_watermark_settings_validation() -> None:
    assert WatermarkSettings().validate() == WatermarkSettings("bottom_right", 20.0, 0.85, 40)
    for bad in (
        WatermarkSettings(position="middle"),
        WatermarkSettings(width_pct=0),
        WatermarkSettings(width_pct=101),
        WatermarkSettings(opacity=0),
        WatermarkSettings(opacity=1.5),
        WatermarkSettings(margin_px=-1),
    ):
        with pytest.raises(CampaignError):
            bad.validate()


def test_fr_cmp_08_rules_block_orders_and_trims_to_budget() -> None:
    block = rules_block("Cup", "Be nice.", [("a.txt", "File text"), ("b.md", "")], 1000)
    assert block.startswith('Campaign "Cup" rules:')
    assert block.index("Rules:") < block.index("File a.txt:")
    assert "b.md" not in block
    long = rules_block("Cup", "x" * 5000, [("a.txt", "second")], 300)
    assert len(long) < 380 and "[trimmed]" in long and "second" not in long
    assert "no written rules" in rules_block("Cup", None, [], 500)


def test_fr_cmp_04_inbox_campaign_folder_names_the_campaign() -> None:
    c = classify("campaign/Summer  Cup/en/a.mp4")
    assert (c.kind, c.campaign_name, c.permission_note) == (
        InboxKind.AUTO,
        "Summer Cup",
        "Summer  Cup",
    )
    assert classify("other/Bob/a.mp4").campaign_name is None
    assert classify("own/a.mp4").campaign_name is None
