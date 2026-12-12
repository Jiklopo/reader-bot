import re
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest

from reader.articles.extractor import ExtractError, extract
from reader.articles.fetcher import MAX_BYTES, Fetcher, FetchError, SystemResolver
from tests.support.fakes import FakeResolver
from tests.support.recorder import Recorder

FIXTURES = Path(__file__).parent / "fixtures"
HABR_RU = FIXTURES / "habr_ru_1119024.html"
HABR_EN = FIXTURES / "habr_en_1102926.html"
URL = "https://habr.com/ru/articles/1119024/"
HTML = {"content-type": "text/html; charset=utf-8"}


def html(body: bytes, status: int = 200, headers: dict[str, str] | None = None) -> httpx.Response:
    return httpx.Response(status, headers=headers or HTML, content=body)


def redirect(location: str, status: int = 302) -> httpx.Response:
    return httpx.Response(status, headers={"location": location})


@pytest.fixture
async def client(http_recorder: Recorder) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=httpx.MockTransport(http_recorder)) as client:
        yield client


def fetcher(client: httpx.AsyncClient, resolver: FakeResolver | None = None) -> Fetcher:
    return Fetcher(client, resolver or FakeResolver())


async def test_fetches_habr_page_and_extracts_title_and_text(
    client: httpx.AsyncClient, http_recorder: Recorder
) -> None:
    http_recorder.responses = [html(HABR_RU.read_bytes())]

    page = await fetcher(client).fetch(URL)
    extracted = extract(page.html, page.url)

    [request] = http_recorder.requests
    assert (request.method, str(request.url)) == ("GET", URL)
    assert request.extensions["timeout"] == {"connect": 15, "read": 15, "write": 15, "pool": 15}
    assert page.html == HABR_RU.read_bytes()
    assert extracted.title == "Qwen4 вставляет иероглифы в русский текст. Нашёл причину и убрал одним параметром"
    assert extracted.text.startswith("Китайские слова в ответах Qwen4 мы заметили")
    assert len(extracted.text.split()) > 800
    assert "Хабр" not in extracted.title


def test_extracts_english_habr_article() -> None:
    extracted = extract(HABR_EN.read_bytes(), "https://habr.com/en/articles/1102926/")

    assert extracted.title == "How AI Detectors Are Killing Higher Education"
    assert extracted.text.startswith("Students increasingly use LLMs to write essays")


@pytest.mark.parametrize("body", [b"", b"<html><body></body></html>", b"<html><head><title>T</title></head></html>"])
def test_extract_without_article_text_fails(body: bytes) -> None:
    with pytest.raises(ExtractError, match=f"^no article text at {re.escape(URL)}$"):
        _ = extract(body, URL)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (html(b"<html></html>", status=404), "http 404"),
        (html(b"<html></html>", status=500), "http 500"),
        (html(b"%PDF", headers={"content-type": "application/pdf"}), "not html"),
        (html(b"{}", headers={"content-type": "application/json"}), "not html"),
        (httpx.Response(200, content=b"<html></html>"), "not html"),
        (html(b"x" * (MAX_BYTES + 1)), "too large"),
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.ConnectTimeout("slow"), "timeout"),
        (httpx.ConnectError("refused"), "request failed: refused"),
    ],
)
async def test_fetch_failures(
    client: httpx.AsyncClient, http_recorder: Recorder, response: httpx.Response | Exception, message: str
) -> None:
    http_recorder.responses = [response]

    with pytest.raises(FetchError, match=f"^{re.escape(message)}$"):
        _ = await fetcher(client).fetch(URL)


async def test_fetch_accepts_html_up_to_the_size_cap(client: httpx.AsyncClient, http_recorder: Recorder) -> None:
    body = b"x" * MAX_BYTES
    http_recorder.responses = [html(body, headers={"content-type": "TEXT/HTML"})]

    page = await fetcher(client).fetch(URL)

    assert page.html == body


async def test_fetch_follows_redirects_manually(client: httpx.AsyncClient, http_recorder: Recorder) -> None:
    resolver = FakeResolver()
    http_recorder.responses = [
        redirect("https://m.habr.com/a", 301),
        redirect("/b", 307),
        html(b"<html>ok</html>"),
    ]

    page = await fetcher(client, resolver).fetch("http://habr.com/start")

    assert [str(request.url) for request in http_recorder.requests] == [
        "http://habr.com/start",
        "https://m.habr.com/a",
        "https://m.habr.com/b",
    ]
    assert resolver.lookups == ["habr.com", "m.habr.com", "m.habr.com"]
    assert page.url == "https://m.habr.com/b"


async def test_fetch_gives_up_after_five_redirects(client: httpx.AsyncClient, http_recorder: Recorder) -> None:
    http_recorder.responses = [*(redirect(f"https://habr.com/{hop}") for hop in range(5)), html(b"<html>ok</html>")]

    page = await fetcher(client).fetch(URL)
    assert page.url == "https://habr.com/4"

    http_recorder.requests.clear()
    http_recorder.responses = [redirect("https://habr.com/loop")]
    with pytest.raises(FetchError, match=r"^too many redirects$"):
        _ = await fetcher(client).fetch(URL)
    assert len(http_recorder.requests) == 6


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8080/healthz",
        "http://10.0.0.1/",
        "http://192.168.1.1/",
        "http://[::1]/",
        "http://[fd00::1]/",
        "http://0.0.0.0/",
    ],
)
async def test_fetch_blocks_private_ip_literals(client: httpx.AsyncClient, http_recorder: Recorder, url: str) -> None:
    resolver = FakeResolver()

    with pytest.raises(FetchError, match=r"^blocked$"):
        _ = await fetcher(client, resolver).fetch(url)

    assert http_recorder.requests == []
    assert resolver.lookups == []


@pytest.mark.parametrize(
    "addresses",
    [["169.254.169.254"], ["127.0.0.1"], ["10.0.0.1"], ["::1"], ["93.184.216.34", "172.17.0.1"], []],
)
async def test_fetch_blocks_hosts_resolving_to_private_addresses(
    client: httpx.AsyncClient, http_recorder: Recorder, addresses: list[str]
) -> None:
    resolver = FakeResolver({"evil.example": addresses})

    with pytest.raises(FetchError, match=r"^blocked$"):
        _ = await fetcher(client, resolver).fetch("https://evil.example/")

    assert http_recorder.requests == []


@pytest.mark.parametrize(
    "target", ["http://169.254.169.254/", "http://127.0.0.1/", "http://10.0.0.1/", "http://[::1]/", "http://intranet/"]
)
async def test_fetch_blocks_redirect_to_private_address(
    client: httpx.AsyncClient, http_recorder: Recorder, target: str
) -> None:
    http_recorder.responses = [redirect(target)]
    resolver = FakeResolver({"intranet": ["192.168.0.10"]})

    with pytest.raises(FetchError, match=r"^blocked$"):
        _ = await fetcher(client, resolver).fetch(URL)

    assert [str(request.url) for request in http_recorder.requests] == [URL]


@pytest.mark.parametrize(
    ("url", "message"),
    [
        ("ftp://habr.com/a", "unsupported url: ftp://habr.com/a"),
        ("file:///etc/passwd", "unsupported url: file:///etc/passwd"),
        ("https:///nohost", "unsupported url: https:///nohost"),
        ("http://[::1", "invalid url: http://[::1"),
    ],
)
async def test_fetch_rejects_unsupported_urls(
    client: httpx.AsyncClient, http_recorder: Recorder, url: str, message: str
) -> None:
    with pytest.raises(FetchError, match=f"^{re.escape(message)}$"):
        _ = await fetcher(client).fetch(url)

    assert http_recorder.requests == []


async def test_fetch_redirect_to_unsupported_scheme_fails(client: httpx.AsyncClient, http_recorder: Recorder) -> None:
    http_recorder.responses = [redirect("ftp://habr.com/a")]

    with pytest.raises(FetchError, match=r"^unsupported url: ftp://habr\.com/a$"):
        _ = await fetcher(client).fetch(URL)


async def test_fetch_unresolvable_host_fails(client: httpx.AsyncClient, http_recorder: Recorder) -> None:
    resolver = FakeResolver()
    resolver.error = OSError("no such host")

    with pytest.raises(FetchError, match=r"^cannot resolve habr\.com$"):
        _ = await fetcher(client, resolver).fetch(URL)

    assert http_recorder.requests == []


async def test_system_resolver_resolves_localhost() -> None:
    addresses = await SystemResolver().resolve("localhost")

    assert addresses
    assert len(addresses) == len(set(addresses))
    assert set(addresses) <= {"127.0.0.1", "::1"}


async def chunks(*parts: bytes) -> AsyncIterator[bytes]:
    for part in parts:
        yield part


async def test_fetch_joins_streamed_chunks(client: httpx.AsyncClient, http_recorder: Recorder) -> None:
    http_recorder.responses = [httpx.Response(200, headers=HTML, content=chunks(b"<html>", b"<p>hi</p>", b"</html>"))]

    page = await fetcher(client).fetch(URL)

    assert page.html == b"<html><p>hi</p></html>"


async def test_fetch_caps_size_across_chunks(client: httpx.AsyncClient, http_recorder: Recorder) -> None:
    half = b"x" * (MAX_BYTES // 2 + 1)
    http_recorder.responses = [httpx.Response(200, headers=HTML, content=chunks(half, half))]

    with pytest.raises(FetchError, match=r"^too large$"):
        _ = await fetcher(client).fetch(URL)


async def test_fetch_checks_every_hop_even_on_a_redirect_following_client(http_recorder: Recorder) -> None:
    http_recorder.responses = [redirect("http://169.254.169.254/latest/meta-data/"), html(b"<html>secret</html>")]

    async with httpx.AsyncClient(transport=httpx.MockTransport(http_recorder), follow_redirects=True) as client:
        with pytest.raises(FetchError, match=r"^blocked$"):
            _ = await fetcher(client).fetch(URL)

    assert [str(request.url) for request in http_recorder.requests] == [URL]
