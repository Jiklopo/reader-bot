import json
from typing import cast

import httpx2
import pytest

from reader.articles.summarizer import SYSTEM_PROMPT, AnthropicSummarizer, SummarizeError
from reader.core.config import Settings
from tests.support.recorder import Recorder2

API_KEY = "sk-ant-test"
MODEL = "claude-haiku-5-5"


def message(*blocks: dict[str, object], stop_reason: str = "end_turn") -> httpx2.Response:
    return httpx2.Response(
        200,
        json={
            "id": "msg_test",
            "type": "message",
            "role": "assistant",
            "model": MODEL,
            "content": list(blocks),
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 10, "output_tokens": 5},
        },
    )


def text(value: str) -> dict[str, object]:
    return {"type": "text", "text": value}


def error(status: int, kind: str) -> httpx2.Response:
    return httpx2.Response(status, json={"type": "error", "error": {"type": kind, "message": kind}})


def summarizer(recorder: Recorder2, model: str = MODEL) -> AnthropicSummarizer:
    return AnthropicSummarizer(API_KEY, model, transport=httpx2.MockTransport(recorder), max_retries=0)


def body(request: httpx2.Request) -> dict[str, object]:
    return cast(dict[str, object], json.loads(request.content))


async def test_summarize_sends_article_with_low_effort_and_no_thinking() -> None:
    recorder = Recorder2(message(text("  Qwen4 вставляет иероглифы из-за параметра.  ")))
    client = summarizer(recorder)

    summary = await client.summarize("Текст статьи")
    await client.aclose()

    [request] = recorder.requests
    assert summary == "Qwen4 вставляет иероглифы из-за параметра."
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["authorization"] == f"Bearer {API_KEY}"
    assert request.extensions["timeout"] == {"connect": 60, "read": 60, "write": 60, "pool": 60}
    assert body(request) == {
        "model": MODEL,
        "max_tokens": 1024,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": "Текст статьи"}],
        "thinking": {"type": "disabled"},
        "output_config": {"effort": "low"},
    }
    assert client.client.is_closed()


@pytest.mark.parametrize(("env", "expected"), [("claude-test-model", "claude-test-model"), (None, MODEL)])
async def test_model_comes_from_settings_env(monkeypatch: pytest.MonkeyPatch, env: str | None, expected: str) -> None:
    if env is None:
        monkeypatch.delenv("ANTHROPIC_MODEL", raising=False)
    else:
        monkeypatch.setenv("ANTHROPIC_MODEL", env)
    settings = Settings(_env_file=None)  # pyright: ignore[reportCallIssue]
    recorder = Recorder2(message(text("ok")))

    _ = await summarizer(recorder, settings.anthropic_model).summarize("x")

    assert body(recorder.requests[0])["model"] == expected


def test_prompt_asks_for_article_language_terse_sentences_and_no_intros() -> None:
    assert "language of the article" in SYSTEM_PROMPT
    assert "one to three terse sentences" in SYSTEM_PROMPT
    assert "'В статье рассказывается'" in SYSTEM_PROMPT
    assert "summary only" in SYSTEM_PROMPT


async def test_text_blocks_are_joined_and_other_blocks_ignored() -> None:
    recorder = Recorder2(
        message(
            {"type": "thinking", "thinking": "hmm", "signature": "sig"},
            text("First."),
            text("  "),
            text("Second."),
        )
    )

    assert await summarizer(recorder).summarize("x") == "First.\nSecond."


@pytest.mark.parametrize(
    "response",
    [
        message(text("partial"), stop_reason="max_tokens"),
        message(text("I can't"), stop_reason="refusal"),
        message(),
        message(text("   ")),
        message({"type": "thinking", "thinking": "hmm", "signature": "sig"}),
    ],
)
async def test_unusable_responses_raise_summarize_error(response: httpx2.Response) -> None:
    with pytest.raises(SummarizeError):
        _ = await summarizer(Recorder2(response)).summarize("x")


@pytest.mark.parametrize(
    "response",
    [
        error(400, "invalid_request_error"),
        error(401, "authentication_error"),
        error(429, "rate_limit_error"),
        error(500, "api_error"),
        error(529, "overloaded_error"),
        httpx2.Response(200, headers={"content-type": "application/json"}, content=b"not json"),
        httpx2.ConnectError("refused"),
        httpx2.ReadTimeout("slow"),
    ],
)
async def test_sdk_errors_become_summarize_error(response: httpx2.Response | Exception) -> None:
    recorder = Recorder2(response)

    with pytest.raises(SummarizeError, match=r"^anthropic request failed"):
        _ = await summarizer(recorder).summarize("x")

    assert len(recorder.requests) == 1


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (message(text("partial"), stop_reason="max_tokens"), "summary stopped: max_tokens"),
        (message(text("no"), stop_reason="refusal"), "summary stopped: refusal"),
        (message(text(" ")), "summary has no text"),
    ],
)
async def test_unusable_response_messages(response: httpx2.Response, message: str) -> None:
    with pytest.raises(SummarizeError, match=f"^{message}$"):
        _ = await summarizer(Recorder2(response)).summarize("x")


async def test_production_defaults_retry_twice() -> None:
    client = AnthropicSummarizer(API_KEY, MODEL)

    assert client.client.max_retries == 2
    await client.aclose()
