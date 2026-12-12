import random
from datetime import UTC, datetime, timedelta

import pytest
from aiogram.filters.callback_data import CallbackData
from aiogram.methods import AnswerCallbackQuery, EditMessageText

from reader.app import App
from reader.articles.callbacks import (
    EPOCH,
    MAX_ID,
    MAX_QT,
    CardAction,
    ListPage,
    OpenArticle,
    RetrySave,
    from_qt,
    to_qt,
)
from tests.conftest import Feed
from tests.support.articles import CHAT, load, make_user, seed
from tests.support.fake_session import FakeSession
from tests.support.updates import callback

WORST_CASES: list[CallbackData] = [
    CardAction(a="n", m="q", id=MAX_ID, qt=MAX_QT),
    OpenArticle(id=MAX_ID, qt=MAX_QT),
    ListPage(dir="b", id=MAX_ID, qt=MAX_QT),
    RetrySave(id=MAX_ID),
]


@pytest.mark.parametrize("data", WORST_CASES)
def test_max_values_round_trip_within_64_bytes(data: CallbackData) -> None:
    packed = data.pack()

    assert len(packed.encode()) <= 64
    assert type(data).unpack(packed) == data


@pytest.mark.parametrize(
    ("data", "packed"),
    [
        (CardAction(a="r", m="r", id=7, qt=123), "c:r:r:7:123"),
        (OpenArticle(id=7, qt=0), "o:7:0"),
        (ListPage(dir="f", id=1, qt=5), "l:f:1:5"),
        (RetrySave(id=12), "s:12"),
    ],
)
def test_pack_format(data: CallbackData, packed: str) -> None:
    assert data.pack() == packed


@pytest.mark.parametrize(
    "raw",
    [
        "c:n:q:0:1",
        "c:n:q:-1:1",
        f"c:n:q:{MAX_ID + 1}:1",
        f"c:n:q:1:{MAX_QT + 1}",
        "c:n:q:1:-1",
        "c:x:q:1:1",
        "c:n:z:1:1",
        "c:n:q:1:1:9",
        "c:n:q:1",
        "c:n:q:one:1",
        "o:1:1.5",
        "l:x:1:1",
        "s:",
        "s:0",
    ],
)
def test_invalid_data_does_not_unpack(raw: str) -> None:
    kind = {"c": CardAction, "o": OpenArticle, "l": ListPage, "s": RetrySave}[raw[0]]
    with pytest.raises((TypeError, ValueError)):
        _ = kind.unpack(raw)


@pytest.mark.parametrize(
    ("moment", "qt"),
    [
        (EPOCH, 0),
        (EPOCH + timedelta(microseconds=1), 1),
        (datetime(2026, 3, 1, 12, 0, 0, 123456, tzinfo=UTC), 1772366400123456),
        (datetime.max.replace(tzinfo=UTC), MAX_QT),
    ],
)
def test_qt_is_exact_epoch_microseconds(moment: datetime, qt: int) -> None:
    assert to_qt(moment) == qt
    assert from_qt(qt) == moment


async def test_qt_round_trips_through_the_database(app: App) -> None:
    user = await make_user(app)
    rng = random.Random(20261213)  # noqa: S311
    for index in range(50):
        moment = EPOCH + timedelta(microseconds=rng.randrange(to_qt(datetime(2100, 1, 1, tzinfo=UTC))))
        article = await seed(app, user, f"a{index}", queued_at=moment)
        stored = await load(app, article.id)

        assert stored.queued_at == moment
        assert from_qt(to_qt(stored.queued_at)) == stored.queued_at


@pytest.mark.parametrize(
    "data",
    [
        "garbage",
        "",
        "c:n:q:1:1:extra",
        "c:n:q:99999999999999999999999999:1",
        "o:1:99999999999999999999999999",
        "l:f:1",
        "s:abc",
        "x:1",
    ],
)
async def test_unparseable_callback_is_only_answered(app: App, feed: Feed, session: FakeSession, data: str) -> None:
    _ = await make_user(app)

    await feed(callback(CHAT, data))

    assert [type(call) for call in session.calls] == [AnswerCallbackQuery]
    assert session.of(EditMessageText) == []
