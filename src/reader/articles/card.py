from dataclasses import dataclass
from typing import Literal

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from reader.articles.callbacks import CardAction, ListPage, OpenArticle, to_qt
from reader.articles.models import Article
from reader.articles.processor import RETRY_TEXT
from reader.articles.queue import Page

type Mode = Literal["q", "r"]

MAX_MESSAGE_CHARS = 4096
MAX_TITLE_CHARS = 256
LIST_TITLE_CHARS = 40
ELLIPSIS = "…"
SEPARATOR = "\n\n"
EMPTY_TEXT = "🎉 Всё прочитано"
PENDING_TEXT = "⏳ саммари готовится"
LIST_TEXT = "📚 Очередь"
NEXT_TEXT = {"q": "Следующая", "r": "🎲 Ещё случайная"}
READ_TEXT = "Прочитано"
DELETE_TEXT = "Удалить"
TELEGRAPH_TEXT = "📖 Читать"


@dataclass(frozen=True)
class View:
    text: str
    markup: InlineKeyboardMarkup | None = None


EMPTY = View(EMPTY_TEXT)


def clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + ELLIPSIS


def short_title(title: str) -> str:
    return title if len(title) <= LIST_TITLE_CHARS else title[:LIST_TITLE_CHARS] + ELLIPSIS


def _body(article: Article) -> str:
    if article.processing_status == "pending":
        return PENDING_TEXT
    if article.processing_status == "failed":
        return ""
    return article.summary or article.content


def card_text(article: Article) -> str:
    title = clip(article.title, MAX_TITLE_CHARS)
    link = article.url or article.telegraph_url or ""
    room = MAX_MESSAGE_CHARS - len(title) - len(link) - 2 * len(SEPARATOR)
    parts = [title, clip(_body(article), max(room, 1)), link]
    return clip(SEPARATOR.join(part for part in parts if part), MAX_MESSAGE_CHARS)


def _button(text: str, action: CardAction) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=action.pack())


def card_markup(article: Article, mode: Mode) -> InlineKeyboardMarkup:
    qt = to_qt(article.queued_at)

    def action(a: Literal["n", "r", "d", "t", "y"]) -> CardAction:
        return CardAction(a=a, m=mode, id=article.id, qt=qt)

    rows = [
        [_button(NEXT_TEXT[mode], action("n"))],
        [_button(READ_TEXT, action("r")), _button(DELETE_TEXT, action("d"))],
    ]
    if article.url is None:
        if article.telegraph_url is None:
            rows.append([_button(TELEGRAPH_TEXT, action("t"))])
        else:
            rows.append([InlineKeyboardButton(text=TELEGRAPH_TEXT, url=article.telegraph_url)])
    if article.processing_status == "failed":
        rows.append([_button(RETRY_TEXT, action("y"))])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def card(article: Article | None, mode: Mode) -> View:
    if article is None:
        return EMPTY
    return View(card_text(article), card_markup(article, mode))


def list_view(page: Page) -> View:
    if not page.items:
        return EMPTY
    rows = [
        [
            InlineKeyboardButton(
                text=short_title(article.title),
                callback_data=OpenArticle(id=article.id, qt=to_qt(article.queued_at)).pack(),
            )
        ]
        for article in page.items
    ]
    paging: list[InlineKeyboardButton] = []
    if page.has_prev:
        first = page.items[0]
        data = ListPage(dir="b", id=first.id, qt=to_qt(first.queued_at)).pack()
        paging.append(InlineKeyboardButton(text="◀️", callback_data=data))
    if page.has_next:
        last = page.items[-1]
        data = ListPage(dir="f", id=last.id, qt=to_qt(last.queued_at)).pack()
        paging.append(InlineKeyboardButton(text="▶️", callback_data=data))
    if paging:
        rows.append(paging)
    return View(LIST_TEXT, InlineKeyboardMarkup(inline_keyboard=rows))
