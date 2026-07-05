"""Structured logging via structlog with a plain stdout fallback."""
from __future__ import annotations

import logging
import sys

try:
    import structlog
    _HAS_STRUCTLOG = True
except ImportError:  # pragma: no cover
    _HAS_STRUCTLOG = False

from .config import settings


def _configure_stdlib() -> None:
    logging.basicConfig(
        level=getattr(logging, settings.log_level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )


def get_logger(name: str = "fb_feed_crawler"):
    if not _HAS_STRUCTLOG:
        _configure_stdlib()
        return logging.getLogger(name)

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso"),
            structlog.dev.ConsoleRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, settings.log_level.upper(), logging.INFO)
        ),
        cache_logger_on_first_use=True,
    )
    return structlog.get_logger(name)


log = get_logger()
