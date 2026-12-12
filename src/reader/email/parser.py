import re
from dataclasses import dataclass
from email import message_from_bytes, policy
from email.message import EmailMessage
from html.parser import HTMLParser
from typing import override

from reader.articles.helpers import dedup_key, text_hash, title_from_text

FORWARD_RE = re.compile(r"^-+ ?(?:Forwarded message|Пересылаемое сообщение) ?-+\n(?P<fields>(?:[^\n]+\n?)*)", re.M)
FIELD_RE = re.compile(r"^(Date|Дата|Subject|Тема): ?(.*)$", re.M)
FIELDS = {"Date": "date", "Дата": "date", "Subject": "subject", "Тема": "subject"}
PREFIX_RE = re.compile(r"^(?:(?:fwd?|fw|пересл\.?)\s*:\s*)+", re.IGNORECASE)
BLANK_LINES_RE = re.compile(r"\n{3,}")
BLOCK_TAGS = frozenset(
    {"blockquote", "div", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "p", "pre", "td", "th", "tr"}
)
SKIP_TAGS = frozenset({"script", "style"})


class ParseError(Exception):
    pass


@dataclass(frozen=True)
class ParsedEmail:
    title: str
    content: str
    dedup_key: str


class _TextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.skipping = False

    @override
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in SKIP_TAGS:
            self.skipping = True
        elif tag == "br":
            self.parts.append("\n")
        elif tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    @override
    def handle_endtag(self, tag: str) -> None:
        if tag in SKIP_TAGS:
            self.skipping = False
        elif tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    @override
    def handle_data(self, data: str) -> None:
        if not self.skipping:
            self.parts.append(data)


def tidy(text: str) -> str:
    lines = (" ".join(line.split()) for line in text.splitlines())
    return BLANK_LINES_RE.sub("\n\n", "\n".join(lines)).strip()


def html_to_text(html: str) -> str:
    collector = _TextCollector()
    collector.feed(html)
    collector.close()
    return tidy("".join(collector.parts))


def strip_forward_prefix(subject: str) -> str:
    return PREFIX_RE.sub("", subject.strip()).strip()


def _body_text(message: EmailMessage) -> str:
    body = message.get_body(preferencelist=("plain", "html"))
    if body is None:
        raise ParseError("no text body")
    try:
        content = str(body.get_content())  # pyright: ignore[reportAny]
    except (LookupError, UnicodeDecodeError) as error:
        raise ParseError(f"cannot decode body: {error}") from error
    return html_to_text(content) if body.get_content_subtype() == "html" else tidy(content)


def parse_email(raw: bytes) -> ParsedEmail:
    message = message_from_bytes(raw, policy=policy.default)
    text = _body_text(message)
    forward = FORWARD_RE.search(text)
    fields = {FIELDS[match[1]]: match[2].strip() for match in FIELD_RE.finditer(forward["fields"] if forward else "")}
    subject, date = fields.get("subject", ""), fields.get("date", "")
    if forward and subject and date:
        title, content, key = subject, text[forward.end() :].strip(), text_hash(f"{subject}\n{date}")
    else:
        title, content, key = strip_forward_prefix(str(message.get("subject", ""))), text, text_hash(text)
    if not content:
        raise ParseError("empty body")
    return ParsedEmail(title or title_from_text(content), content, dedup_key("email", key))
