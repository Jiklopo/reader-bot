import re
from functools import cache
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

type Env = Literal["dev", "test", "prod"]
type BotMode = Literal["polling", "webhook"]

WEBHOOK_SECRET_RE = re.compile(r"[A-Za-z0-9_-]{16,256}")
WEBHOOK_PATH_RE = re.compile(r"[A-Za-z0-9_-]{16,}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore", frozen=True)

    env: Env = "prod"
    bot_token: SecretStr = SecretStr("")
    bot_mode: BotMode = "polling"
    webhook_secret: SecretStr = SecretStr("")
    webhook_path: SecretStr = SecretStr("")
    public_base_url: str = ""
    http_port: int = 8080
    database_path: Path = Path("/data/reader.db")
    email_domain: str = ""
    anthropic_api_key: SecretStr = SecretStr("")
    anthropic_model: str = "claude-haiku-5-5"
    telegraph_token: SecretStr = SecretStr("")
    telegraph_author: str = "Reader"
    worker_secret: SecretStr = SecretStr("")

    @field_validator("email_domain")
    @classmethod
    def lower_email_domain(cls, value: str) -> str:
        return value.lower()

    @model_validator(mode="after")
    def check_webhook_mode(self) -> Self:
        if self.bot_mode != "webhook":
            return self
        if not self.bot_token.get_secret_value():
            raise ValueError("BOT_TOKEN is required in webhook mode")
        if not self.anthropic_api_key.get_secret_value():
            raise ValueError("ANTHROPIC_API_KEY is required in webhook mode")
        if not WEBHOOK_SECRET_RE.fullmatch(self.webhook_secret.get_secret_value()):
            raise ValueError("WEBHOOK_SECRET must be 16-256 characters of A-Z, a-z, 0-9, _ or -")
        if not WEBHOOK_PATH_RE.fullmatch(self.webhook_path.get_secret_value()):
            raise ValueError("WEBHOOK_PATH must be at least 16 characters of A-Z, a-z, 0-9, _ or -")
        url = urlsplit(self.public_base_url)
        if url.scheme != "https" or not url.hostname:
            raise ValueError("PUBLIC_BASE_URL must be an https URL in webhook mode")
        return self

    @property
    def webhook_route(self) -> str:
        return f"/tg/{self.webhook_path.get_secret_value()}"

    @property
    def webhook_url(self) -> str:
        return self.public_base_url.rstrip("/") + self.webhook_route


@cache
def get_settings() -> Settings:
    return Settings()
