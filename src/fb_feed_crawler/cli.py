"""Command-line interface.

Examples:
  python -m fb_feed_crawler.cli add-target https://www.facebook.com/some.page
  python -m fb_feed_crawler.cli add-target https://www.facebook.com/groups/123 --type group
  python -m fb_feed_crawler.cli run-now                       # crawl all enabled targets now
  python -m fb_feed_crawler.cli run-now --target 5
  python -m fb_feed_crawler.cli backfill --target 5           # alias for run-now --target
  python -m fb_feed_crawler.cli add-account acc1 --cookie "xs=..;c_user=.."
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from urllib.parse import urlparse

from .config import settings
from .db import close_pool, get_pool
from .logging import log
from .models import TargetInfo
from .repositories import AccountRepository, TargetRepository


def _detect_type(url: str) -> str:
    path = urlparse(url).path.strip("/")
    return "group" if path.startswith("groups/") else "page"


def _slug(url: str) -> str:
    path = urlparse(url).path.strip("/")
    seg = path.split("/")[0] if path else "unknown"
    if seg == "groups":
        parts = path.split("/")
        return parts[1] if len(parts) > 1 else "unknown"
    return seg


async def cmd_add_target(args: argparse.Namespace) -> int:
    await get_pool()
    fb_type = args.type or _detect_type(args.url)
    target = TargetInfo(
        fb_url=args.url,
        fb_type=fb_type,
        fb_slug=_slug(args.url),
        display_name=args.name,
        max_posts=args.max_posts or settings.default_max_posts,
        max_comments=args.max_comments or settings.default_max_comments,
        enabled=not args.disabled,
    )
    tid = await TargetRepository.add(target)
    log.info("cli.target_added", id=tid, url=args.url, type=fb_type)
    await close_pool()
    return 0


async def cmd_add_account(args: argparse.Namespace) -> int:
    await get_pool()
    cookie = args.cookie
    if not cookie and args.cookie_file:
        cookie = open(args.cookie_file, encoding="utf-8").read()
    if not cookie:
        log.error("cli.no_cookie")
        return 2
    aid = await AccountRepository.upsert_by_label(args.label, cookie)
    log.info("cli.account_added", id=aid, label=args.label)
    await close_pool()
    return 0


async def _crawl_one(target: TargetInfo, max_posts_override: int | None = None) -> None:
    from .providers import HealthRegistry, ProviderRouter
    from .providers.comments import KevinzgCommentsEnricher
    from .providers.posts import Crawl4aiProvider, ScraplingProvider, KevinzgProvider
    from .scheduler.worker import _build_router
    from .crawler import crawl_target

    if max_posts_override:
        # one-time deep backfill override — NOT persisted to the target row
        target = target.model_copy(update={"max_posts": max_posts_override})
    health = HealthRegistry()
    await health.load()
    router = await _build_router(health)
    enricher = KevinzgCommentsEnricher(max_comments=settings.default_max_comments)
    await crawl_target(target, router, health, enricher=enricher)


async def cmd_run_now(args: argparse.Namespace) -> int:
    await get_pool()
    if args.target:
        t = await TargetRepository.get(args.target)
        if not t:
            log.error("cli.target_not_found", id=args.target)
            await close_pool()
            return 1
        await _crawl_one(t, max_posts_override=getattr(args, "max_posts", None))
    else:
        from .scheduler.worker import _crawl_all_targets

        await _crawl_all_targets()
    await close_pool()
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fb-feed-crawler", description="FB Page/Group crawler")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add-target", help="Register a Page or Group URL to crawl")
    a.add_argument("url")
    a.add_argument("--type", choices=["page", "group"])
    a.add_argument("--name", help="display name")
    a.add_argument("--max-posts", type=int)
    a.add_argument("--max-comments", type=int)
    a.add_argument("--disabled", action="store_true")
    a.set_defaults(func=cmd_add_target)

    b = sub.add_parser("add-account", help="Add/refresh a Facebook cookie account")
    b.add_argument("label")
    b.add_argument("--cookie", help="raw 'a=b; c=d' cookie string")
    b.add_argument("--cookie-file", help="path to a file containing the cookie")
    b.set_defaults(func=cmd_add_account)

    r = sub.add_parser("run-now", help="Run the crawl immediately")
    r.add_argument("--target", type=int, help="crawl a single target id")
    r.add_argument("--max-posts", type=int, help="one-time override of target max_posts (deep backfill)")
    r.set_defaults(func=cmd_run_now)

    bf = sub.add_parser("backfill", help="Re-crawl a single target (alias)")
    bf.add_argument("--target", type=int, required=True)
    bf.add_argument("--max-posts", type=int, help="one-time override of target max_posts (deep backfill)")
    bf.set_defaults(func=cmd_run_now)

    return p


def main() -> None:
    args = build_parser().parse_args()
    try:
        code = asyncio.run(args.func(args))
    except KeyboardInterrupt:
        code = 130
    sys.exit(code or 0)


if __name__ == "__main__":
    main()
