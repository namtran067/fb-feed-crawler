"""HealthRegistry: tracks success/failure per provider, persists circuit state."""
from __future__ import annotations

from collections import defaultdict

from ..logging import log
from ..repositories.health import ProviderHealthRepository
from .circuit_breaker import CircuitBreaker


class HealthRegistry:
    def __init__(self) -> None:
        self.breakers: dict[str, CircuitBreaker] = defaultdict(CircuitBreaker)
        self.stats: dict[str, dict] = defaultdict(lambda: {"ok": 0, "fail": 0, "last_err": ""})
        self._loaded = False

    def breaker(self, name: str) -> CircuitBreaker:
        return self.breakers[name]

    async def load(self) -> None:
        """Restore circuit states + stats from DB on worker startup."""
        try:
            data = await ProviderHealthRepository.load_all()
        except Exception as exc:
            log.warning("health.load_failed", error=str(exc))
            self._loaded = True
            return
        for provider, row in data.items():
            cb = self.breakers[provider]
            cb.state = row.get("state", "closed")
            cb.failures = row.get("fail", 0)
            if cb.state == "open":
                cb.opened_at = 0.0  # will allow a half_open trial soon
            self.stats[provider] = {
                "ok": row.get("ok", 0),
                "fail": row.get("fail", 0),
                "last_err": row.get("last_error") or "",
            }
        self._loaded = True
        log.info("health.loaded", providers=list(data.keys()))

    async def record_success(self, name: str) -> None:
        self.breakers[name].record_success()
        self.stats[name]["ok"] += 1
        await self._persist(name)

    async def record_failure(self, name: str, error: str = "") -> None:
        self.breakers[name].record_failure()
        s = self.stats[name]
        s["fail"] += 1
        s["last_err"] = error[:200]
        await self._persist(name)

    async def _persist(self, name: str) -> None:
        cb = self.breakers[name]
        s = self.stats[name]
        try:
            await ProviderHealthRepository.save(
                provider=name,
                state=cb.state,
                ok=s["ok"],
                fail=s["fail"],
                last_error=s["last_err"],
            )
        except Exception as exc:
            log.warning("health.persist_failed", provider=name, error=str(exc))

    def snapshot(self) -> dict:
        return {
            name: {
                "state": self.breakers[name].state,
                "ok": self.stats[name]["ok"],
                "fail": self.stats[name]["fail"],
                "last_error": self.stats[name]["last_err"],
            }
            for name in set(list(self.breakers.keys()) + list(self.stats.keys()))
        }
