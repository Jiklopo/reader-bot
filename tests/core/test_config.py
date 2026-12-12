from pathlib import Path

import pytest
from pydantic import ValidationError

from tests.conftest import make_settings

DB = Path("unused.db")


def test_webhook_mode_accepts_complete_settings() -> None:
    settings = make_settings(DB, bot_mode="webhook", public_base_url="https://reader.example.test/")

    assert settings.webhook_url == "https://reader.example.test/tg/test-path_0123456789abcdef"
    assert settings.webhook_route == "/tg/test-path_0123456789abcdef"


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"bot_token": ""}, "BOT_TOKEN"),
        ({"anthropic_api_key": ""}, "ANTHROPIC_API_KEY"),
        ({"webhook_secret": ""}, "WEBHOOK_SECRET"),
        ({"webhook_secret": "short_secret_15"}, "WEBHOOK_SECRET"),
        ({"webhook_secret": "a" * 257}, "WEBHOOK_SECRET"),
        ({"webhook_secret": "has space in the secret"}, "WEBHOOK_SECRET"),
        ({"webhook_secret": "secret/with/slash-0123"}, "WEBHOOK_SECRET"),
        ({"webhook_path": ""}, "WEBHOOK_PATH"),
        ({"webhook_path": "short_path_0015"}, "WEBHOOK_PATH"),
        ({"webhook_path": "path/with/slash-0123"}, "WEBHOOK_PATH"),
        ({"public_base_url": ""}, "PUBLIC_BASE_URL"),
        ({"public_base_url": "http://reader.example.test"}, "PUBLIC_BASE_URL"),
        ({"public_base_url": "https://"}, "PUBLIC_BASE_URL"),
    ],
)
def test_webhook_mode_rejects_missing_or_weak_values(overrides: dict[str, str], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        _ = make_settings(DB, bot_mode="webhook", **overrides)


@pytest.mark.parametrize(
    "overrides",
    [
        {"webhook_secret": "a" * 16},
        {"webhook_secret": "A-z_9" * 51 + "x"},
        {"webhook_path": "a" * 16},
        {"webhook_path": "p" * 300},
    ],
)
def test_webhook_mode_accepts_boundary_values(overrides: dict[str, str]) -> None:
    _ = make_settings(DB, bot_mode="webhook", **overrides)


def test_polling_mode_does_not_require_webhook_values() -> None:
    empty = ("bot_token", "webhook_secret", "webhook_path", "public_base_url", "anthropic_api_key", "telegraph_token")
    settings = make_settings(DB, **dict.fromkeys(empty, ""))

    assert settings.bot_mode == "polling"


def test_settings_defaults_and_env(monkeypatch: pytest.MonkeyPatch) -> None:
    from reader.core.config import Settings  # noqa: PLC0415

    monkeypatch.setenv("BOT_TOKEN", "1:ENV")
    monkeypatch.delenv("DATABASE_PATH", raising=False)
    monkeypatch.delenv("BOT_MODE", raising=False)
    settings = Settings()

    assert settings.bot_token.get_secret_value() == "1:ENV"
    assert settings.bot_mode == "polling"
    assert settings.http_port == 8080
    assert settings.database_path == Path("/data/reader.db")
