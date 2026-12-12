from datetime import UTC, datetime, timedelta

from aiogram.methods import AnswerCallbackQuery, EditMessageText, SendMessage
from aiogram.types import InlineKeyboardMarkup
from sqlalchemy import select

from reader.app import App
from reader.articles.callbacks import CardAction, OpenArticle, to_qt
from reader.articles.helpers import dedup_key
from reader.articles.models import Article, ProcessingStatus, Source, Status
from reader.core.middleware import UserCtx
from reader.users.repository import UserRepository
from tests.conftest import add_user
from tests.support.fake_session import FakeSession

T0 = datetime(2026, 3, 1, 12, 0, tzinfo=UTC)
CHAT = 1001
OTHER_CHAT = 2002

type Buttons = list[list[tuple[str, str | None]]]


async def make_user(app: App, telegram_id: int = CHAT) -> UserCtx:
    await add_user(app, telegram_id, f"u{telegram_id}@example.com")
    async with app.sessions.begin() as session:
        found = await UserRepository(session).by_telegram_id(telegram_id)
    assert found is not None
    return UserCtx(id=found.id, telegram_id=found.telegram_id, email=found.email)


async def seed(  # noqa: PLR0913
    app: App,
    user: UserCtx,
    title: str,
    *,
    minute: int = 0,
    url: str | None = "auto",
    source: Source = "http",
    content: str = "",
    summary: str | None = "Саммари.",
    processing_status: ProcessingStatus = "done",
    status: Status = "unread",
    queued_at: datetime | None = None,
) -> Article:
    link = f"https://example.com/{title.replace(' ', '-')}" if url == "auto" else url
    queued_at = queued_at or T0 + timedelta(minutes=minute)
    article = Article(
        user_id=user.id,
        source=source,
        dedup_key=dedup_key(source, title),
        url=link,
        title=title,
        content=content,
        summary=summary,
        processing_status=processing_status,
        status=status,
        queued_at=queued_at,
        created_at=queued_at,
    )
    async with app.sessions.begin() as session:
        session.add(article)
    return article


async def load(app: App, article_id: int) -> Article:
    async with app.sessions.begin() as session:
        found = await session.get(Article, article_id)
    assert found is not None
    return found


async def all_articles(app: App) -> list[Article]:
    async with app.sessions.begin() as session:
        return list((await session.scalars(select(Article).order_by(Article.id))).all())


def card_data(action: str, mode: str, article: Article) -> str:
    return CardAction(a=action, m=mode, id=article.id, qt=to_qt(article.queued_at)).pack()  # pyright: ignore[reportArgumentType]


def open_data(article: Article) -> str:
    return OpenArticle(id=article.id, qt=to_qt(article.queued_at)).pack()


def buttons(markup: object) -> Buttons:
    if markup is None:
        return []
    assert isinstance(markup, InlineKeyboardMarkup)
    return [[(button.text, button.callback_data or button.url) for button in row] for row in markup.inline_keyboard]


def texts(markup: object) -> list[str]:
    return [text for row in buttons(markup) for text, _ in row]


def sent(session: FakeSession) -> SendMessage:
    return session.last(SendMessage)


def edited(session: FakeSession) -> EditMessageText:
    return session.last(EditMessageText)


def shown(session: FakeSession) -> str:
    return edited(session).text or ""


def answers(session: FakeSession) -> list[AnswerCallbackQuery]:
    return session.of(AnswerCallbackQuery)
