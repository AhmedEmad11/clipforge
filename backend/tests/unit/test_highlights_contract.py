"""FR-HLT-07/08/09: candidate JSON contract, prompt templates, Ollama structured call."""

import json

import httpx
import pytest

from app.adapters.llm.base import LLMError
from app.adapters.llm.ollama import OllamaClient
from app.prompts import loader
from app.schemas.highlights import (
    CandidateOutputError,
    candidates_json_schema,
    parse_candidates,
)


def good(**over: object) -> dict[str, object]:
    base: dict[str, object] = {
        "start_word": 3,
        "end_word": 90,
        "title": "T",
        "hook": "H",
        "reason": "R",
        "hook_strength": 8,
        "self_contained": 7,
        "payoff": 6,
        "surprise": 5,
    }
    return {**base, **over}


def test_fr_hlt_08_committed_schema_matches_the_model() -> None:
    committed = json.loads(loader.SCHEMA_FILE.read_text(encoding="utf-8"))
    assert committed == candidates_json_schema(), (
        "candidates.schema.json is out of date; regenerate it from CandidateBatch"
    )
    assert loader.load_schema() == committed


def test_fr_hlt_08_valid_document() -> None:
    batch = parse_candidates(json.dumps({"candidates": [good()]}))
    assert batch.candidates[0].start_word == 3
    assert parse_candidates('{"candidates": []}').candidates == []


@pytest.mark.parametrize(
    ("text", "needle"),
    [
        ("", "empty"),
        ("not json", "Not valid JSON"),
        ("[]", "document"),
        ('{"candidates": [{}]}', "candidates[0].start_word"),
        (json.dumps({"candidates": [good(hook_strength=11)]}), "candidates[0].hook_strength"),
        (json.dumps({"candidates": [good(payoff=0)]}), "candidates[0].payoff"),
        (json.dumps({"candidates": [good(start_word=-1)]}), "candidates[0].start_word"),
        (json.dumps({"candidates": [good(title="x" * 201)]}), "candidates[0].title"),
        (json.dumps({"candidates": [good(extra=1)]}), "candidates[0].extra"),
        (json.dumps({"candidates": "x"}), "candidates"),
        (json.dumps({"candidates": [good()] * 51}), "candidates"),
    ],
)
def test_fr_hlt_08_invalid_documents_have_readable_errors(text: str, needle: str) -> None:
    with pytest.raises(CandidateOutputError) as info:
        parse_candidates(text)
    assert any(needle in line for line in info.value.errors), info.value.errors


def test_fr_hlt_11_import_tolerates_a_code_fence_but_gemma_output_does_not() -> None:
    fenced = "Here you go:\n```json\n" + json.dumps({"candidates": [good()]}) + "\n```"
    assert len(parse_candidates(fenced, allow_fences=True).candidates) == 1
    with pytest.raises(CandidateOutputError):
        parse_candidates(fenced)


def test_fr_hlt_07_window_prompt_renders_every_placeholder() -> None:
    text = loader.render_window_prompt(
        transcript="[0-4] 00:00 hello",
        first_word=0,
        last_word=4,
        start_s=0,
        end_s=65,
        min_s=20,
        max_s=60,
        max_candidates=5,
    )
    assert "{{" not in text
    assert "[0-4] 00:00 hello" in text
    assert "20 to 60 seconds" in text and "up to 5 passages" in text
    assert "00:00 to 01:05" in text and "words 0 to 4" in text
    assert loader.PROMPT_VERSION == "highlights-v2"
    # v2: the title is the on-screen subject headline; never end mid-sentence
    assert "SUBJECT of the clip" in text and "mid-sentence" in text


def test_fr_hlt_10_bundle_renders_schema_and_instructions() -> None:
    text = loader.render_claude_bundle(
        title="Talk",
        duration="10:00",
        transcript="[0-4] 00:00 hello",
        picks="- words 0-4",
        min_s=20,
        max_s=60,
        top_n=15,
        first_word=0,
        last_word=4,
    )
    assert "{{" not in text
    assert "best 15 passages" in text and loader.BUNDLE_VERSION in text
    assert '"hook_strength"' in text and "ONLY a JSON document" in text
    assert "[0-4] 00:00 hello" in text


def test_fr_hlt_07_render_rejects_missing_values() -> None:
    with pytest.raises(KeyError):
        loader.render("hi {{name}}", {})


def _client(**kw: object) -> OllamaClient:
    return OllamaClient("http://ollama:11434/", timeout=5, **kw)  # type: ignore[arg-type]


def test_fr_hlt_09_generate_payload_disables_thinking_and_sets_options() -> None:
    payload = _client(
        model="gemma4:12b", num_ctx=16384, temperature=0.2, keep_alive="5m"
    ).build_generate_payload("p", {"type": "object"})
    assert payload == {
        "model": "gemma4:12b",
        "prompt": "p",
        "stream": False,
        "think": False,
        "format": {"type": "object"},
        "options": {"num_ctx": 16384, "temperature": 0.2},
        "keep_alive": "5m",
    }
    assert _client(keep_alive="0").build_generate_payload("p", {})["keep_alive"] == 0


def test_fr_hlt_09_generate_structured_success(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_post(url: str, **kw: object) -> httpx.Response:
        assert url == "http://ollama:11434/api/generate"
        return httpx.Response(
            200,
            json={
                "model": "gemma4:12b",
                "response": '{"candidates": []}',
                "prompt_eval_count": 12,
                "eval_count": 5,
            },
            request=httpx.Request("POST", url),
        )

    monkeypatch.setattr(httpx, "post", fake_post)
    result = _client().generate_structured("p", {})
    assert (result.text, result.model, result.prompt_tokens, result.output_tokens) == (
        '{"candidates": []}',
        "gemma4:12b",
        12,
        5,
    )


@pytest.mark.parametrize(
    ("status", "retryable", "needle"),
    [(404, False, "ollama pull"), (400, False, "HTTP 400"), (500, True, "HTTP 500")],
)
def test_fr_hlt_09_generate_http_errors(
    monkeypatch: pytest.MonkeyPatch, status: int, retryable: bool, needle: str
) -> None:
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kw: httpx.Response(status, text="x", request=httpx.Request("POST", url)),
    )
    with pytest.raises(LLMError, match=needle) as info:
        _client().generate_structured("p", {})
    assert info.value.retryable is retryable


def test_fr_hlt_09_generate_network_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(url: str, **kw: object) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    def refused(url: str, **kw: object) -> httpx.Response:
        raise httpx.ConnectError("refused")

    monkeypatch.setattr(httpx, "post", timeout)
    with pytest.raises(LLMError, match="did not answer"):
        _client().generate_structured("p", {})
    monkeypatch.setattr(httpx, "post", refused)
    with pytest.raises(LLMError, match="not reachable"):
        _client().generate_structured("p", {})
    monkeypatch.setattr(
        httpx,
        "post",
        lambda url, **kw: httpx.Response(200, json={"nope": 1}, request=httpx.Request("POST", url)),
    )
    with pytest.raises(LLMError, match="unexpected"):
        _client().generate_structured("p", {})


def test_fr_cmp_08_campaign_prompts_are_v3_and_carry_rules_and_limits() -> None:
    rules = 'Campaign "Cup" rules:\n\nRules:\nNever mention casinos.'
    text = loader.render_window_prompt(
        transcript="[0-4] 00:00 hello",
        first_word=0,
        last_word=4,
        start_s=0,
        end_s=65,
        min_s=10,
        max_s=25,
        max_candidates=5,
        campaign_rules=rules,
        overrun_s=0.0,
    )
    assert "{{" not in text
    assert "Never mention casinos." in text and "clipping campaign" in text
    assert "runs 10 to 25 seconds" in text and "Aim for 16 to 21 seconds" in text
    assert "never be longer than 25 seconds" in text  # no overrun past the campaign maximum
    assert loader.PROMPT_VERSION_CAMPAIGN == "highlights-v3"
    with_overrun = loader.render_window_prompt(
        transcript="t", first_word=0, last_word=1, start_s=0, end_s=5, min_s=20, max_s=60,
        max_candidates=5, campaign_rules=rules, overrun_s=10.0,
    )  # fmt: skip
    assert "mid-sentence" in with_overrun
    bundle = loader.render_claude_bundle(
        title="Talk", duration="10:00", transcript="t", picks="-", min_s=10, max_s=25, top_n=15,
        first_word=0, last_word=4, campaign_rules=rules,
    )  # fmt: skip
    assert "{{" not in bundle and "Never mention casinos." in bundle
    assert "claude-bundle-v3" in bundle and "best 15 passages" in bundle


def test_fr_cmp_08_non_campaign_prompts_stay_on_v2() -> None:
    text = loader.render_window_prompt(
        transcript="t", first_word=0, last_word=1, start_s=0, end_s=5, min_s=20, max_s=60,
        max_candidates=5,
    )  # fmt: skip
    assert "campaign" not in text.lower() and loader.PROMPT_VERSION == "highlights-v2"
    assert loader.BUNDLE_VERSION == "claude-bundle-v2"
