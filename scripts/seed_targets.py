"""Seed a few public Pages/Groups for first-run testing.

Usage:  python -m scripts.seed_targets
"""
import asyncio
import sys

from fb_feed_crawler.cli import _detect_type, _slug  # noqa: F401
from fb_feed_crawler.db import close_pool, get_pool
from fb_feed_crawler.models import TargetInfo
from fb_feed_crawler.repositories import TargetRepository

SAMPLE = [
    "https://www.facebook.com/JemmiaDiamond",
    "https://www.facebook.com/groups/919191919191919",  # placeholder public group id
]


async def main():
    await get_pool()
    for url in SAMPLE:
        from urllib.parse import urlparse

        t = TargetInfo(fb_url=url, fb_type=_detect_type(url), fb_slug=_slug(url))
        tid = await TargetRepository.add(t)
        print(f"seeded target id={tid} url={url}")
    await close_pool()


if __name__ == "__main__":
    asyncio.run(main())
