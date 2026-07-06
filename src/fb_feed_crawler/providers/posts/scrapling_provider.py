"""Scrapling provider (P2): alternative browser engine with anti-bot bypass.

Uses StealthyFetcher to load the page, executes a scroll snippet, and harvests
GraphQL responses from the network. Same shared graph parser as P1.

NOTE — Scrapling is OPT-OUT of the default environment. It requires lxml>=6.1.1
which conflicts with crawl4ai's lxml~=5.3 (see requirements-scrapling.txt).
When Scrapling is not installed, ``health_check`` returns False and the router
skips this provider gracefully, so the chain runs Crawl4AI -> kevinzg.
"""
from __future__ import annotations

from ...logging import log
from ...models import CrawlResult
from .._cookie import fb_domain, parse_cookies_from_text
from ..base import FacebookPostsProvider, ProviderContext
from ..graph import is_feed_payload, parse_feed

# Minimal scroll JS for Scrapling (it exposes page for Playwright via StealthyFetcher).
_SCROLL = """
async (page) => {
    await page.waitForLoadState("networkidle").catch(()=>{});
    let feed = await page.$("[role='feed']");
    let stuck = 0, seen = 0;
    const MAX = __MAX_POSTS__;
    while (seen < MAX) {
        const count = await page.evaluate(() => document.querySelectorAll("[role='article']").length);
        if (count <= seen) {
            stuck++;
            if (stuck > 4) break;
            await page.evaluate(() => {
                const a = document.querySelectorAll("[role='article']");
                if (a.length) a[a.length-1].scrollIntoView({behavior:"smooth", block:"end"});
            });
            await page.waitForTimeout(2000);
            continue;
        }
        stuck = 0;
        await page.evaluate(() => {
            document.querySelectorAll("[role='article'] div[role='button']").forEach(b => {
                if ((b.textContent||"").trim()==="Xem thêm") b.click();
            });
        });
        seen = count;
        await page.waitForTimeout(1000);
    }
    return seen;
}
"""


def _scroll_js(max_posts: int) -> str:
    return _SCROLL.replace("__MAX_POSTS__", str(max_posts))


class ScraplingProvider(FacebookPostsProvider):
    name = "scrapling"
    cost_tier = 1

    async def health_check(self) -> bool:
        try:
            from scrapling import StealthyFetcher  # noqa: F401
            return True
        except Exception:
            return False

    async def fetch_posts(self, ctx: ProviderContext) -> CrawlResult | None:
        try:
            from scrapling.fetchers import StealthyFetcher
        except Exception as exc:
            log.warning("scrapling.import_failed", error=str(exc))
            return None

        result = CrawlResult()
        domain = fb_domain()
        cookies = parse_cookies_from_text(ctx.cookie, domain)

        # network capture hook: accumulate graphql bodies
        graphql_bodies: list = []

        async def on_response(response):
            try:
                url = response.url
                if "/api/graphql/" in url:
                    body = await response.text()
                    if body and is_feed_payload(body):
                        graphql_bodies.append(body)
            except Exception:
                pass

        try:
            page = StealthyFetcher.fetch(
                ctx.target.fb_url,
                headless=True,
                network_idle=True,
                solve_cloudflare=True,
                cookies=cookies,
                page_action=_scroll_js(ctx.max_posts),
                wait_selector="[role='article']",
                on_response=on_response,
            )
            _ = page  # result element tree not needed; we use captured bodies
        except Exception as exc:
            log.warning("scrapling.error", target=ctx.target.fb_url, error=str(exc))
            result.error = str(exc)
            return result

        posts_collected = []
        comments_map: dict[str, list] = {}
        for body in graphql_bodies:
            posts, cm = parse_feed(body)
            posts_collected.extend(posts)
            for pid, clist in cm.items():
                bucket = comments_map.setdefault(pid, [])
                seen = {c.comment_id for c in bucket}
                for c in clist:
                    if c.comment_id not in seen:
                        bucket.append(c)
                        seen.add(c.comment_id)

        by_id = {}
        for p in posts_collected:
            e = by_id.get(p.post_id)
            if e is None:
                by_id[p.post_id] = p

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
        log.info("scrapling.done", target=ctx.target.fb_url, posts=len(result.posts))
        return result
