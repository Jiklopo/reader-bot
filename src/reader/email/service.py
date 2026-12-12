from dataclasses import dataclass

from reader.articles.ingestion import Candidate, IngestionService, IngestResult
from reader.core.middleware import UserCtx
from reader.email.parser import ParsedEmail
from reader.users.repository import UserRepository


@dataclass(frozen=True)
class Saved:
    telegram_id: int
    result: IngestResult


def email_candidate(parsed: ParsedEmail) -> Candidate:
    return Candidate(source="email", dedup_key=parsed.dedup_key, url=None, title=parsed.title, content=parsed.content)


class EmailService:
    def __init__(self, users: UserRepository, ingestion: IngestionService) -> None:
        self.users = users
        self.ingestion = ingestion

    async def save(self, recipient: str, sender: str, parsed: ParsedEmail) -> Saved | None:
        user = await self.users.by_secret_address(recipient)
        if user is None or user.email != sender:
            return None
        owner = UserCtx(id=user.id, telegram_id=user.telegram_id, email=user.email)
        return Saved(user.telegram_id, await self.ingestion.ingest(owner, email_candidate(parsed)))
