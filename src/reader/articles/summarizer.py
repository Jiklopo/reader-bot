from typing import Protocol

import anthropic
import httpx2
from anthropic.types import TextBlock

MAX_TOKENS = 1024
TIMEOUT_SECONDS = 60
SYSTEM_PROMPT = (
    "Summarize the article the user sends. "
    "Write the summary in the language of the article: Russian for a Russian article, English for an English one. "
    "Write one to three terse sentences about its substance. "
    "Start with the point itself, never with an intro such as "
    "'В статье рассказывается', 'Автор пишет' "  # noqa: RUF001
    "or 'This article describes'. "
    "Reply with the summary only."
)


class SummarizeError(Exception):
    pass


class Summarizer(Protocol):
    async def summarize(self, text: str) -> str: ...

    async def aclose(self) -> None: ...


class AnthropicSummarizer:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        max_retries: int = 2,
    ) -> None:
        http_client = (
            anthropic.DefaultAsyncHttpxClient()
            if transport is None
            else anthropic.DefaultAsyncHttpxClient(transport=transport)
        )
        self.model = model
        self.client = anthropic.AsyncAnthropic(
            api_key=api_key, http_client=http_client, max_retries=max_retries, timeout=TIMEOUT_SECONDS
        )

    async def summarize(self, text: str) -> str:
        try:
            message = await self.client.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                messages=[{"role": "user", "content": text}],
                thinking={"type": "disabled"},
                output_config={"effort": "low"},
            )
        except (anthropic.AnthropicError, ValueError) as error:
            raise SummarizeError(f"anthropic request failed: {error}") from error
        if message.stop_reason in {"refusal", "max_tokens"}:
            raise SummarizeError(f"summary stopped: {message.stop_reason}")
        texts = [block.text.strip() for block in message.content if isinstance(block, TextBlock)]
        summary = "\n".join(text for text in texts if text)
        if not summary:
            raise SummarizeError("summary has no text")
        return summary

    async def aclose(self) -> None:
        await self.client.close()
