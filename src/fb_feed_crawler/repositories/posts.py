"""Posts repository with incremental upsert (dedup by post_id + target_id)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from ..db import get_pool
from ..models import CrawledPost


class PostRepository:
    @staticmethod
    async def upsert_many(target_id: int, posts: list[CrawledPost]) -> tuple[int, int]:
        """
        Upsert posts for a target. Returns (new_count, total_in_db_for_target).
        A post counts as "new" when first_seen_at is set by the DB (insert path).
        """
        pool = await get_pool()
        new_count = 0
        async with pool.acquire() as conn:
            for p in posts:
                shared = p.shared_post.model_dump(exclude_none=True) if p.shared_post else None
                row = await conn.fetchrow(
                    """
                    INSERT INTO posts (
                        post_id, target_id, url, text, created_time,
                        author_id, author_name, reactions, reaction_count,
                        comment_count, share_count, shared_post, is_memory, updated_at
                    ) VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13, NOW())
                    ON CONFLICT (post_id, target_id) DO UPDATE
                      SET url = EXCLUDED.url,
                          text = EXCLUDED.text,
                          created_time = COALESCE(posts.created_time, EXCLUDED.created_time),
                          author_id = COALESCE(posts.author_id, EXCLUDED.author_id),
                          author_name = COALESCE(posts.author_name, EXCLUDED.author_name),
                          reactions = EXCLUDED.reactions,
                          reaction_count = GREATEST(posts.reaction_count, EXCLUDED.reaction_count),
                          comment_count = GREATEST(posts.comment_count, EXCLUDED.comment_count),
                          share_count = GREATEST(posts.share_count, EXCLUDED.share_count),
                          shared_post = COALESCE(EXCLUDED.shared_post, posts.shared_post),
                          is_memory = posts.is_memory OR EXCLUDED.is_memory,
                          updated_at = NOW()
                    RETURNING (xmax = 0) AS inserted
                    """,
                    p.post_id,
                    target_id,
                    p.url,
                    p.text,
                    p.created_time,
                    p.author_id,
                    p.author_name,
                    json.dumps(p.reactions, ensure_ascii=False),
                    p.reaction_count,
                    p.comment_count,
                    p.share_count,
                    json.dumps(shared, ensure_ascii=False) if shared else None,
                    p.is_memory,
                )
                if row and row["inserted"]:
                    new_count += 1

                # media (URL only)
                if p.media:
                    await conn.executemany(
                        """
                        INSERT INTO post_media (post_id, target_id, media_type, url, position)
                        VALUES ($1,$2,$3,$4,$5)
                        ON CONFLICT (post_id, target_id, url) DO NOTHING
                        """,
                        [
                            (p.post_id, target_id, m.media_type, m.url, m.position)
                            for m in p.media
                        ],
                    )

            total = await conn.fetchval(
                "SELECT COUNT(*) FROM posts WHERE target_id = $1", target_id
            )
        return new_count, total

    @staticmethod
    async def exists_for_target(target_id: int, post_id: str) -> bool:
        pool = await get_pool()
        async with pool.acquire() as conn:
            return bool(
                await conn.fetchval(
                    "SELECT 1 FROM posts WHERE post_id=$1 AND target_id=$2",
                    post_id,
                    target_id,
                )
            )
