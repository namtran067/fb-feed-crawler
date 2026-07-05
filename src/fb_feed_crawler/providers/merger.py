"""Merge posts from multiple partial sources (dedup by post_id)."""
from __future__ import annotations

from ..models import CrawledPost


def _better(a, b):
    """Return the 'richer' of two values (longer text / larger number / non-null)."""
    if a is None and b is None:
        return None
    if a is None:
        return b
    if b is None:
        return a
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return max(a, b)
    return a if len(str(a)) >= len(str(b)) else b


def merge_posts(*sources: list[CrawledPost]) -> list[CrawledPost]:
    """Union posts from multiple sources, deduplicating by post_id.

    For a shared post_id, fields are merged best-effort (non-empty wins, larger
    counts win, comments/media are unioned by id/url).
    """
    merged: dict[str, CrawledPost] = {}
    for src in sources:
        for p in src:
            if not p.post_id:
                continue
            existing = merged.get(p.post_id)
            if existing is None:
                merged[p.post_id] = p
                continue
            existing.url = _better(existing.url, p.url)
            existing.text = existing.text or p.text
            existing.created_time = existing.created_time or p.created_time
            existing.author_id = existing.author_id or p.author_id
            existing.author_name = existing.author_name or p.author_name
            existing.reaction_count = max(existing.reaction_count, p.reaction_count)
            existing.comment_count = max(existing.comment_count, p.comment_count)
            existing.share_count = max(existing.share_count, p.share_count)
            existing.is_memory = existing.is_memory or p.is_memory
            # merge reactions dict
            for k, v in p.reactions.items():
                existing.reactions[k] = max(existing.reactions.get(k, 0), v)
            # union media by url
            seen_urls = {m.url for m in existing.media}
            for m in p.media:
                if m.url not in seen_urls:
                    existing.media.append(m)
                    seen_urls.add(m.url)
            # union comments by comment_id
            seen_cids = {c.comment_id for c in existing.comments}
            for c in p.comments:
                if c.comment_id not in seen_cids:
                    existing.comments.append(c)
                    seen_cids.add(c.comment_id)
    return list(merged.values())
