"""Shared GraphQL/JSON-blob parser for Facebook feed responses.

Used by BOTH the Crawl4AI and Scrapling providers so the extraction logic stays
in one place (no drift between providers). Handles:
  - Story/post nodes (timeline_list_feed_units / group feed)
  - Photos / video thumbnails
  - Reaction / comment / share counts
  - Shared posts + throwback memories
  - Inline comment nodes (feedback.comments)

Accepts either a parsed dict/list or a raw JSON string.
"""
from __future__ import annotations

import json
from typing import Any, Iterable

from ...models import (
    CommentData,
    CrawledPost,
    MediaItem,
    SharedPostInfo,
)


def _coerce(obj: Any) -> Any:
    if isinstance(obj, str):
        obj = obj.strip()
        try:
            return json.loads(obj)
        except Exception:
            lines = []
            for line in obj.splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    lines.append(json.loads(line))
                except Exception:
                    pass
            return lines or None
    return obj


def _find_timestamps(node: Any, out: list) -> None:
    """Collect blobs that look like post metadata (have a timestamp key).

    Kept for parity; the real Story detection happens in _walk via __typename.
    """
    if isinstance(node, dict):
        for k in ("publish_time", "creation_time", "subscription_time"):
            if isinstance(node.get(k), (int, float)):
                out.append(node)
                break
        for k in node:
            _find_timestamps(node[k], out)


def _extract_photos(node: Any, urls: list[str]) -> None:
    """Recursively gather image/video thumbnail URLs from a node subtree."""
    if isinstance(node, list):
        for item in node:
            _extract_photos(item, urls)
        return
    if not isinstance(node, dict):
        return

    if node.get("__typename") == "Photo":
        uri = ((node.get("photo_image") or {}).get("uri")) or ((node.get("image") or {}).get("uri"))
        if uri and uri not in urls:
            urls.append(uri)

    ff = node.get("first_frame_thumbnail")
    if isinstance(ff, str) and ff not in urls:
        urls.append(ff)

    pt = node.get("preferred_thumbnail")
    if isinstance(pt, dict):
        uri = (pt.get("image") or {}).get("uri")
        if isinstance(uri, str) and uri not in urls:
            urls.append(uri)

    for key in ("image", "photo_image"):
        img = node.get(key)
        if isinstance(img, dict):
            uri = img.get("uri")
            if isinstance(uri, str) and uri not in urls:
                urls.append(uri)

    for k in node:
        _extract_photos(node[k], urls)


def _extract_counts(node: Any, counts: dict) -> None:
    if isinstance(node, list):
        for item in node:
            _extract_counts(item, counts)
        return
    if not isinstance(node, dict):
        return

    tn = node.get("__typename")
    if tn == "UFIStoryReactActionRenderer":
        rc = ((node.get("feedback") or {}).get("reaction_count") or {}).get("count")
        if isinstance(rc, int):
            counts["reactions"] = rc
    elif tn == "UFIStoryShareActionRenderer":
        sc = ((node.get("feedback") or {}).get("share_count") or {}).get("count")
        if isinstance(sc, int):
            counts["shares"] = sc
    if "comment_rendering_instance" in node:
        cc = ((node.get("comment_rendering_instance") or {}).get("comments") or {}).get("total_count")
        if isinstance(cc, int):
            counts["comments"] = cc

    # Direct count keys on a feedback-like node:
    #   { "reaction_count": {"count": N}, "share_count": {"count": M}, ... }
    rc = node.get("reaction_count")
    if isinstance(rc, dict) and isinstance(rc.get("count"), int):
        counts["reactions"] = max(counts["reactions"], rc["count"])
    sc = node.get("share_count")
    if isinstance(sc, dict) and isinstance(sc.get("count"), int):
        counts["shares"] = max(counts["shares"], sc["count"])
    cc = node.get("comment_count")
    if isinstance(cc, dict) and isinstance(cc.get("count"), int):
        counts["comments"] = max(counts["comments"], cc["count"])
    elif isinstance(cc, int):
        counts["comments"] = max(counts["comments"], cc)

    for k in node:
        _extract_counts(node[k], counts)


def _extract_comments(node: Any, post_id: str, out: list[CommentData], parent_id: str | None = None) -> None:
    """Pull inline comments/replies from feedback structures.

    Looks for nodes shaped like a comment (has id + body/message text + author).
    Replies are detected by recursing into comment.comment_rendering_instance or
    'replies' edges.
    """
    if isinstance(node, list):
        for item in node:
            _extract_comments(item, post_id, out, parent_id)
        return
    if not isinstance(node, dict):
        return

    # A comment-like node: has author + body text + is under a feedback/comments edge
    body = node.get("body") or {}
    text = (body.get("text") if isinstance(body, dict) else "") or ""
    author = node.get("author") or {}
    author_name = author.get("name") if isinstance(author, dict) else None
    author_id = author.get("id") if isinstance(author, dict) else None
    cid = node.get("id")
    is_comment = bool(
        cid
        and (
            ("comment_rendering_instance" in node)
            or (text and author_name)
            or node.get("__typename") in ("Comment", "FeedbackComment")
        )
    )

    if is_comment and cid:
        created = node.get("created_time")
        rc = 0
        fdb = node.get("feedback") or {}
        if isinstance(fdb, dict):
            rc = (fdb.get("reaction_count") or {}).get("count", 0) or 0
            if not created:
                created = (fdb.get("created_time") or {}).get("seconds") or fdb.get("created_time")
        out.append(
            CommentData(
                comment_id=str(cid),
                post_id=post_id,
                parent_comment_id=parent_id,
                author_id=str(author_id) if author_id else None,
                author_name=author_name,
                text=text,
                created_time=int(created) if isinstance(created, (int, float)) else None,
                reaction_count=int(rc or 0),
            )
        )

        # Recurse into replies
        sub = None
        cri = node.get("comment_rendering_instance")
        if isinstance(cri, dict):
            sub = (cri.get("comments") or {}).get("edges") or cri.get("comments")
        replies = node.get("replies")
        if isinstance(replies, dict):
            sub = sub or replies.get("edges")
        if sub:
            _extract_comments(sub, post_id, out, parent_id=str(cid))

    for k in node:
        # don't double-descend into the structures we already handled
        if k in ("attached_story", "feedback", "throwbackStyles", "throwback_styles"):
            # feedback is where comments live — we DO want it but at top level only
            if k == "feedback" and parent_id is None:
                _extract_comments(node[k], post_id, out, parent_id)
            continue
        _extract_comments(node[k], post_id, out, parent_id)


def _extract_shared(node: dict) -> SharedPostInfo | None:
    """Detect shared post or throwback memory."""
    attached = node.get("attached_story")
    if isinstance(attached, dict):
        actors = attached.get("actors") or []
        author_name = actors[0].get("name") if actors else None
        msg = attached.get("message") or {}
        sh_text = msg.get("text", "") if isinstance(msg, dict) else ""
        url = None
        for key in ("permalink_url", "wwwURL", "url"):
            v = attached.get(key)
            if isinstance(v, str) and "facebook.com" in v:
                url = v
                break
        return SharedPostInfo(
            id=str(attached.get("post_id") or attached.get("id") or ""),
            url=url,
            text=sh_text,
            author_name=author_name,
            is_memory=False,
            is_own_post=False,
        )

    # Throwback memory
    for att in node.get("attachments") or []:
        if isinstance(att, dict) and att.get("throwbackStyles") is not None:
            return SharedPostInfo(
                id=str(att.get("id") or node.get("post_id") or ""),
                url="https://www.facebook.com/onthisday/",
                text="[Kỷ niệm]",
                author_name="Kỷ niệm",
                is_memory=True,
                is_own_post=True,
            )
    return None


def _walk(node: Any, stories: dict, comments_by_post: dict[str, list]) -> None:
    if isinstance(node, list):
        for item in node:
            _walk(item, stories, comments_by_post)
        return
    if not isinstance(node, dict):
        return

    # parse nested stringified JSON under "text"
    t = node.get("text")
    if isinstance(t, str):
        for line in t.splitlines():
            line = line.strip()
            if line.startswith("{") or line.startswith("["):
                try:
                    _walk(json.loads(line), stories, comments_by_post)
                except Exception:
                    pass

    is_story = node.get("__typename") == "Story" or (
        "post_id" in node
        and any(k in node for k in ("creation_time", "attached_story", "message"))
    )

    if is_story:
        pid = str(node.get("post_id") or node.get("id") or "")
        if pid:
            ct = node.get("creation_time")
            if not ct:
                ct = (
                    (((node.get("comet_sections") or {}).get("timestamp") or {}).get("story") or {}).get("creation_time")
                )
            url = None
            for key in ("permalink_url", "wwwURL", "url"):
                v = node.get(key)
                if isinstance(v, str) and "facebook.com" in v:
                    url = v
                    break
            msg = node.get("message") or {}
            text = msg.get("text", "") if isinstance(msg, dict) else ""
            if not text:
                text = (
                    ((((node.get("comet_sections") or {}).get("content") or {}).get("story") or {}).get("message") or {}).get("text", "")
                )
            actors = node.get("actors") or []
            author_name = actors[0].get("name") if actors else None
            author_id = actors[0].get("id") if actors else None

            img_urls: list[str] = []
            _extract_photos(node, img_urls)
            counts = {"reactions": 0, "comments": 0, "shares": 0}
            _extract_counts(node, counts)
            shared = _extract_shared(node)

            media = [MediaItem(media_type="image", url=u, position=i) for i, u in enumerate(img_urls)]

            existing = stories.get(pid)
            if existing is None:
                stories[pid] = CrawledPost(
                    post_id=pid,
                    url=url,
                    text=text,
                    created_time=int(ct) if isinstance(ct, (int, float)) else None,
                    author_id=str(author_id) if author_id else None,
                    author_name=author_name,
                    reactions={},
                    reaction_count=counts["reactions"],
                    comment_count=counts["comments"],
                    share_count=counts["shares"],
                    shared_post=shared,
                    is_memory=bool(shared and shared.is_memory),
                    media=media,
                )
            else:
                if text and not existing.text:
                    existing.text = text
                if url and not existing.url:
                    existing.url = url
                if ct and not existing.created_time:
                    existing.created_time = int(ct) if isinstance(ct, (int, float)) else existing.created_time
                existing.reaction_count = max(existing.reaction_count, counts["reactions"])
                existing.comment_count = max(existing.comment_count, counts["comments"])
                existing.share_count = max(existing.share_count, counts["shares"])
                for u in img_urls:
                    if u not in {m.url for m in existing.media}:
                        existing.media.append(MediaItem(media_type="image", url=u, position=len(existing.media)))

            # comments live under feedback
            feedback = node.get("feedback")
            if isinstance(feedback, dict):
                bucket: list[CommentData] = []
                _extract_comments(feedback, pid, bucket, parent_id=None)
                if bucket:
                    comments_by_post.setdefault(pid, [])
                    seen = {c.comment_id for c in comments_by_post[pid]}
                    for c in bucket:
                        if c.comment_id not in seen:
                            comments_by_post[pid].append(c)
                            seen.add(c.comment_id)

    # continue walking, skipping subtrees we consumed
    for k in node:
        if k in ("attached_story", "feedback", "throwbackStyles", "throwback_styles"):
            continue
        _walk(node[k], stories, comments_by_post)


def parse_feed(obj: Any) -> tuple[list[CrawledPost], dict[str, list[CommentData]]]:
    """Parse a GraphQL feed payload (dict/list/JSON-string).

    Returns (posts, comments_by_post_id).
    """
    obj = _coerce(obj)
    if obj is None:
        return [], {}
    stories: dict[str, CrawledPost] = {}
    comments: dict[str, list[CommentData]] = {}

    if isinstance(obj, list):
        for item in obj:
            _walk(item, stories, comments)
    elif isinstance(obj, dict):
        # A single GraphQL response may wrap the data; walk from the top so the
        # recursive walker finds Story nodes regardless of nesting depth.
        _walk(obj, stories, comments)
    else:
        return [], {}

    posts = list(stories.values())
    # attach inline comments to their posts
    for p in posts:
        p.comments = comments.get(p.post_id, [])
    return posts, comments


def is_feed_payload(obj: Any) -> bool:
    """Heuristic: does this blob look like a FB feed GraphQL response?"""
    try:
        s = obj if isinstance(obj, str) else json.dumps(obj)
    except Exception:
        return False
    return ("timeline_list_feed_units" in s) or ("group_feed_units" in s) or ("story_ufi_renderer" in s) or ("__typename\":\"Story\"" in s)
