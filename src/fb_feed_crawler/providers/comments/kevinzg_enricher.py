"""Backfill missing comments using kevinzg (its strongest capability).

After the posts provider chain has run, some posts may have few/no comments
(especially when served by Crawl4AI/Scrapling which only capture whatever the
initial GraphQL response contained). This enricher fetches comments by post
URL via kevinzg's get_posts(post_urls=[...], options={'comments': N}).
"""
from __future__ import annotations

import asyncio

from ...logging import log
from ...models import CommentData, CrawledPost
from .._cookie import fb_domain


def _scrape_comments(post_url: str, cookie: str, max_comments: int):
    import os
    import tempfile

    from facebook_scraper import get_posts

    cookie_path = None
    if cookie:
        fd, cookie_path = tempfile.mkstemp(suffix=".txt")
        with os.fdopen(fd, "w") as f:
            f.write(_netscape(cookie))
    try:
        gen = get_posts(
            post_urls=[post_url],
            cookies=cookie_path,
            options={"comments": max_comments, "allow_extra_requests": False},
        )
        post = next(gen, None)
        return post.get("comments_full") if post else None
    finally:
        if cookie_path and os.path.exists(cookie_path):
            os.remove(cookie_path)


def _netscape(cookie_text: str) -> str:
    lines = ["# Netscape HTTP Cookie File", ""]
    for part in cookie_text.split(";"):
        part = part.strip()
        if "=" not in part:
            continue
        name, val = part.split("=", 1)
        lines.append(f".facebook.com\tTRUE\t/\tFALSE\t0\t{name.strip()}\t{val.strip()}")
    return "\n".join(lines)


class KevinzgCommentsEnricher:
    name = "kevinzg_comments"

    def __init__(self, max_comments: int = 100):
        self.max_comments = max_comments

    async def enrich(self, posts: list[CrawledPost], cookie: str) -> list[CrawledPost]:
        """Fetch comments for posts that currently have none."""
        to_enrich = [p for p in posts if p.url and len(p.comments) == 0]
        if not to_enrich:
            return posts

        for p in to_enrich:
            try:
                raw_comments = await asyncio.to_thread(
                    _scrape_comments, p.url, cookie, self.max_comments
                )
            except Exception as exc:
                log.debug("enricher.skip", post_id=p.post_id, error=str(exc))
                continue

            if not raw_comments:
                continue
            existing = {c.comment_id for c in p.comments}
            for c in raw_comments[: self.max_comments]:
                cid = str(c.get("comment_id") or "")
                if not cid or cid in existing:
                    continue
                p.comments.append(
                    CommentData(
                        comment_id=cid,
                        post_id=p.post_id,
                        author_id=str(c.get("commenter_id") or "") or None,
                        author_name=c.get("commenter_name"),
                        text=c.get("comment_text") or "",
                        reaction_count=int(c.get("comment_reaction_count") or 0),
                    )
                )
                for r in c.get("replies") or []:
                    rid = str(r.get("comment_id") or "")
                    if rid and rid not in existing:
                        p.comments.append(
                            CommentData(
                                comment_id=rid,
                                post_id=p.post_id,
                                parent_comment_id=cid,
                                author_id=str(r.get("commenter_id") or "") or None,
                                author_name=r.get("commenter_name"),
                                text=r.get("comment_text") or "",
                                reaction_count=int(r.get("comment_reaction_count") or 0),
                            )
                        )
                        existing.add(rid)
        log.info("enricher.done", enriched=sum(1 for p in to_enrich if p.comments))
        return posts
