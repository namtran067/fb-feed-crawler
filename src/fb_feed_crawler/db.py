"""asyncpg connection pool + schema bootstrap."""
from __future__ import annotations

from pathlib import Path

import asyncpg
from asyncpg import Pool

from .config import settings
from .logging import log

_pool: Pool | None = None
_SCHEMA_PATH = Path(__file__).resolve().parents[2] / "sql" / "migrations" / "001_init.sql"


def _database_url() -> str:
    if not settings.database_url:
        raise RuntimeError(
            "DATABASE_URL is not set. Example: "
            "postgresql://postgres:postgres@localhost:5432/fb_feed"
        )
    # asyncpg wants postgresql:// scheme (some envs use postgres://)
    url = settings.database_url
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    return url


async def get_pool() -> Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(
            _database_url(),
            min_size=1,
            max_size=10,
            command_timeout=60,
        )
        await ensure_schema(_pool)
        log.info("db.pool_ready")
    return _pool


async def ensure_schema(pool: Pool) -> None:
    sql = _SCHEMA_PATH.read_text(encoding="utf-8")
    async with pool.acquire() as conn:
        await conn.execute(sql)
    log.info("db.schema_ready", path=str(_SCHEMA_PATH))


async def close_pool() -> None:
    global _pool
    if _pool:
        await _pool.close()
        _pool = None
        log.info("db.pool_closed")
