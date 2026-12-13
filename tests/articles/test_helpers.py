import hashlib

import pytest
from aiogram.types import (
    Chat,
    MessageEntity,
    MessageOrigin,
    MessageOriginChannel,
    MessageOriginChat,
    MessageOriginHiddenUser,
    MessageOriginUser,
)

from reader.articles.helpers import (
    dedup_key,
    first_http_url,
    head_tail,
    is_short_post,
    normalize_url,
    post_link,
    text_hash,
    title_from_text,
    url_key,
)
from tests.support.fake_session import FIXED_DT
from tests.support.updates import user


def url_entity(text: str, url: str) -> MessageEntity:
    offset = len(text[: text.index(url)].encode("utf-16-le")) // 2
    return MessageEntity(type="url", offset=offset, length=len(url.encode("utf-16-le")) // 2)


def link_entity(offset: int, length: int, url: str) -> MessageEntity:
    return MessageEntity(type="text_link", offset=offset, length=length, url=url)


HABR_SHARE = "Как устроен Хабр 🚀 https://habr.com/ru/articles/1/ и ещё https://example.com/2"


@pytest.mark.parametrize(
    ("text", "entities", "expected"),
    [
        (
            "https://habr.com/ru/articles/1/",
            [url_entity("https://habr.com/ru/articles/1/", "https://habr.com/ru/articles/1/")],
            "https://habr.com/ru/articles/1/",
        ),
        (
            HABR_SHARE,
            [
                url_entity(HABR_SHARE, "https://example.com/2"),
                url_entity(HABR_SHARE, "https://habr.com/ru/articles/1/"),
            ],
            "https://habr.com/ru/articles/1/",
        ),
        (
            "see habr.com/x then http://a.example/b",
            [
                url_entity("see habr.com/x then http://a.example/b", "habr.com/x"),
                url_entity("see habr.com/x then http://a.example/b", "http://a.example/b"),
            ],
            "http://a.example/b",
        ),
        ("read this", [link_entity(0, 4, "HTTPS://Example.com/hidden")], "HTTPS://Example.com/hidden"),
        ("mail me", [MessageEntity(type="email", offset=0, length=4), link_entity(5, 2, "tg://user?id=1")], None),
        ("ftp://example.com/file", [url_entity("ftp://example.com/file", "ftp://example.com/file")], None),
        ("http://[::1 broken", [MessageEntity(type="url", offset=0, length=11)], None),
        ("https:///nohost", [url_entity("https:///nohost", "https:///nohost")], None),
        ("bold", [MessageEntity(type="bold", offset=0, length=4)], None),
        ("https://example.com", None, None),
        ("https://example.com", [], None),
    ],
)
def test_first_http_url(text: str, entities: list[MessageEntity] | None, expected: str | None) -> None:
    assert first_http_url(text, entities) == expected


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("HTTPS://Habr.COM/ru/Articles/1/", "https://habr.com/ru/Articles/1/"),
        ("https://habr.com/a?utm_source=tg&utm_medium=x", "https://habr.com/a"),
        ("https://habr.com/a?b=2&utm_source=tg&a=1#comments", "https://habr.com/a?b=2&a=1"),
        ("https://habr.com/a?x=%20y&&utm_campaign=z", "https://habr.com/a?x=%20y"),
        ("https://habr.com/a?myutm_x=1&UTM_x=2", "https://habr.com/a?myutm_x=1"),
        ("https://habr.com/a?utm=x", "https://habr.com/a"),
        ("https://habr.com/a?utm=123", "https://habr.com/a"),
        ("https://habr.com/a?utmfoo=1&Utm_Source=tg&utm", "https://habr.com/a"),
        ("https://habr.com/a?z=1&utm=x&a=2&utm_medium=y&m=3", "https://habr.com/a?z=1&a=2&m=3"),
        ("https://habr.com/a?xutm=1&ut=2", "https://habr.com/a?xutm=1&ut=2"),
        ("https://User:Pass@Example.COM:8443/p", "https://User:Pass@example.com:8443/p"),
        ("https://example.com/#top", "https://example.com/"),
    ],
)
def test_normalize_url(url: str, expected: str) -> None:
    assert normalize_url(url) == expected


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("https://habr.com/ru/companies/x/articles/1107098/", "https://habr.com/ru/companies/x/articles/1107098"),
        ("https://a.com", "https://a.com/"),
        (
            "https://habr.com/ru/companies/yandex_cloud_and_infra/articles/1107098/?utm=x",
            "https://habr.com/ru/companies/yandex_cloud_and_infra/articles/1107098?utm=123",
        ),
        (
            "https://habr.com/ru/companies/yandex_cloud_and_infra/articles/1107098/",
            "https://habr.com/ru/companies/yandex_cloud_and_infra/articles/1107098?utm=123",
        ),
        ("https://a.com/p/?q=1", "https://a.com/p?q=1"),
        ("https://a.com/p/?utm_source=tg#c", "https://A.com/p"),
    ],
)
def test_url_key_ignores_trailing_slash(first: str, second: str) -> None:
    assert url_key(first) == url_key(second)


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://habr.com/ru/articles/1107098/", "https://habr.com/ru/articles/1107098"),
        ("https://a.com/", "https://a.com"),
        ("https://a.com", "https://a.com"),
        ("https://a.com/p//", "https://a.com/p"),
        ("https://a.com/p/?b=1", "https://a.com/p?b=1"),
    ],
)
def test_url_key(url: str, expected: str) -> None:
    assert url_key(url) == expected


def test_url_key_keeps_distinct_paths_apart() -> None:
    assert url_key("https://a.com/p/") != url_key("https://a.com/p/q")


@pytest.mark.parametrize(
    ("source", "key", "expected"),
    [
        ("http", "https://habr.com/a", "http:https://habr.com/a"),
        ("telegram", "-1001/5", "telegram:-1001/5"),
        ("email", "abc", "email:abc"),
    ],
)
def test_dedup_key(source: str, key: str, expected: str) -> None:
    assert dedup_key(source, key) == expected


def channel(chat_id: int, username: str | None, message_id: int) -> MessageOriginChannel:
    return MessageOriginChannel(
        date=FIXED_DT, chat=Chat(id=chat_id, type="channel", username=username), message_id=message_id
    )


@pytest.mark.parametrize(
    ("origin", "expected"),
    [
        (channel(-1001234567890, "durov", 42), "https://t.me/durov/42"),
        (channel(-1001234567890, None, 7), "https://t.me/c/1234567890/7"),
        (channel(-555, None, 3), "https://t.me/c/-555/3"),
        (MessageOriginUser(date=FIXED_DT, sender_user=user(5)), None),
        (MessageOriginHiddenUser(date=FIXED_DT, sender_user_name="Anon"), None),
        (MessageOriginChat(date=FIXED_DT, sender_chat=Chat(id=-100777, type="supergroup", username="grp")), None),
        (None, None),
    ],
)
def test_post_link(origin: MessageOrigin | None, expected: str | None) -> None:
    assert post_link(origin) == expected


@pytest.mark.parametrize("text", ["", "hello", "Привет, мир"])
def test_text_hash_is_sha256_hex(text: str) -> None:
    assert text_hash(text) == hashlib.sha256(text.encode()).hexdigest()


def words(start: int, stop: int) -> list[str]:
    return [f"w{index}" for index in range(start, stop)]


@pytest.mark.parametrize("count", [0, 1, 1999, 2000])
def test_head_tail_keeps_texts_up_to_2000_words(count: int) -> None:
    text = "  " + "\n".join(words(0, count))
    assert head_tail(text) == text


@pytest.mark.parametrize("count", [2001, 2500, 10_000])
def test_head_tail_cuts_long_texts_to_head_and_tail(count: int) -> None:
    result = head_tail("\n\n".join(words(0, count))).split(" ")

    assert result == [*words(0, 1300), "[…]", *words(count - 700, count)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Title\nbody", "Title"),
        ("\n  \n  Spaced title  \nbody", "Spaced title"),
        ("", ""),
        ("\n \n", ""),
        ("x" * 300, "x" * 256),
        ("y" * 256, "y" * 256),
    ],
)
def test_title_from_text(text: str, expected: str) -> None:
    assert title_from_text(text) == expected


@pytest.mark.parametrize("count", [0, 1, 79])
def test_posts_under_80_words_are_short(count: int) -> None:
    assert is_short_post(" \n".join(words(0, count)))


@pytest.mark.parametrize("count", [80, 500])
def test_posts_from_80_words_are_not_short(count: int) -> None:
    assert not is_short_post(" \n".join(words(0, count)))
