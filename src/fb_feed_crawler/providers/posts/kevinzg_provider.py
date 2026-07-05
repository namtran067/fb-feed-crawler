"""kevinzg/facebook-scraper provider (P3): mbasic HTML fallback.

Robust against FB UI changes because it uses mbasic.facebook.com. Natively
supports comments. Works for both Pages and (public) Groups via the `group`
flag. Runs the (sync) library in a thread to stay async-safe.
"""
from __future__ import annotations

import asyncio

from ...logging import log
from ...models import CommentData, CrawlResult, MediaItem, SharedPostInfo
from .._cookie import fb_domain
from ..base import FacebookPostsProvider, ProviderContext


def _scrape(target_url: str, cookie: str, fb_type: str, max_posts: int, max_comments: int):
    """Runs in a thread — uses the sync facebook_scraper library."""
    import tempfile
    import os

    from facebook_scraper import get_posts

    # write cookie to a temp file (kevinzg accepts a file path)
    cookie_path = None
    kwargs = {"pages": max_posts, "options": {"comments": max_comments, "allow_extra_requests": False}}
    if cookie:
        fd, cookie_path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w") as f:
            f.write(_to_netscape(cookie))
        kwargs["cookies"] = cookie_path

    group = None
    account = None
    if fb_type == "group":
        # extract group id/slug from URL
        slug = target_url.rstrip("/").split("/groups/")[-1].split("/")[0]
        group = slug
    else:
        account = target_url.rstrip("/").split("facebook.com/")[-1].split("/")[0].split("?")[0]

    try:
        posts_iter = get_posts(group=group, account=account, **kwargs) if group else get_posts(account=account, **kwargs)
        return list(posts_iter)
    finally:
        if cookie_path and os.path.exists(cookie_path):
            os.remove(cookie_path)


def _to_netscape(cookie_text: str) -> str:
    """Convert 'a=b; c=d' into a minimal Netscape cookie file format."""
    lines = ["# Netscape HTTP Cookie File", ""]
    for part in cookie_text.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, val = part.split("=", 1)
        lines.append(f".facebook.com\tTRUE\t/\tFALSE\t0\t{name.strip()}\t{val.strip()}")
    return "\n".join(lines)


class KevinzgProvider(FacebookPostsProvider):
    name = "kevinzg"
    cost_tier = 2

    async def health_check(self) -> bool:
        try:
            import facebook_scraper  # noqa: F401
            return True
        except Exception:
            return False

    async def fetch_posts(self, ctx: ProviderContext) -> CrawlResult | None:
        result = CrawlResult()
        try:
            raw_posts = await asyncio.to_thread(
                _scrape,
                ctx.target.fb_url,
                ctx.cookie,
                ctx.target.fb_type,
                ctx.max_posts,
                ctx.max_comments,
            )
        except Exception as exc:
            log.warning("kevinzg.error", target=ctx.target.fb_url, error=str(exc))
            result.error = str(exc)
            return result

        for rp in raw_posts or []:
            post_id = str(rp.get("post_id") or "")
            if not post_id:
                continue
            media: list[MediaItem] = []
            imgs = rp.get("images") or ([rp["image"]] if rp.get("image") else [])
            for i, u in enumerate(imgs):
                if u:
                    media.append(MediaItem(media_type="image", url=u, position=i))
            if rp.get("video"):
                media.append(MediaItem(media_type="video", url=rp["video"], position=len(media)))

            comments: list[CommentData] = []
            for c in (rp.get("comments_full") or [])[: ctx.max_comments]:
                comments.append(
                    CommentData(
                        comment_id=str(c.get("comment_id") or ""),
                        post_id=post_id,
                        author_id=str(c.get("commenter_id") or "") or None,
                        author_name=c.get("commenter_name"),
                        text=c.get("comment_text") or "",
                        reaction_count=int(c.get("comment_reaction_count") or 0),
                    )
                )
                for r in c.get("replies") or []:
                    comments.append(
                        CommentData(
                            comment_id=str(r.get("comment_id") or ""),
                            post_id=post_id,
                            parent_comment_id=str(c.get("comment_id") or ""),
                            author_id=str(r.get("commenter_id") or "") or None,
                            author_name=r.get("commenter_name"),
                            text=r.get("comment_text") or "",
                            reaction_count=int(r.get("comment_reaction_count") or 0),
                        )
                    )

            shared = None
            if rp.get("shared_post_id") or rp.get("shared_username"):
                shared = SharedPostInfo(
                    id=str(rp.get("shared_post_id") or ""),
                    url=rp.get("shared_post_url"),
                    text=rp.get("shared_text") or "",
                    author_name=rp.get("shared_username"),
                )

            from ...models import CrawledPost

            result.posts.append(
                CrawledPost(
                    post_id=post_id,
                    url=rp.get("post_url"),
                    text=rp.get("text") or rp.get("post_text") or "",
                    created_time=int(rp["time"].timestamp()) if rp.get("time") else None,
                    author_id=str(rp.get("user_id") or "") or None,
                    author_name=rp.get("username"),
                    reactions=rp.get("reactions") or {},
                    reaction_count=int(rp.get("likes") or 0),
                    comment_count=int(rp.get("comments") or 0),
                    share_count=int(rp.get("shares") or 0),
                    shared_post=shared,
                    media=media,
                    comments=comments,
                    source_provider=self.name,
                )
            )

        log.info("kevinzg.done", target=ctx.target.fb_url, posts=len(result.posts))
        return result
