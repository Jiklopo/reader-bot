import asyncio
import contextlib
import socket
from collections.abc import Iterable
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Protocol, cast, override
from urllib.parse import urlsplit

import httpcore
import httpx

TIMEOUT_SECONDS = 15
TOTAL_SECONDS = 30
MAX_REDIRECTS = 5
MAX_BYTES = 5 * 1024 * 1024
HTML_TYPE = "text/html"

type SocketOption = tuple[int, int, int] | tuple[int, int, bytes | bytearray] | tuple[int, int, None, int]


class FetchError(Exception):
    pass


class Resolver(Protocol):
    async def resolve(self, host: str) -> list[str]: ...


class SystemResolver:
    async def resolve(self, host: str) -> list[str]:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
        return [str(info[4][0]) for info in infos]


@dataclass(frozen=True)
class Page:
    url: str
    html: bytes


def _literal_ip(host: str) -> str | None:
    try:
        return str(ip_address(host))
    except ValueError:
        return None


async def public_addresses(resolver: Resolver, host: str) -> list[str]:
    literal = _literal_ip(host)
    try:
        addresses = [literal] if literal else await resolver.resolve(host)
    except OSError as error:
        raise FetchError(f"cannot resolve {host}") from error
    if not addresses or not all(ip_address(address).is_global for address in addresses):
        raise FetchError("blocked")
    return addresses


class PublicBackend(httpcore.AsyncNetworkBackend):
    def __init__(self, resolver: Resolver, backend: httpcore.AsyncNetworkBackend) -> None:
        self.resolver = resolver
        self.backend = backend

    @override
    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[SocketOption] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        *others, last = await public_addresses(self.resolver, host)
        for address in others:
            with contextlib.suppress(httpcore.ConnectError, httpcore.ConnectTimeout):
                return await self.backend.connect_tcp(address, port, timeout, local_address, socket_options)
        return await self.backend.connect_tcp(last, port, timeout, local_address, socket_options)

    @override
    async def sleep(self, seconds: float) -> None:
        await self.backend.sleep(seconds)


class PublicTransport(httpx.AsyncHTTPTransport):
    def __init__(self, resolver: Resolver, backend: httpcore.AsyncNetworkBackend) -> None:
        super().__init__()
        self._pool = httpcore.AsyncConnectionPool(network_backend=PublicBackend(resolver, backend))


def fetch_client(resolver: Resolver, backend: httpcore.AsyncNetworkBackend) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=PublicTransport(resolver, backend), trust_env=False)


class Fetcher:
    def __init__(self, client: httpx.AsyncClient, resolver: Resolver) -> None:
        self.client = client
        self.resolver = resolver

    async def fetch(self, url: str) -> Page:
        try:
            async with asyncio.timeout(TOTAL_SECONDS):
                return await self._follow(url)
        except TimeoutError as error:
            raise FetchError("timeout") from error

    async def _follow(self, url: str) -> Page:
        for _ in range(MAX_REDIRECTS + 1):
            await self._check_target(url)
            try:
                async with self.client.stream("GET", url, timeout=TIMEOUT_SECONDS, follow_redirects=False) as response:
                    if response.next_request is not None:
                        url = str(response.next_request.url)
                        continue
                    return Page(url=url, html=await self._read(response))
            except httpx.TimeoutException as error:
                raise FetchError("timeout") from error
            except httpx.HTTPError as error:
                raise FetchError(f"request failed: {error}") from error
        raise FetchError("too many redirects")

    async def _check_target(self, url: str) -> None:
        try:
            parts = urlsplit(url)
            hostname = parts.hostname
        except ValueError as error:
            raise FetchError(f"invalid url: {url}") from error
        if parts.scheme not in {"http", "https"} or not hostname:
            raise FetchError(f"unsupported url: {url}")
        _ = await public_addresses(self.resolver, hostname)

    async def _read(self, response: httpx.Response) -> bytes:
        if response.status_code != 200:
            raise FetchError(f"http {response.status_code}")
        content_type = cast(str, response.headers.get("content-type", ""))
        if content_type.partition(";")[0].strip().lower() != HTML_TYPE:
            raise FetchError("not html")
        body = bytearray()
        async for chunk in response.aiter_bytes():
            body += chunk
            if len(body) > MAX_BYTES:
                raise FetchError("too large")
        return bytes(body)
