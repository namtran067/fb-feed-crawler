"""ProviderRouter: runs the fallback chain, returns first successful result."""
from __future__ import annotations

from ..logging import log
from ..models import CrawlResult
from .base import FacebookPostsProvider, ProviderContext
from .health_registry import HealthRegistry


class ProviderRouter:
    def __init__(self, providers: list[FacebookPostsProvider], health: HealthRegistry):
        # Cheapest first; Crawl4AI(0) -> Scrapling(1) -> kevinzg(2)
        self.providers = sorted(providers, key=lambda p: p.cost_tier)
        self.health = health

    async def run(self, ctx: ProviderContext) -> CrawlResult:
        result = CrawlResult()
        last_error = ""

        for provider in self.providers:
            if not self.health.breaker(provider.name).allow():
                log.info("router.skip_open_circuit", provider=provider.name)
                continue

            try:
                res = await provider.fetch_posts(ctx)
            except Exception as exc:  # never let one provider kill the chain
                res = None
                last_error = f"{provider.name}: {exc}"
                log.warning("router.provider_exception", provider=provider.name, error=str(exc))

            if res and not res.access_denied and (res.posts or res.error == ""):
                # Success: got posts OR a clean "no posts" result.
                if res.posts:
                    await self.health.record_success(provider.name)
                    res.provider_used = provider.name
                    log.info(
                        "router.success",
                        provider=provider.name,
                        posts=len(res.posts),
                        target=ctx.target.fb_url,
                    )
                    return res
                # empty-but-not-error: still counts as success, try no further
                if not res.blocked:
                    await self.health.record_success(provider.name)
                    res.provider_used = provider.name
                    return res

            # failure path
            err = res.error if res and res.error else last_error
            if res and res.access_denied:
                # structural block (membership/removed) — don't punish provider,
                # but stop the chain: no other provider will do better.
                result.access_denied = True
                result.error = res.error or "access_denied"
                result.provider_used = provider.name
                return result
            if res and res.blocked:
                await self.health.record_failure(provider.name, "blocked")
            else:
                await self.health.record_failure(provider.name, err)

        result.error = last_error or "all providers exhausted"
        return result
