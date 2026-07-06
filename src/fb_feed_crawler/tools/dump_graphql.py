"""Utility: capture & dump a real Facebook GraphQL response for parser tuning.

When the parser misses fields, run this against a real Page to save the raw
network payloads to disk. Inspect them, then adjust providers/graph/__init__.py.

Usage:
    export FBFC_TEST_COOKIE="xs=...;c_user=..."
    export FBFC_TEST_PAGE="https://www.facebook.com/SomePage"
    python -m fb_feed_crawler.tools.dump_graphql out_dir

Then look at out_dir/*.json — feed payloads contain "timeline_list_feed_units"
or "Story" nodes. Paste a representative one into tests/test_core.py to drive
parser regression tests.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path


async def main(out_dir: str) -> None:
    cookie = os.getenv("FBFC_TEST_COOKIE", "")
    url = os.getenv("FBFC_TEST_PAGE") or os.getenv("TARGET_URL", "")
    if not (cookie and url):
        print("Set FBFC_TEST_COOKIE and FBFC_TEST_PAGE first.")
        sys.exit(2)

    from crawl4ai import AsyncWebCrawler, BrowserConfig, CrawlerRunConfig
    from fb_feed_crawler.js_code import build_scroll_js
    from fb_feed_crawler.providers._cookie import fb_domain, parse_cookies_from_text

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    browser_config = BrowserConfig(
        headless=False,  # visible helps if FB challenges
        cookies=parse_cookies_from_text(cookie, fb_domain()),
        verbose=False,
        light_mode=True,
    )
    run_config = CrawlerRunConfig(
        js_code=build_scroll_js(int(os.getenv("FBFC_TEST_MAX_POSTS", "5"))),
        capture_network_requests=True,
        exclude_all_images=True,
        only_text=True,
        verbose=False,
    )

    async with AsyncWebCrawler(config=browser_config) as crawler:
        res = await crawler.arun(url=url, config=run_config)

    net = getattr(res, "network_requests", None) or []
    saved = 0
    for req in net:
        if not isinstance(req, dict) or "/api/graphql/" not in req.get("url", ""):
            continue
        body = req.get("response_body") or req.get("body")
        if body is None:
            continue
        try:
            s = body if isinstance(body, str) else json.dumps(body)
        except Exception:
            continue
        if ("timeline_list_feed_units" in s) or ("__typename\":\"Story\"" in s) or ("group_feed_units" in s):
            p = out / f"feed_{saved:03d}.json"
            p.write_text(s, encoding="utf-8")
            saved += 1
    print(f"Saved {saved} feed GraphQL payloads to {out}/")
    if saved == 0:
        print("No feed payloads captured. Check cookie / page accessibility.")


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "reports/graphql_dump"
    asyncio.run(main(out))
