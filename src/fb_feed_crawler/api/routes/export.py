"""Data export endpoints (JSON / CSV)."""
from __future__ import annotations

import csv
import io
import json

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response

from ...db import get_pool

router = APIRouter()


@router.get("/posts")
async def export_posts(
    target_id: int = Query(...),
    format: str = Query("json", pattern="^(json|csv)$"),
    limit: int = Query(1000, ge=1, le=100000),
):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT post_id, url, text, created_time, author_name,
                      reaction_count, comment_count, share_count, is_memory,
                      first_seen_at, updated_at
               FROM posts WHERE target_id = $1
               ORDER BY created_time DESC NULLS LAST LIMIT $2""",
            target_id,
            limit,
        )

    if not rows:
        raise HTTPException(status_code=404, detail="no posts for target")

    if format == "json":
        return Response(
            content=json.dumps([dict(r) for r in rows], default=str, ensure_ascii=False, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": f'attachment; filename="target_{target_id}_posts.json"'},
        )

    # CSV
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(list(rows[0].keys()))
    for r in rows:
        writer.writerow([str(v) for v in r.values()])
    return PlainTextResponse(
        content=buf.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="target_{target_id}_posts.csv"'},
    )


@router.get("/comments")
async def export_comments(
    post_id: str = Query(...),
    format: str = Query("json", pattern="^(json|csv)$"),
):
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch(
            """SELECT comment_id, post_id, parent_comment_id, author_name,
                      text, created_time, reaction_count, first_seen_at
               FROM comments WHERE post_id = $1
               ORDER BY created_time ASC NULLS LAST""",
            post_id,
        )
    if not rows:
        raise HTTPException(status_code=404, detail="no comments for post")
    if format == "json":
        return Response(
            content=json.dumps([dict(r) for r in rows], default=str, ensure_ascii=False, indent=2),
            media_type="application/json",
        )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(list(rows[0].keys()))
    for r in rows:
        writer.writerow([str(v) for v in r.values()])
    return PlainTextResponse(content=buf.getvalue(), media_type="text/csv")
