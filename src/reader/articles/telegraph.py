import json
import secrets
from typing import Protocol, TypedDict, cast

import httpx

API_URL = "https://api.telegra.ph"
MAX_CONTENT_BYTES = 64_000
MAX_TITLE_CHARS = 256
PLACEHOLDER = "…"


class TelegraphError(Exception):
    pass


class Telegraph(Protocol):
    async def create_page(self, title: str, content: str) -> str: ...


class Node(TypedDict):
    tag: str
    children: list[str]


def _paragraph(text: str) -> Node:
    return {"tag": "p", "children": [text]}


def _size(node: Node) -> int:
    return len(json.dumps(node, ensure_ascii=False).encode())


def _fit(text: str, budget: int) -> str:
    low, high = 0, len(text)
    while low < high:
        middle = (low + high + 1) // 2
        if _size(_paragraph(text[:middle])) <= budget:
            low = middle
        else:
            high = middle - 1
    return text[:low]


def to_nodes(content: str) -> list[Node]:
    nodes: list[Node] = []
    used = len(b"[]")
    for line in content.splitlines():
        text = line.strip()
        if not text:
            continue
        separator = len(b", ") if nodes else 0
        node = _paragraph(text)
        if used + separator + _size(node) > MAX_CONTENT_BYTES:
            rest = _fit(text, MAX_CONTENT_BYTES - used - separator)
            if rest:
                nodes.append(_paragraph(rest))
            break
        nodes.append(node)
        used += separator + _size(node)
    return nodes or [_paragraph(PLACEHOLDER)]


async def call(client: httpx.AsyncClient, method: str, payload: dict[str, object]) -> dict[str, object]:
    try:
        response = await client.post(f"{API_URL}/{method}", json=payload)
        body = cast(object, response.json())
    except (httpx.HTTPError, ValueError) as error:
        raise TelegraphError(f"telegraph {method} failed: {error}") from error
    if not isinstance(body, dict):
        raise TelegraphError(f"telegraph {method} returned {body!r}")
    data = cast(dict[str, object], body)
    result = data.get("result")
    if data.get("ok") is not True or not isinstance(result, dict):
        raise TelegraphError(f"telegraph {method} failed: {data.get('error')}")
    return cast(dict[str, object], result)


class TelegraphClient:
    def __init__(self, client: httpx.AsyncClient, token: str, author: str) -> None:
        self.client = client
        self.token = token
        self.author = author

    async def create_page(self, title: str, content: str) -> str:
        draft = await call(
            self.client,
            "createPage",
            {
                "access_token": self.token,
                "title": secrets.token_hex(16),
                "author_name": self.author,
                "content": [_paragraph(PLACEHOLDER)],
            },
        )
        path = draft.get("path")
        if not isinstance(path, str):
            raise TelegraphError(f"telegraph createPage returned no path: {draft!r}")
        page = await call(
            self.client,
            f"editPage/{path}",
            {
                "access_token": self.token,
                "title": title[:MAX_TITLE_CHARS] or PLACEHOLDER,
                "author_name": self.author,
                "content": to_nodes(content),
            },
        )
        url = page.get("url")
        if not isinstance(url, str):
            raise TelegraphError(f"telegraph editPage returned no url: {page!r}")
        return url


async def create_account(client: httpx.AsyncClient, author: str) -> str:
    account = await call(client, "createAccount", {"short_name": "reader", "author_name": author})
    token = account.get("access_token")
    if not isinstance(token, str):
        raise TelegraphError("telegraph createAccount returned no token")
    return token
