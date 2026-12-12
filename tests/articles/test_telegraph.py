import json
import re
from typing import cast

import httpx
import pytest
from typer.testing import CliRunner

from reader.articles import cli as articles_cli
from reader.articles.telegraph import MAX_CONTENT_BYTES, Node, TelegraphClient, TelegraphError, to_nodes
from reader.core.cli import app as cli
from reader.core.config import Settings
from tests.support.recorder import Recorder

TOKEN = "telegraph-token"
CREATED: dict[str, object] = {"ok": True, "result": {"path": "abc-12-12", "url": "https://telegra.ph/abc-12-12"}}
EDITED: dict[str, object] = {"ok": True, "result": {"path": "abc-12-12", "url": "https://telegra.ph/abc-12-12"}}


def ok(payload: dict[str, object]) -> httpx.Response:
    return httpx.Response(200, json=payload)


def body(request: httpx.Request) -> dict[str, object]:
    return cast(dict[str, object], json.loads(request.content))


def size(nodes: list[Node]) -> int:
    return len(json.dumps(nodes, ensure_ascii=False).encode())


async def create(recorder: Recorder, title: str = "Заголовок", content: str = "Первый абзац\n\nВторой абзац") -> str:
    async with httpx.AsyncClient(transport=httpx.MockTransport(recorder)) as client:
        return await TelegraphClient(client, TOKEN, "Reader").create_page(title, content)


async def test_create_page_drafts_with_random_title_then_edits_in_real_content() -> None:
    recorder = Recorder(ok(CREATED), ok(EDITED))

    url = await create(recorder)

    draft, edit = recorder.requests
    assert url == "https://telegra.ph/abc-12-12"
    assert (draft.method, str(draft.url)) == ("POST", "https://api.telegra.ph/createPage")
    assert (edit.method, str(edit.url)) == ("POST", "https://api.telegra.ph/editPage/abc-12-12")
    draft_body, edit_body = body(draft), body(edit)
    assert re.fullmatch(r"[0-9a-f]{32}", cast(str, draft_body["title"]))
    assert draft_body == {
        "access_token": TOKEN,
        "title": draft_body["title"],
        "author_name": "Reader",
        "content": [{"tag": "p", "children": ["…"]}],
    }
    assert edit_body == {
        "access_token": TOKEN,
        "title": "Заголовок",
        "author_name": "Reader",
        "content": [{"tag": "p", "children": ["Первый абзац"]}, {"tag": "p", "children": ["Второй абзац"]}],
    }


async def test_each_page_gets_a_fresh_random_title() -> None:
    recorder = Recorder(ok(CREATED), ok(EDITED), ok(CREATED), ok(EDITED))

    _ = await create(recorder)
    _ = await create(recorder)

    assert body(recorder.requests[0])["title"] != body(recorder.requests[2])["title"]


@pytest.mark.parametrize(("title", "expected"), [("", "…"), ("t" * 300, "t" * 256)])
async def test_edit_title_is_never_empty_and_capped(title: str, expected: str) -> None:
    recorder = Recorder(ok(CREATED), ok(EDITED))

    _ = await create(recorder, title=title)

    assert body(recorder.requests[1])["title"] == expected


def test_nodes_skip_blank_lines_and_fall_back_to_placeholder() -> None:
    assert to_nodes("  a  \n\n \nb") == [{"tag": "p", "children": ["a"]}, {"tag": "p", "children": ["b"]}]
    assert to_nodes("") == [{"tag": "p", "children": ["…"]}]


def test_nodes_are_cut_to_the_telegraph_byte_limit() -> None:
    paragraph = "Ж" * 999
    nodes = to_nodes("\n".join([paragraph] * 200))

    assert size(nodes) <= MAX_CONTENT_BYTES
    assert size(nodes) > MAX_CONTENT_BYTES - 100
    assert all(node["children"][0] == paragraph for node in nodes[:-1])
    assert paragraph.startswith(nodes[-1]["children"][0])


def test_nodes_fill_exactly_up_to_the_limit() -> None:
    overhead = size([{"tag": "p", "children": [""]}])
    exact = "a" * (MAX_CONTENT_BYTES - overhead)

    assert to_nodes(exact) == [{"tag": "p", "children": [exact]}]
    assert to_nodes(exact + "b") == [{"tag": "p", "children": [exact]}]
    assert to_nodes(exact + "\nnext") == [{"tag": "p", "children": [exact]}]


def test_second_paragraph_counts_its_separator() -> None:
    first = "a" * 30_000
    second_budget = MAX_CONTENT_BYTES - size([{"tag": "p", "children": [first]}, {"tag": "p", "children": [""]}])
    second = "b" * (second_budget + 1)

    nodes = to_nodes(f"{first}\n{second}")

    assert nodes == [{"tag": "p", "children": [first]}, {"tag": "p", "children": [second[:-1]]}]
    assert size(nodes) == MAX_CONTENT_BYTES


def test_nodes_trim_a_single_oversized_paragraph_with_escapes() -> None:
    nodes = to_nodes('"' * 70_000)

    [node] = nodes
    assert size(nodes) <= MAX_CONTENT_BYTES
    assert size([{"tag": "p", "children": [node["children"][0] + '"']}]) > MAX_CONTENT_BYTES


@pytest.mark.parametrize(
    ("responses", "message"),
    [
        ([ok({"ok": False, "error": "ACCESS_TOKEN_INVALID"})], "telegraph createPage failed: ACCESS_TOKEN_INVALID"),
        ([ok({"ok": False, "error": "FLOOD_WAIT_7"})], "telegraph createPage failed: FLOOD_WAIT_7"),
        (
            [ok(CREATED), ok({"ok": False, "error": "FLOOD_WAIT_3"})],
            "telegraph editPage/abc-12-12 failed: FLOOD_WAIT_3",
        ),
        ([ok({"ok": True})], "telegraph createPage failed: None"),
        ([ok({"ok": "true", "result": {"path": "x"}})], "telegraph createPage failed: None"),
        ([ok({"ok": True, "result": {"url": "u"}})], "telegraph createPage returned no path: {'url': 'u'}"),
        ([ok(CREATED), ok({"ok": True, "result": {"path": "x"}})], "telegraph editPage returned no url: {'path': 'x'}"),
        ([httpx.Response(200, json=[1, 2])], "telegraph createPage returned [1, 2]"),
        ([httpx.Response(502, content=b"<html>bad gateway</html>")], "telegraph createPage failed: Expecting value"),
        ([httpx.ConnectError("refused")], "telegraph createPage failed: refused"),
    ],
)
async def test_telegraph_failures_raise_telegraph_error(
    responses: list[httpx.Response | Exception], message: str
) -> None:
    with pytest.raises(TelegraphError, match=f"^{re.escape(message)}"):
        _ = await create(Recorder(*responses, httpx.Response(500)))


def test_create_account_cli_prints_token_line(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = Recorder(ok({"ok": True, "result": {"short_name": "reader", "access_token": "new-token"}}))
    monkeypatch.setattr(articles_cli, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(recorder)))
    settings = settings.model_copy(update={"telegraph_author": "Neutral"})

    result = CliRunner().invoke(cli, ["telegraph", "create-account"], obj=settings)

    [request] = recorder.requests
    assert result.exit_code == 0
    assert result.stdout == "TELEGRAPH_TOKEN=new-token\n"
    assert str(request.url) == "https://api.telegra.ph/createAccount"
    assert body(request) == {"short_name": "reader", "author_name": "Neutral"}


@pytest.mark.parametrize(
    "response",
    [ok({"ok": False, "error": "FLOOD_WAIT_5"}), ok({"ok": True, "result": {"short_name": "reader"}})],
)
def test_create_account_cli_failure_exits_1(
    settings: Settings, monkeypatch: pytest.MonkeyPatch, response: httpx.Response
) -> None:
    recorder = Recorder(response)
    monkeypatch.setattr(articles_cli, "make_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(recorder)))

    result = CliRunner().invoke(cli, ["telegraph", "create-account"], obj=settings)

    assert result.exit_code == 1
    assert result.stdout == ""
    assert result.stderr.startswith("error: telegraph createAccount")


def test_make_client_builds_a_plain_httpx_client() -> None:
    client = articles_cli.make_client()

    assert isinstance(client, httpx.AsyncClient)
