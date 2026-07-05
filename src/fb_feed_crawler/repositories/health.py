"""provider_health repository — persists circuit-breaker state across restarts."""
from __future__ import annotations

from ..db import get_pool


class ProviderHealthRepository:
    @staticmethod
    async def load_all() -> dict[str, dict]:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT provider, state, ok, fail, last_error, updated_at FROM provider_health"
            )
        return {r["provider"]: dict(r) for r in rows}

    @staticmethod
    async def save(
        provider: str,
        state: str,
        ok: int,
        fail: int,
        last_error: str | None = None,
    ) -> None:
        pool = await get_pool()
        async with pool.acquire() as conn:
            await conn.execute(
                """
                INSERT INTO provider_health (provider, state, ok, fail, last_error, updated_at)
                VALUES ($1,$2,$3,$4,$5, NOW())
                ON CONFLICT (provider) DO UPDATE
                  SET state = EXCLUDED.state,
                      ok = EXCLUDED.ok,
                      fail = EXCLUDED.fail,
                      last_error = EXCLUDED.last_error,
                      updated_at = NOW()
                """,
                provider,
                state,
                ok,
                fail,
                last_error[:500] if last_error else None,
            )

    @staticmethod
    async def snapshot() -> list[dict]:
        pool = await get_pool()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT provider, state, ok, fail, last_error, updated_at FROM provider_health ORDER BY provider"
            )
        return [dict(r) for r in rows]
