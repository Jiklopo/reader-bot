import hashlib
from email.message import EmailMessage
from pathlib import Path

import pytest

from reader.email.parser import ParsedEmail, ParseError, html_to_text, parse_email, strip_forward_prefix, tidy

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def key(text: str) -> str:
    return "email:" + hashlib.sha256(text.encode()).hexdigest()


def plain(body: str, subject: str | None = "Fwd: Note") -> bytes:
    message = EmailMessage()
    if subject is not None:
        message["Subject"] = subject
    message["From"] = "Reader <reader@example.com>"
    message.set_content(body)
    return message.as_bytes()


KAFKA = ParsedEmail(
    title="EP190: How Kafka Works",
    content=(
        "This week’s system design refresher:\n\n"
        "Kafka stores messages in partitioned, append-only logs.\nConsumers track their own offsets."
    ),
    dedup_key=key("EP190: How Kafka Works\nSat, Dec 6, 2026 at 5:31 PM"),
)
DNS = ParsedEmail(
    title="Как работает DNS",
    content="Каждый запрос начинается с рекурсивного резолвера.\nЗатем идут корневые серверы.",
    dedup_key=key("Как работает DNS\nсб, 6 дек. 2026 г. в 17:31"),
)
CACHING = ParsedEmail(
    title="EP191: Caching Strategies",
    content=(
        "Caching Strategies\n\nRead-through & write-through caches.\n\nCache aside\n\nWrite behind\n\nTTL\n\nEviction"
    ),
    dedup_key=key("EP191: Caching Strategies\nSun, Dec 7, 2026 at 6:02 PM"),
)
DIGEST = ParsedEmail(
    title="Weekly digest",
    content="Three links worth reading this week.",
    dedup_key=key("Three links worth reading this week."),
)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param(fixture("en_forward.eml"), KAFKA, id="en-forward-prefers-text-plain"),
        pytest.param(fixture("en_forward.eml").replace(b"\n", b"\r\n"), KAFKA, id="en-forward-crlf"),
        pytest.param(fixture("ru_forward.eml"), DNS, id="ru-forward"),
        pytest.param(fixture("html_only.eml"), CACHING, id="html-only"),
        pytest.param(fixture("no_forward.eml"), DIGEST, id="no-forward-block"),
    ],
)
def test_parse_email(raw: bytes, expected: ParsedEmail) -> None:
    assert parse_email(raw) == expected


@pytest.mark.parametrize(
    ("name", "reason"),
    [
        ("bad_charset.eml", "cannot decode body: unknown encoding: x-unknown-charset"),
        ("empty_body.eml", "empty body"),
        ("malformed.eml", "no text body"),
        ("forward_only.eml", "empty body"),
    ],
)
def test_unusable_email_raises_parse_error(name: str, reason: str) -> None:
    with pytest.raises(ParseError) as error:
        _ = parse_email(fixture(name))
    assert str(error.value) == reason


def test_non_text_email_raises_parse_error() -> None:
    message = EmailMessage()
    message.set_content(b"\x89PNG", maintype="image", subtype="png")

    with pytest.raises(ParseError) as error:
        _ = parse_email(message.as_bytes())
    assert str(error.value) == "no text body"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        pytest.param(
            plain("First line\nsecond", subject=None),
            ParsedEmail("First line", "First line\nsecond", key("First line\nsecond")),
            id="no-subject",
        ),
        pytest.param(plain("Body", subject="Fwd:"), ParsedEmail("Body", "Body", key("Body")), id="prefix-only-subject"),
        pytest.param(
            plain("---------- Forwarded message ---------\nFrom: A <a@example.com>\nSubject: Lost date\n\nText"),
            ParsedEmail(
                "Note",
                "---------- Forwarded message ---------\nFrom: A <a@example.com>\nSubject: Lost date\n\nText",
                key("---------- Forwarded message ---------\nFrom: A <a@example.com>\nSubject: Lost date\n\nText"),
            ),
            id="block-without-date-falls-back",
        ),
        pytest.param(
            plain("---------- Forwarded message ---------\nFrom: A <a@example.com>\nDate: D\n\nText"),
            ParsedEmail(
                "Note",
                "---------- Forwarded message ---------\nFrom: A <a@example.com>\nDate: D\n\nText",
                key("---------- Forwarded message ---------\nFrom: A <a@example.com>\nDate: D\n\nText"),
            ),
            id="block-without-subject-falls-back",
        ),
        pytest.param(
            plain("intro\n----- Forwarded message -----\nDate: D\nSubject: S\nTo: x\n\n\n\nBody  text\n\n\n\nEnd"),
            ParsedEmail("S", "Body text\n\nEnd", key("S\nD")),
            id="block-after-intro",
        ),
        pytest.param(
            plain("---------- Forwarded message ---------\nFrom: A\nDate:\nSubject: S\n\nText"),
            ParsedEmail(
                "Note",
                "---------- Forwarded message ---------\nFrom: A\nDate:\nSubject: S\n\nText",
                key("---------- Forwarded message ---------\nFrom: A\nDate:\nSubject: S\n\nText"),
            ),
            id="empty-date-falls-back",
        ),
    ],
)
def test_parse_email_fallbacks(raw: bytes, expected: ParsedEmail) -> None:
    assert parse_email(raw) == expected


@pytest.mark.parametrize(
    ("subject", "expected"),
    [
        ("Fwd: Weekly", "Weekly"),
        ("FWD: Fw: fwd:Weekly", "Weekly"),
        ("Fw : Weekly", "Weekly"),
        ("Fd: Weekly", "Fd: Weekly"),
        ("Пересл.: Новости", "Новости"),
        ("ПЕРЕСЛ: Новости", "Новости"),
        ("Re: Fwd: Weekly", "Re: Fwd: Weekly"),
        ("Weekly Fwd: notes", "Weekly Fwd: notes"),
        ("  Fwd:   Weekly  ", "Weekly"),
    ],
)
def test_strip_forward_prefix(subject: str, expected: str) -> None:
    assert strip_forward_prefix(subject) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("  a  \t b \r\n\r\n\r\n\r\nc d e  ", "a b\n\nc d e"),
        ("\n\n a \n b \n", "a\nb"),
        ("a\n\nb", "a\n\nb"),
        ("a\n \n \nb", "a\n\nb"),
    ],
)
def test_tidy(text: str, expected: str) -> None:
    assert tidy(text) == expected


@pytest.mark.parametrize(
    "tag", ["blockquote", "div", "h1", "h2", "h3", "h4", "h5", "h6", "hr", "li", "p", "pre", "td", "th", "tr"]
)
def test_block_tags_become_paragraphs(tag: str) -> None:
    assert html_to_text(f"a<{tag}>b</{tag}>c") == "a\n\nb\n\nc"


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        ("a<br>b<br/>c", "a\nb\nc"),
        ("<span>a</span> <b>b</b><a href='x'>c</a>", "a bc"),
        ("a<script>var x = '<p>';</script>b<style>p {}</style>c", "abc"),
        ("a</script>b", "ab"),
        ("&lt;tag&gt; &amp; &#8212; &nbsp;x", "<tag> & — x"),
        ("<html><head><title>T</title></head><body><p>Hi</p></body></html>", "T\n\nHi"),
    ],
)
def test_html_to_text(html: str, expected: str) -> None:
    assert html_to_text(html) == expected
