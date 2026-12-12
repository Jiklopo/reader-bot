from dataclasses import dataclass

from trafilatura import bare_extraction
from trafilatura.settings import Document


@dataclass(frozen=True)
class Extracted:
    title: str
    text: str


class ExtractError(Exception):
    pass


def extract(html: bytes, url: str) -> Extracted:
    document = bare_extraction(html, with_metadata=True)
    if not isinstance(document, Document) or not document.text:
        raise ExtractError(f"no article text at {url}")
    return Extracted(title=(document.title or "").strip(), text=document.text)
