from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal

from aiogram.filters.callback_data import CallbackData
from pydantic import Field

EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)
MAX_ID = 2**63 - 1
MAX_QT = (datetime.max.replace(tzinfo=UTC) - EPOCH) // MICROSECOND

ArticleId = Annotated[int, Field(ge=1, le=MAX_ID)]
QueuedAt = Annotated[int, Field(ge=0, le=MAX_QT)]


def to_qt(moment: datetime) -> int:
    return (moment - EPOCH) // MICROSECOND


def from_qt(qt: int) -> datetime:
    return EPOCH + timedelta(microseconds=qt)


class CardAction(CallbackData, prefix="c"):
    a: Literal["n", "r", "d", "t", "y"]
    m: Literal["q", "r"]
    id: ArticleId
    qt: QueuedAt


class OpenArticle(CallbackData, prefix="o"):
    id: ArticleId
    qt: QueuedAt


class ListPage(CallbackData, prefix="l"):
    dir: Literal["f", "b"]
    id: ArticleId
    qt: QueuedAt


class RetrySave(CallbackData, prefix="s"):
    id: ArticleId
