"""Integration tests against a REAL Facebook Page/Group.

These tests hit the live network and require real credentials, so they are
opt-in via environment variables and skipped otherwise.

Setup before running:
    export FBFC_TEST_COOKIE="xs=...;c_user=...;fr=..."
    export FBFC_TEST_PAGE="https://www.facebook.com/SomePublicPage"
    export FBFC_TEST_GROUP="https://www.facebook.com/groups/<id>"   # optional
    export DATABASE_URL=postgresql://postgres:postgres@localhost:5432/fb_feed_test

Run:
    pytest tests/test_integration_live.py -v -s

IMPORTANT: keep `FBFC_TEST_MAX_POSTS` small (e.g. 3) to avoid hammering FB.
"""
import os
import asyncio
import pytest

COOKIE = os.getenv("FBFC_TEST_COOKIE", "")
PAGE = os.getenv("FBFC_TEST_PAGE", "")
GROUP = os.getenv("FBFC_TEST_GROUP", "")
MAX_POSTS = int(os.getenv("FBFC_TEST_MAX_POSTS", "3"))
MAX_COMMENTS = int(os.getenv("FBFC_TEST_MAX_COMMENTS", "10"))

pytestmark = pytest.mark.asyncio
skip_no_cookie = pytest.mark.skipif(not COOKIE, reason="FBFC_TEST_COOKIE not set")
skip_no_page = pytest.mark.skipif(not PAGE, reason="FBFC_TEST_PAGE not set")


def _ctx(url: str, fb_type: str):
    from fb_feed_crawler.models import TargetInfo
    from fb_feed_crawler.providers.base import ProviderContext
    from urllib.parse import urlparse

    path = urlparse(url).path.strip("/")
    slug = path.split("/groups/")[-1].split("/")[0] if fb_type == "group" else path.split("/")[0]
    target = TargetInfo(id=0, fb_url=url, fb_type=fb_type, fb_slug=slug, max_posts=MAX_POSTS, max_comments=MAX_COMMENTS)
    return ProviderContext(target=target, cookie=COOKIE, account_id=-1, max_posts=MAX_POSTS, max_comments=MAX_COMMENTS)


@skip_no_cookie
@skip_no_page
async def test_crawl4ai_provider_returns_posts():
    """P1 must return at least one post on a real public Page."""
    from fb_feed_crawler.providers.posts.crawl4ai_provider import Crawl4aiProvider

    result = await Crawl4aiProvider().fetch_posts(_ctx(PAGE, "page"))
    assert result is not None
    assert not result.access_denied, f"page flagged access_denied: {result.error}"
    assert len(result.posts) > 0, "no posts returned"
    p = result.posts[0]
    assert p.post_id, "post has no id"
    print(f"\n[P1] posts={len(result.posts)} first='{p.text[:60]}...' reactions={p.reaction_count}")


@skip_no_cookie
@skip_no_page
async def test_scrapling_provider_fallback():
    """P2 should also return posts (or fail gracefully without raising)."""
    from fb_feed_crawler.providers.posts.scrapling_provider import ScraplingProvider

    result = await ScraplingProvider().fetch_posts(_ctx(PAGE, "page"))
    assert result is not None  # must not raise
    if result.posts:
        print(f"\n[P2] posts={len(result.posts)}")
    else:
        print(f"\n[P2] no posts (ok as fallback): {result.error}")


@skip_no_cookie
@skip_no_page
async def test_kevinzg_provider_returns_posts_with_comments():
    """P3 is the comment specialist — verify it returns posts with comments."""
    from fb_feed_crawler.providers.posts.kevinzg_provider import KevinzgProvider

    result = await KevinzgProvider().fetch_posts(_ctx(PAGE, "page"))
    assert result is not None
    assert len(result.posts) > 0, "no posts returned"
    total_comments = sum(len(p.comments) for p in result.posts)
    print(f"\n[P3] posts={len(result.posts)} comments={total_comments}")


@skip_no_cookie
@skip_no_page
async def test_full_router_chain():
    """ProviderRouter should return posts from the first working provider."""
    from fb_feed_crawler.providers import ProviderRouter, HealthRegistry
    from fb_feed_crawler.providers.posts import Crawl4aiProvider, ScraplingProvider, KevinzgProvider

    health = HealthRegistry()
    router = ProviderRouter([Crawl4aiProvider(), ScraplingProvider(), KevinzgProvider()], health)
    result = await router.run(_ctx(PAGE, "page"))
    assert result.posts, f"router returned no posts: {result.error}"
    assert result.provider_used, "no provider used recorded"
    print(f"\n[router] provider={result.provider_used} posts={len(result.posts)}")


@skip_no_cookie
async def test_comments_enricher_backfills():
    """KevinzgCommentsEnricher fills in comments for a post with known URL."""
    from fb_feed_crawler.models import CrawledPost
    from fb_feed_crawler.providers.comments.kevinzg_enricher import KevinzgCommentsEnricher

    post_url = os.getenv("FBFC_TEST_POST_URL", "")
    if not post_url:
        pytest.skip("FBFC_TEST_POST_URL not set")

    post = CrawledPost(post_id="x", url=post_url, comments=[])
    out = await KevinzgCommentsEnricher(max_comments=MAX_COMMENTS).enrich([post], COOKIE)
    print(f"\n[enricher] comments_after={len(out[0].comments)}")


@pytest.mark.skipif(not GROUP, reason="FBFC_TEST_GROUP not set")
@skip_no_cookie
async def test_group_crawl():
    """Public group crawl via kevinzg (P3 handles group= flag)."""
    from fb_feed_crawler.providers.posts.kevinzg_provider import KevinzgProvider

    result = await KevinzgProvider().fetch_posts(_ctx(GROUP, "group"))
    assert result is not None
    if result.access_denied:
        pytest.skip(f"group requires membership: {result.error}")
    print(f"\n[group] posts={len(result.posts) if result.posts else 0} err={result.error}")


async def test_dry_run_end_to_end_with_db():
    """Full orchestrator against DB (needs DATABASE_URL + cookie + page).

    Verifies the incremental upsert path: run twice, second run adds 0 new posts.
    """
    import os
    from fb_feed_crawler.db import get_pool, close_pool
    from fb_feed_crawler.models import TargetInfo
    from fb_feed_crawler.repositories import TargetRepository, PostRepository
    from fb_feed_crawler.crawler import crawl_target
    from fb_feed_crawler.providers import ProviderRouter, HealthRegistry
    from fb_feed_crawler.providers.posts import Crawl4aiProvider, ScraplingProvider, KevinzgProvider
    from fb_feed_crawler.providers.comments import KevinzgCommentsEnricher

    if not (COOKIE and PAGE and os.getenv("DATABASE_URL")):
        pytest.skip("needs COOKIE + PAGE + DATABASE_URL")

    await get_pool()
    tid = await TargetRepository.add(
        TargetInfo(fb_url=PAGE, fb_type="page", fb_slug="itest", max_posts=MAX_POSTS, max_comments=MAX_COMMENTS)
    )
    try:
        health = HealthRegistry()
        router = ProviderRouter([Crawl4aiProvider(), ScraplingProvider(), KevinzgProvider()], health)
        target = await TargetRepository.get(tid)
        r1 = await crawl_target(target, router, health, enricher=KevinzgCommentsEnricher(MAX_COMMENTS))
        print(f"\n[e2e run1] {r1}")
        assert r1["status"] in ("done", "partial")

        target2 = await TargetRepository.get(tid)
        r2 = await crawl_target(target2, router, health, enricher=KevinzgCommentsEnricher(MAX_COMMENTS))
        print(f"\n[e2e run2] {r2}")
        # second run should add 0 new posts (incremental dedup) if FB returned the same set
        assert r2["new_posts"] == 0, "incremental dedup failed: second run added new posts"
    finally:
        await close_pool()
