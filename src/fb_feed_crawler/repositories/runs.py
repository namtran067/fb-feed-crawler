"""crawl_runs repository — tracks each per-target run + crash recovery."""
from __future__ import annotations

from datetime import datetime, timezone

from ..db import get_pool


class RunRepository:
    @staticmethod
    async def create(target_id: int, attempt: int = 0) -> int:
        pool = await get_pool()
        async with pool.acquire() as conn:
            return await conn.fetchval(
                """
                INSERT INTO crawl_runs (target_id, status, attempt, started_at)
                VALUES ($1, 'running', $2, NOW())
                RETURNING id
                """,
                target_id,
                attempt,
            )

    @staticmethod
    async def mark(
        run_id: int,
        status: str,
        *,
        provider_used: str | None = None,
        account_id: int | None = None,
        posts_new: int | None = None,
        posts_total: int | None = None,
        comments_new: int | None = None,
        error: str | None = None,
    ) -> None:
        pool = await get_pool()
        sets = ["status = $2", "finished_at = NOW()"]
        params: list = [run_id, status]
        idx = 3
        for col, val in [
            ("provider_used", provider_used),
            ("account_id", account_id),
            ("posts_new", posts_new),
            ("posts_total", posts_total),
            ("comments_new", comments_new),
            ("error", error[:500] if error else None),
        ]:
            if val is not None:
                sets.append(f"{col} = ${idx}")
                params.append(val)
                idx += 1
        async with pool.acquire() as conn:
            await conn.execute(
                f"UPDATE crawl_runs SET {', '.join(sets)} WHERE id = $1",
                *params,
            )

    @staticmethod
    async def recover_stuck() -> int:
        """On worker startup, reset runs left in 'running' from a crash back to re-runnable.
        We simply mark them errored so the daily scheduler picks targets by last_status instead."""
        pool = await get_pool()
        async with pool.acquire() as conn:
            result = await conn.execute(
                """
                UPDATE crawl_runs
                SET status = 'error', error = 'interrupted (worker restart)',
                    finished_at = NOW()
                WHERE status = 'running'
                """
            )
        # asyncpg returns something like "UPDATE 3"
        try:
            return int(result.split()[-1])
        except Exception:
            return 0

    @staticmethod
    async def recent(limit: int = 50) -> list[dict]:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """
                SELECT r.id, r.target_id, t.fb_url, t.display_name,
                       r.status, r.provider_used, r.posts_new, r.posts_total,
                       r.comments_new, r.error, r.started_at, r.finished_at
                FROM crawl_runs r
                JOIN targets t ON t.id = r.target_id
                ORDER BY r.started_at DESC
                LIMIT $1
                """,
                limit,
            )
        return [dict(r) for r in rows]
