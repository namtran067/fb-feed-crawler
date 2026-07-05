"""Targets (Page/Group) repository."""
from __future__ import annotations

from datetime import datetime

from ..db import get_pool
from ..models import TargetInfo


class TargetRepository:
    @staticmethod
    async def add(target: TargetInfo) -> int:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """
                INSERT INTO targets (fb_url, fb_type, fb_slug, display_name,
                                     enabled, schedule, max_posts, max_comments)
                VALUES ($1,$2,$3,$4,$5,$6,$7,$8)
                ON CONFLICT (fb_url) DO UPDATE
                  SET fb_type = EXCLUDED.fb_type,
                      fb_slug = EXCLUDED.fb_slug,
                      display_name = EXCLUDED.display_name,
                      enabled = EXCLUDED.enabled,
                      max_posts = EXCLUDED.max_posts,
                      max_comments = EXCLUDED.max_comments,
                      updated_at = NOW()
                RETURNING id
                """,
                target.fb_url,
                target.fb_type,
                target.fb_slug,
                target.display_name,
                target.enabled,
                target.schedule,
                target.max_posts,
                target.max_comments,
            )
        return row["id"] if row else -1

    @staticmethod
    async def list_enabled() -> list[TargetInfo]:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT id, fb_url, fb_type, fb_slug, display_name, enabled,
                          schedule, max_posts, max_comments,
                          last_crawled_at, last_status
                   FROM targets WHERE enabled = TRUE ORDER BY id"""
            )
        return [TargetInfo(**dict(r)) for r in rows]

    @staticmethod
    async def get(target_id: int) -> TargetInfo | None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                """SELECT id, fb_url, fb_type, fb_slug, display_name, enabled,
                          schedule, max_posts, max_comments,
                          last_crawled_at, last_status
                   FROM targets WHERE id = $1""",
                target_id,
            )
        return TargetInfo(**dict(row)) if row else None

    @staticmethod
    async def set_status(target_id: int, status: str, crawled_at: datetime | None = None) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                UPDATE targets
                SET last_status = $2,
                    last_crawled_at = COALESCE($3, last_crawled_at),
                    updated_at = NOW()
                WHERE id = $1
                """,
                target_id,
                status,
                crawled_at,
            )

    @staticmethod
    async def remove(target_id: int) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute("DELETE FROM targets WHERE id = $1", target_id)
