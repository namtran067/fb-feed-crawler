"""Comments repository with upsert dedup by comment_id."""
from __future__ import annotations

from ..db import get_pool
from ..models import CommentData


class CommentRepository:
    @staticmethod
    async def upsert_many(target_id: int, comments: list[CommentData]) -> int:
        if not comments:
            return 0
        pool = await get_pool()
        new_count = 0
        async with pool.acquire() as conn:
            for c in comments:
                row = await conn.fetchrow(
                    """
                    INSERT INTO comments (
                        comment_id, post_id, target_id, parent_comment_id,
                        author_id, author_name, text, created_time, reaction_count, updated_at
                    ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9, NOW())
                    ON CONFLICT (comment_id) DO UPDATE
                      SET parent_comment_id = COALESCE(comments.parent_comment_id, EXCLUDED.parent_comment_id),
                          author_id = COALESCE(comments.author_id, EXCLUDED.author_id),
                          author_name = COALESCE(comments.author_name, EXCLUDED.author_name),
                          text = EXCLUDED.text,
                          created_time = COALESCE(comments.created_time, EXCLUDED.created_time),
                          reaction_count = GREATEST(comments.reaction_count, EXCLUDED.reaction_count),
                          updated_at = NOW()
                    RETURNING (xmax = 0) AS inserted
                    """,
                    c.comment_id,
                    c.post_id,
                    target_id,
                    c.parent_comment_id,
                    c.author_id,
                    c.author_name,
                    c.text,
                    c.created_time,
                    c.reaction_count,
                )
                if row and row["inserted"]:
                    new_count += 1
        return new_count

    @staticmethod
    async def count_for_post(post_id: str) -> int:
        pool = await get_pool()
        async with pool.acquire() as conn:
            return await conn.fetchval(
                "SELECT COUNT(*) FROM comments WHERE post_id = $1", post_id
            )
