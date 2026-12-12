import asyncio
import socket
from dataclasses import dataclass
from ipaddress import ip_address
from typing import Protocol, cast
from urllib.parse import urlsplit

import httpx

TIMEOUT_SECONDS = 15
MAX_REDIRECTS = 5
MAX_BYTES = 5 * 1024 * 1024
HTML_TYPE = "text/html"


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


class Fetcher:
    def __init__(self, client: httpx.AsyncClient, resolver: Resolver) -> None:
        self.client = client
        self.resolver = resolver

    async def fetch(self, url: str) -> Page:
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
        literal = _literal_ip(hostname)
        try:
            addresses = [literal] if literal else await self.resolver.resolve(hostname)
        except OSError as error:
            raise FetchError(f"cannot resolve {hostname}") from error
        if not addresses or not all(ip_address(address).is_global for address in addresses):
            raise FetchError("blocked")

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
