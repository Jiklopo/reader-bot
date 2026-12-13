import hashlib
from collections.abc import Sequence
from urllib.parse import urlsplit, urlunsplit

from aiogram.types import MessageEntity, MessageOrigin, MessageOriginChannel

HTTP_SCHEMES = frozenset({"http", "https"})
MAX_TITLE_CHARS = 256
LONG_TEXT_WORDS = 2000
HEAD_WORDS = 1300
TAIL_WORDS = 700
SHORT_POST_WORDS = 80
ELLIPSIS = "[…]"


def _is_http(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return parts.scheme.lower() in HTTP_SCHEMES and bool(parts.hostname)


def first_http_url(text: str, entities: Sequence[MessageEntity] | None) -> str | None:
    for entity in sorted(entities or (), key=lambda entity: entity.offset):
        url = entity.extract_from(text) if entity.type == "url" else entity.url
        if url and _is_http(url):
            return url
    return None


def normalize_url(url: str) -> str:
    parts = urlsplit(url)
    userinfo, at, host = parts.netloc.rpartition("@")
    query = "&".join(
        param for param in parts.query.split("&") if param and not param.partition("=")[0].lower().startswith("utm")
    )
    return urlunsplit((parts.scheme.lower(), userinfo + at + host.lower(), parts.path, query, ""))


def url_key(url: str) -> str:
    parts = urlsplit(normalize_url(url))
    return urlunsplit(parts._replace(path=parts.path.rstrip("/")))


def dedup_key(source: str, key: str) -> str:
    return f"{source}:{key}"


def post_link(origin: MessageOrigin | None) -> str | None:
    if not isinstance(origin, MessageOriginChannel):
        return None
    if origin.chat.username:
        return f"https://t.me/{origin.chat.username}/{origin.message_id}"
    return f"https://t.me/c/{str(origin.chat.id).removeprefix('-100')}/{origin.message_id}"


def text_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def head_tail(text: str) -> str:
    words = text.split()
    if len(words) <= LONG_TEXT_WORDS:
        return text
    return " ".join([*words[:HEAD_WORDS], ELLIPSIS, *words[-TAIL_WORDS:]])


def title_from_text(text: str) -> str:
    return next((line.strip() for line in text.splitlines() if line.strip()), "")[:MAX_TITLE_CHARS]


def is_short_post(text: str) -> bool:
    return len(text.split()) < SHORT_POST_WORDS
