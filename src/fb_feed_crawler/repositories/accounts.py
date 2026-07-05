"""Cookie/account pool repository with health scoring + rotation."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from ..db import get_pool
from ..config import settings
from ..logging import log


class AccountRepository:
    @staticmethod
    async def add(label: str, cookie_text: str) -> int:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO accounts (label, cookie_text) VALUES ($1, $2)
                ON CONFLICT DO NOTHING
                RETURNING id
                """,
                label,
                cookie_text,
            )
            # If duplicate label path is needed later; for now simple insert.
            if row:
                return row["id"]
            return -1

    @staticmethod
    async def upsert_by_label(label: str, cookie_text: str) -> int:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO accounts (label, cookie_text)
                VALUES ($1, $2)
                ON CONFLICT (label) DO UPDATE
                  SET cookie_text = EXCLUDED.cookie_text,
                      health_score = 100,
                      status = 'active',
                      resting_until = NULL,
                      fail_count = 0,
                      last_error = NULL,
                      updated_at = NOW()
                RETURNING id
                """,
                label,
                cookie_text,
            )
        return row["id"] if row else -1

    @staticmethod
    async def list_all() -> list[dict]:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT id, label, health_score, status, last_used_at,
                          resting_until, ok_count, fail_count, last_error,
                          updated_at
                   FROM accounts ORDER BY id"""
            )
        return [dict(r) for r in rows]

    @staticmethod
    async def get_cookie(account_id: int) -> str | None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT cookie_text FROM accounts WHERE id = $1", account_id
            )
        return row["cookie_text"] if row else None

    @staticmethod
    async def acquire() -> tuple[int, str] | None:
        """
        Pick the healthiest available account, mark it used, return (id, cookie).
        Accounts with status='resting' whose resting_until has passed are reactivated.
        Falls back to env COOKIE_TEXT with id=-1 if pool empty.
        """
        pool = await get_pool()
        async with pool.acquire() as conn:
            # Wake up accounts whose rest period expired
            await conn.execute(
                """
                UPDATE accounts
                SET status = 'active', resting_until = NULL, updated_at = NOW()
                WHERE status = 'resting' AND resting_until IS NOT NULL
                  AND resting_until <= NOW()
                """
            )
            row = await conn.fetchrow(
                """
                UPDATE accounts
                SET last_used_at = NOW(), ok_count = ok_count, updated_at = NOW()
                WHERE id = (
                    SELECT id FROM accounts
                    WHERE status = 'active' AND health_score > 0
                    ORDER BY health_score DESC, last_used_at NULLS FIRST, id
                    LIMIT 1
                    FOR UPDATE SKIP LOCKED
                )
                RETURNING id, cookie_text
                """
            )
        if row:
            return row["id"], row["cookie_text"]

        if settings.cookie_text:
            log.warning("accounts.empty_fallback_env")
            return -1, settings.cookie_text
        return None

    @staticmethod
    async def record_success(account_id: int) -> None:
        if account_id <= 0:
            return
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE accounts
                SET health_score = LEAST(100, health_score + 1),
                    ok_count = ok_count + 1,
                    status = 'active',
                    updated_at = NOW()
                WHERE id = $1
                """,
                account_id,
            )

    @staticmethod
    async def record_failure(account_id: int, error: str = "") -> None:
        if account_id <= 0:
            return
        threshold = settings.account_fail_threshold
        rest_until = datetime.now(timezone.utc) + timedelta(hours=settings.account_rest_hours)
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE accounts
                SET health_score = GREATEST(0, health_score - 10),
                    fail_count = fail_count + 1,
                    last_error = $2,
                    status = CASE
                        WHEN fail_count + 1 >= $3 THEN 'resting'
                        ELSE status
                    END,
                    resting_until = CASE
                        WHEN fail_count + 1 >= $3 THEN $4
                        ELSE resting_until
                    END,
                    updated_at = NOW()
                WHERE id = $1
                """,
                account_id,
                error[:500],
                threshold,
                rest_until,
            )

    @staticmethod
    async def mark_banned(account_id: int, reason: str = "") -> None:
        if account_id <= 0:
            return
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE accounts
                SET status = 'banned', health_score = 0, last_error = $2, updated_at = NOW()
                WHERE id = $1
                """,
                account_id,
                reason[:500],
            )
