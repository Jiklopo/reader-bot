import asyncio
from collections.abc import Awaitable, Callable

DEFAULT_SUMMARY = "Короткое саммари."
PUBLIC_IP = "93.184.216.34"


class FakeSummarizer:
    def __init__(self, result: str = DEFAULT_SUMMARY) -> None:
        self.result = result
        self.error: Exception | None = None
        self.gate: asyncio.Event | None = None
        self.inputs: list[str] = []
        self.active = 0
        self.max_active = 0
        self.closed = False
        self._called = asyncio.Event()

    async def summarize(self, text: str) -> str:
        self.inputs.append(text)
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        self._called.set()
        try:
            if self.gate is not None:
                _ = await self.gate.wait()
            if self.error is not None:
                raise self.error
            return self.result
        finally:
            self.active -= 1

    async def wait_for_calls(self, count: int) -> None:
        while len(self.inputs) < count:
            self._called.clear()
            _ = await self._called.wait()

    async def aclose(self) -> None:
        self.closed = True


class FakeTelegraph:
    def __init__(self) -> None:
        self.pages: list[tuple[str, str]] = []
        self.error: Exception | None = None
        self.meanwhile: Callable[[], Awaitable[None]] | None = None

    async def create_page(self, title: str, content: str) -> str:
        if self.meanwhile is not None:
            await self.meanwhile()
        if self.error is not None:
            raise self.error
        self.pages.append((title, content))
        return f"https://telegra.ph/fake-{len(self.pages)}"


class FakeResolver:
    def __init__(self, hosts: dict[str, list[str]] | None = None) -> None:
        self.hosts = hosts or {}
        self.error: OSError | None = None
        self.lookups: list[str] = []

    async def resolve(self, host: str) -> list[str]:
        self.lookups.append(host)
        if self.error is not None:
            raise self.error
        return self.hosts.get(host, [PUBLIC_IP])
