"""Crawl4AI provider (P1): GraphQL interception via a real browser.

Strategy:
  1. open target with cookies + stealth
  2. run the scroll JS to lazy-load feed posts
  3. capture /api/graphql/ network responses
  4. parse them with the shared graph parser
Returns a CrawlResult with posts (and inline comments where available).
"""
from __future__ import annotations

import json

from ...config import settings
from ...js_code import build_scroll_js
from ...logging import log
from ...models import CrawlResult
from .._cookie import fb_domain, parse_cookies_from_text
from ..base import FacebookPostsProvider, ProviderContext
from ..block_check import JS_DETECTION, BlockResult
from ..graph import is_feed_payload, parse_feed


class Crawl4aiProvider(FacebookPostsProvider):
    name = "crawl4ai"
    cost_tier = 0

    async def health_check(self) -> bool:
        try:
            from crawl4ai import AsyncWebCrawler  # noqa: F401
            return True
        except Exception:
            return False

    async def fetch_posts(self, ctx: ProviderContext) -> CrawlResult | None:
        try:
            from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
        except Exception as exc:
            log.warning("crawl4ai.import_failed", error=str(exc))
            return None

        result = CrawlResult()
        domain = fb_domain()
        cookies = parse_cookies_from_text(ctx.cookie, domain)
        browser_config = BrowserConfig(
            headless=True,
            cookies=cookies,
            verbose=False,
            light_mode=True,
        )

        scroll_js = build_scroll_js(ctx.max_posts, settings.crawl_stuck_limit)
        run_config = CrawlerRunConfig(
            js_code=scroll_js,
            capture_network_requests=True,
            exclude_all_images=True,
            only_text=True,
            verbose=False,
        )

        try:
            async with AsyncWebCrawler(config=browser_config) as crawler:
                # 1) access check
                block_cfg = CrawlerRunConfig(
                    js_code=JS_DETECTION,
                    verbose=False,
                    only_text=True,
                    exclude_all_images=True,
                )
                block_res = await crawler.arun(url=ctx.target.fb_url, config=block_cfg)
                js_block = None
                try:
                    jr = block_res.js_execution_result
                    if jr and jr.get("success"):
                        js_block = (jr.get("results") or [None])[0]
                except Exception:
                    pass
                br = BlockResult.from_js(js_block if isinstance(js_block, dict) else None)
                if br:
                    result.blocked = br.blocked
                    result.access_denied = br.access_denied
                    result.error = br.reason or "blocked"
                    log.info("crawl4ai.blocked", target=ctx.target.fb_url, reason=br.reason)
                    return result

                # 2) scroll the feed
                res = await crawler.arun(url=ctx.target.fb_url, config=run_config)

            # 3) parse captured GraphQL responses
            posts_collected = []
            comments_map: dict[str, list] = {}
            net = getattr(res, "network_requests", None) or []
            for req in net:
                if not isinstance(req, dict):
                    continue
                url = req.get("url", "")
                if "/api/graphql/" not in url:
                    continue
                body = req.get("response_body") or req.get("body")
                if body is None:
                    continue
                if not is_feed_payload(body):
                    continue
                posts, cm = parse_feed(body)
                if posts:
                    posts_collected.extend(posts)
                    for pid, clist in cm.items():
                        bucket = comments_map.setdefault(pid, [])
                        seen = {c.comment_id for c in bucket}
                        for c in clist:
                            if c.comment_id not in seen:
                                bucket.append(c)
                                seen.add(c.comment_id)

            # dedup posts by id (parser already dedups but multiple responses may overlap)
            by_id = {}
            for p in posts_collected:
                e = by_id.get(p.post_id)
                if e is None:
                    by_id[p.post_id] = p
                else:
                    # merge inline comments back
                    for c in p.comments:
                        if c.comment_id not in {x.comment_id for x in e.comments}:
                            e.comments.append(c)

            # re-attach merged comments
            for p in by_id.values():
                merged = comments_map.get(p.post_id, []) + p.comments
                seen = set()
                dedup = []
                for c in merged:
                    if c.comment_id not in seen:
                        seen.add(c.comment_id)
                        dedup.append(c)
                p.comments = dedup[: ctx.max_comments]

            result.posts = list(by_id.values())
            log.info(
                "crawl4ai.done",
                target=ctx.target.fb_url,
                posts=len(result.posts),
                comments=sum(len(p.comments) for p in result.posts),
            )
            return result

        except Exception as exc:
            log.warning("crawl4ai.error", target=ctx.target.fb_url, error=str(exc))
            result.error = str(exc)
            return result
