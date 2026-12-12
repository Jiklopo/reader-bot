from datetime import datetime
from typing import Literal

from sqlalchemy import BigInteger, ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from reader.core.db import Base, UTCDateTime, utcnow

type Source = Literal["http", "email", "telegram"]
type ProcessingStatus = Literal["pending", "done", "failed"]
type Status = Literal["unread", "read", "deleted"]


class Article(Base):
    __tablename__ = "articles"
    __table_args__: tuple[UniqueConstraint, Index] = (
        UniqueConstraint("user_id", "dedup_key"),
        Index("ix_articles_user_id_status_queued_at", "user_id", "status", "queued_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    source: Mapped[Source] = mapped_column(String(16))
    dedup_key: Mapped[str] = mapped_column(Text)
    url: Mapped[str | None] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    content: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    processing_status: Mapped[ProcessingStatus] = mapped_column(String(16), default="pending")
    status: Mapped[Status] = mapped_column(String(16), default="unread")
    queued_at: Mapped[datetime] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    read_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    deleted_at: Mapped[datetime | None] = mapped_column(UTCDateTime)
    telegraph_url: Mapped[str | None] = mapped_column(Text)
    status_chat_id: Mapped[int | None] = mapped_column(BigInteger)
    status_message_id: Mapped[int | None] = mapped_column(BigInteger)
