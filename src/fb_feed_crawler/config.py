"""Centralised configuration loaded from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

from dotenv import load_dotenv

load_dotenv()


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class Settings:
    database_url: str = field(default_factory=lambda: os.getenv("DATABASE_URL", ""))

    daily_cron_hour: int = field(default_factory=lambda: _int("DAILY_CRON_HOUR", 2))
    daily_cron_minute: int = field(default_factory=lambda: _int("DAILY_CRON_MINUTE", 0))
    schedule_tz: str = field(default_factory=lambda: os.getenv("SCHEDULE_TZ", "Asia/Ho_Chi_Minh"))

    max_concurrent_targets: int = field(default_factory=lambda: _int("MAX_CONCURRENT_TARGETS", 3))
    default_max_posts: int = field(default_factory=lambda: _int("DEFAULT_MAX_POSTS", 50))
    default_max_comments: int = field(default_factory=lambda: _int("DEFAULT_MAX_COMMENTS", 100))
    crawl_stuck_limit: int = field(default_factory=lambda: _int("CRAWL_STUCK_LIMIT", 15))

    cookie_text: str = field(default_factory=lambda: os.getenv("COOKIE_TEXT", ""))
    account_fail_threshold: int = field(default_factory=lambda: _int("ACCOUNT_FAIL_THRESHOLD", 10))
    account_rest_hours: int = field(default_factory=lambda: _int("ACCOUNT_REST_HOURS", 24))

    cb_fail_threshold: int = field(default_factory=lambda: _int("CB_FAIL_THRESHOLD", 3))
    cb_cooldown_sec: int = field(default_factory=lambda: _int("CB_COOLDOWN_SEC", 300))

    bearer_token: str = field(default_factory=lambda: os.getenv("BEARER_TOKEN", ""))
    api_host: str = field(default_factory=lambda: os.getenv("API_HOST", "0.0.0.0"))
    api_port: int = field(default_factory=lambda: _int("API_PORT", 8080))

    sentry_dsn: str = field(default_factory=lambda: os.getenv("SENTRY_DSN", ""))
    log_level: str = field(default_factory=lambda: os.getenv("LOG_LEVEL", "INFO"))


settings = Settings()
