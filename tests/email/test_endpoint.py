import logging
from collections.abc import AsyncIterator
from email.message import EmailMessage
from pathlib import Path

import pytest
from aiogram.methods import EditMessageText, SendMessage
from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer
from pydantic import SecretStr

from reader.app import App
from reader.articles.helpers import head_tail
from reader.articles.models import Article
from reader.articles.summarizer import SummarizeError
from reader.email.api import authorized, envelope_address
from reader.users.repository import UserRepository
from tests.conftest import WORKER_SECRET, Feed, make_settings, open_app
from tests.support.articles import CHAT, T0, all_articles, buttons, card_data, make_user, sent
from tests.support.fake_session import FakeSession
from tests.support.fakes import DEFAULT_SUMMARY, FakeSummarizer, FakeTelegraph
from tests.support.recorder import Recorder
from tests.support.updates import callback, command

type Client = TestClient[web.Request, web.Application]

FIXTURES = Path(__file__).parent / "fixtures"
HOOK = "/hooks/email"
SENDER = f"u{CHAT}@example.com"
TITLE = "EP190: How Kafka Works"
CONTENT = (
    "This week’s system design refresher:\n\n"
    "Kafka stores messages in partitioned, append-only logs.\nConsumers track their own offsets."
)
MAX_BODY = 10 * 1024 * 1024


def kafka() -> bytes:
    return (FIXTURES / "en_forward.eml").read_bytes()


def forward(subject: str, body: str) -> bytes:
    message = EmailMessage()
    message["Subject"] = f"Fwd: {subject}"
    message["From"] = f"Reader <{SENDER}>"
    message.set_content(
        "---------- Forwarded message ---------\n"
        "From: ByteByteGo <bytebytego@substack.com>\n"
        "Date: Sat, Dec 6, 2026 at 5:31 PM\n"
        f"Subject: {subject}\n\n{body}"
    )
    return message.as_bytes()


@pytest.fixture
async def client(app: App) -> AsyncIterator[Client]:
    async with TestClient(TestServer(app.web)) as client:
        yield client


async def secret_address(app: App) -> str:
    _ = await make_user(app)
    async with app.sessions.begin() as session:
        user = await UserRepository(session).by_telegram_id(CHAT)
    assert user is not None
    return user.secret_address


async def post(client: Client, raw: bytes, to: str, sender: str = SENDER, secret: str | None = WORKER_SECRET) -> int:
    headers = {"Content-Type": "message/rfc822", "X-Envelope-To": to, "X-Envelope-From": sender}
    if secret is not None:
        headers["X-Worker-Secret"] = secret
    async with client.post(HOOK, data=raw, headers=headers) as response:
        return response.status


async def test_forwarded_email_is_saved_acknowledged_and_summarized(
    app: App, client: Client, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    address = await secret_address(app)

    assert await post(client, kafka(), address) == 204

    [saving] = session.of(SendMessage)
    assert (saving.chat_id, saving.text) == (CHAT, "⏳ Сохраняю…")
    await app.processor.drain()
    [article] = await all_articles(app)
    assert (article.source, article.url, article.title, article.content) == ("email", None, TITLE, CONTENT)
    assert (article.processing_status, article.status, article.summary) == ("done", "unread", DEFAULT_SUMMARY)
    assert (article.status_chat_id, article.status_message_id) == (CHAT, 1)
    assert summarizer.inputs == [CONTENT]
    [done] = session.of(EditMessageText)
    assert (done.chat_id, done.message_id, done.text, done.reply_markup) == (CHAT, 1, f"✅ {TITLE}", None)


async def test_long_email_is_summarized_from_head_and_tail(
    app: App, client: Client, summarizer: FakeSummarizer
) -> None:
    address = await secret_address(app)
    body = "\n".join(" ".join(f"w{index}" for index in range(start, start + 50)) for start in range(0, 2500, 50))

    assert await post(client, forward("Long read", body), address) == 204
    await app.processor.drain()

    words = [f"w{index}" for index in range(2500)]
    assert summarizer.inputs == [" ".join([*words[:1300], "[…]", *words[-700:]])]
    assert summarizer.inputs == [head_tail(body)]


async def test_failed_summary_reports_title_with_retry(
    app: App, client: Client, session: FakeSession, summarizer: FakeSummarizer
) -> None:
    address = await secret_address(app)
    summarizer.error = SummarizeError("boom")

    assert await post(client, kafka(), address) == 204
    await app.processor.drain()

    [article] = await all_articles(app)
    assert (article.processing_status, article.summary) == ("failed", None)
    failed = session.last(EditMessageText)
    assert failed.text == f"⚠️ {TITLE} сохранён без саммари"
    assert [text for row in buttons(failed.reply_markup) for text, _ in row] == ["🔄 Повторить"]


async def test_envelope_addresses_are_case_insensitive(app: App, client: Client, session: FakeSession) -> None:
    address = await secret_address(app)

    status = await post(client, kafka(), f"<{address.upper()}>", sender=f"Reader <{SENDER.upper()}>")

    assert status == 204
    assert len(await all_articles(app)) == 1
    assert [call.text for call in session.of(SendMessage)] == ["⏳ Сохраняю…"]


@pytest.mark.parametrize(
    "secret",
    [
        pytest.param("wrong-secret_0123456789", id="wrong"),
        pytest.param(None, id="missing"),
        pytest.param("", id="empty"),
        pytest.param(WORKER_SECRET + "é", id="non-ascii"),
        pytest.param(WORKER_SECRET[:-1], id="prefix"),
    ],
)
async def test_bad_worker_secret_is_forbidden(
    app: App, client: Client, session: FakeSession, secret: str | None
) -> None:
    address = await secret_address(app)

    assert await post(client, kafka(), address, secret=secret) == 403

    assert await all_articles(app) == []
    assert session.calls == []


@pytest.mark.parametrize(
    ("to", "sender"),
    [
        pytest.param("save-unknown@mail.example.test", SENDER, id="unknown-recipient"),
        pytest.param(None, "stranger@example.com", id="wrong-sender"),
        pytest.param(None, "", id="no-sender"),
        pytest.param("", SENDER, id="no-recipient"),
    ],
)
async def test_unknown_envelope_is_dropped_silently(
    app: App, client: Client, session: FakeSession, to: str | None, sender: str
) -> None:
    address = await secret_address(app)

    assert await post(client, kafka(), address if to is None else to, sender) == 204

    await app.processor.drain()
    assert await all_articles(app) == []
    assert session.calls == []


async def test_other_users_sender_cannot_use_this_address(app: App, client: Client, session: FakeSession) -> None:
    address = await secret_address(app)
    _ = await make_user(app, 2002)

    assert await post(client, kafka(), address, sender="u2002@example.com") == 204

    assert await all_articles(app) == []
    assert session.calls == []


async def test_empty_worker_secret_rejects_everything(db_path: Path, http_recorder: Recorder) -> None:
    app = open_app(make_settings(db_path, worker_secret=""), http_recorder)
    try:
        address = await secret_address(app)
        async with TestClient(TestServer(app.web)) as client:
            assert await post(client, kafka(), address, secret="") == 403
        assert await all_articles(app) == []
    finally:
        await app.close()


async def test_mixed_case_email_domain_still_saves(db_path: Path, http_recorder: Recorder) -> None:
    app = open_app(make_settings(db_path, email_domain="Mail.Example.Test"), http_recorder)
    try:
        address = await secret_address(app)
        async with TestClient(TestServer(app.web)) as client:
            assert await post(client, kafka(), address.replace("@mail.", "@Mail.")) == 204
        assert len(await all_articles(app)) == 1
    finally:
        await app.close()


@pytest.mark.parametrize("name", ["malformed.eml", "bad_charset.eml", "empty_body.eml"])
async def test_unparseable_email_is_dropped_silently(app: App, client: Client, session: FakeSession, name: str) -> None:
    address = await secret_address(app)

    assert await post(client, (FIXTURES / name).read_bytes(), address) == 204

    assert await all_articles(app) == []
    assert session.calls == []


def dropped(caplog: pytest.LogCaptureFixture) -> list[tuple[str, int, str]]:
    return [(record.name, record.levelno, record.getMessage()) for record in caplog.records]


async def test_unparseable_email_logs_the_reason(app: App, client: Client, caplog: pytest.LogCaptureFixture) -> None:
    address = await secret_address(app)
    caplog.set_level(logging.INFO, logger="reader.email.api")

    assert await post(client, b"", address) == 204

    assert dropped(caplog) == [("reader.email.api", logging.INFO, "email dropped: empty body")]


@pytest.mark.parametrize(
    ("to", "sender"),
    [
        pytest.param("save-unknown@mail.example.test", SENDER, id="unknown-recipient"),
        pytest.param(None, "stranger@example.com", id="wrong-sender"),
    ],
)
async def test_unknown_envelope_logs_without_addresses(
    app: App, client: Client, caplog: pytest.LogCaptureFixture, to: str | None, sender: str
) -> None:
    address = await secret_address(app)
    caplog.set_level(logging.INFO, logger="reader.email.api")

    assert await post(client, kafka(), address if to is None else to, sender) == 204

    assert dropped(caplog) == [("reader.email.api", logging.INFO, "email dropped: unknown recipient or sender")]
    assert address not in caplog.text
    assert sender not in caplog.text


@pytest.mark.parametrize(("secret", "status"), [(WORKER_SECRET, 413), ("wrong-secret_0123456789", 403)])
async def test_oversized_email_is_refused(
    app: App, client: Client, session: FakeSession, secret: str, status: int
) -> None:
    address = await secret_address(app)

    assert await post(client, kafka() + b"x" * MAX_BODY, address, secret=secret) == status

    assert await all_articles(app) == []
    assert session.calls == []


async def test_email_just_under_the_limit_is_saved(app: App, client: Client) -> None:
    address = await secret_address(app)
    raw = kafka()

    assert await post(client, raw + b" " * (MAX_BODY - len(raw)), address) == 204

    assert len(await all_articles(app)) == 1


async def test_duplicate_forward_answers_like_a_duplicate_link(app: App, client: Client, session: FakeSession) -> None:
    address = await secret_address(app)
    assert await post(client, kafka(), address) == 204
    await app.processor.drain()
    [article] = await all_articles(app)
    session.clear()

    assert await post(client, kafka(), address) == 204
    async with app.sessions.begin() as db:
        stored = await db.get(Article, article.id)
        assert stored is not None
        stored.status, stored.read_at = "read", T0
    assert await post(client, kafka(), address) == 204

    assert [(call.chat_id, call.text) for call in session.of(SendMessage)] == [
        (CHAT, "↩️ Уже в очереди"),
        (CHAT, "↩️ Возвращено в очередь"),
    ]
    [restored] = await all_articles(app)
    assert (restored.id, restored.status, restored.read_at) == (article.id, "unread", None)


async def test_email_card_offers_reading_through_telegraph(
    app: App, client: Client, feed: Feed, session: FakeSession, telegraph: FakeTelegraph
) -> None:
    address = await secret_address(app)
    assert await post(client, kafka(), address) == 204
    await app.processor.drain()
    [article] = await all_articles(app)

    await feed(command(CHAT, "next"))

    card = sent(session)
    assert card.text == f"{TITLE}\n\n{DEFAULT_SUMMARY}"
    assert buttons(card.reply_markup)[-1] == [("📖 Читать", card_data("t", "q", article))]
    await feed(callback(CHAT, card_data("t", "q", article)))
    assert telegraph.pages == [(TITLE, CONTENT)]


@pytest.mark.parametrize(("header", "secret"), [(WORKER_SECRET, WORKER_SECRET), ("sécret", "sécret")])
def test_authorized_accepts_the_exact_secret(header: str, secret: str) -> None:
    assert authorized(header, SecretStr(secret)) is True


@pytest.mark.parametrize(
    ("header", "secret"),
    [
        ("", ""),
        (WORKER_SECRET, ""),
        ("", WORKER_SECRET),
        (WORKER_SECRET.upper(), WORKER_SECRET),
        (WORKER_SECRET + "\udce9", WORKER_SECRET),
    ],
)
def test_authorized_rejects_anything_else(header: str, secret: str) -> None:
    assert authorized(header, SecretStr(secret)) is False


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Save-AB@Mail.Example.Test", "save-ab@mail.example.test"),
        ("Reader <U1@Example.COM>", "u1@example.com"),
        ("", ""),
        ("not an address <<<", ""),
    ],
)
def test_envelope_address(value: str, expected: str) -> None:
    assert envelope_address(value) == expected
