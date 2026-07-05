"""Worker process: APScheduler daily cron + async target queue + crash recovery.

Run as:  python -m fb_feed_crawler.scheduler.worker
"""
from __future__ import annotations

import asyncio
import signal
import sys

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from ..config import settings
from ..db import close_pool, get_pool
from ..logging import log
from ..repositories import RunRepository, TargetRepository
from ..crawler import crawl_target
from ..providers import HealthRegistry, ProviderRouter
from ..providers.comments import KevinzgCommentsEnricher
from ..providers.posts import Crawl4aiProvider, ScraplingProvider, KevinzgProvider


async def _build_router(health: HealthRegistry) -> ProviderRouter:
    candidates = [Crawl4aiProvider(), ScraplingProvider(), KevinzgProvider()]
    available = []
    for p in candidates:
        try:
            if await p.health_check():
                available.append(p)
        except Exception:
            pass
    if not available:
        log.warning("worker.no_providers_available")
        available = candidates
    else:
        log.info("worker.providers", names=[p.name for p in available])
    return ProviderRouter(available, health)


async def _crawl_all_targets() -> None:
    """One daily run: load enabled targets, crawl concurrently under a semaphore."""
    log.info("worker.daily_run_start")
    health = HealthRegistry()
    await health.load()
    router = await _build_router(health)
    enricher = KevinzgCommentsEnricher(max_comments=settings.default_max_comments)

    targets = await TargetRepository.list_enabled()
    if not targets:
        log.info("worker.no_targets")
        return

    sem = asyncio.Semaphore(settings.max_concurrent_targets)

    async def _one(t):
        async with sem:
            try:
                await crawl_target(t, router, health, enricher=enricher)
            except Exception as exc:
                log.exception("worker.target_failed", target=t.fb_url, error=str(exc))

    await asyncio.gather(*[_one(t) for t in targets])
    log.info("worker.daily_run_done", targets=len(targets))


async def run_worker() -> None:
    # DB pool + crash recovery
    await get_pool()
    stuck = await RunRepository.recover_stuck()
    if stuck:
        log.info("worker.recovered_runs", count=stuck)

    trigger = CronTrigger(
        hour=settings.daily_cron_hour,
        minute=settings.daily_cron_minute,
        timezone=settings.schedule_tz,
    )
    scheduler = AsyncIOScheduler(timezone=settings.schedule_tz)
    scheduler.add_job(_crawl_all_targets, trigger, id="daily_crawl", max_instances=1, coalesce=True)
    scheduler.start()
    log.info(
        "worker.scheduler_started",
        cron=f"{settings.daily_cron_hour:02d}:{settings.daily_cron_minute:02d}",
        tz=settings.schedule_tz,
    )

    # graceful shutdown
    stop = asyncio.Event()

    def _stop(*_):
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop = asyncio.get_running_loop()
            loop.add_signal_handler(sig, _stop)
        except NotImplementedError:
            signal.signal(sig, lambda *_: stop.set())

    # Run once on startup if RUN_ON_START env is set (useful for first-time backfill)
    import os
    if os.getenv("RUN_ON_START"):
        log.info("worker.run_on_start")
        await _crawl_all_targets()

    await stop.wait()
    log.info("worker.stopping")
    scheduler.shutdown(wait=False)
    await close_pool()


def main() -> None:
    try:
        asyncio.run(run_worker())
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
