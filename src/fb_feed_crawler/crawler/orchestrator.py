"""Per-target crawl flow: pick account -> block check via router -> enrich -> store."""
from __future__ import annotations

from datetime import datetime, timezone

from ..logging import log
from ..models import TargetInfo
from ..repositories import (
    AccountRepository,
    CommentRepository,
    PostRepository,
    RunRepository,
    TargetRepository,
)
from ..providers import (
    HealthRegistry,
    ProviderContext,
    ProviderRouter,
)
from ..providers.comments import KevinzgCommentsEnricher


async def crawl_target(
    target: TargetInfo,
    router: ProviderRouter,
    health: HealthRegistry,
    enricher: KevinzgCommentsEnricher | None = None,
) -> dict:
    """Crawl one target end-to-end. Returns a summary dict."""
    run_id = await RunRepository.create(target.id)
    account = await AccountRepository.acquire()
    if account is None:
        await RunRepository.mark(run_id, "error", error="no available account")
        await TargetRepository.set_status(target.id, "error")
        return {"target_id": target.id, "status": "error", "error": "no account"}

    account_id, cookie = account
    # account_id == -1 is the COOKIE_TEXT env-fallback sentinel (no DB row).
    # crawl_runs.account_id has an FK -> accounts(id), so store NULL instead.
    await RunRepository.mark(run_id, "running", account_id=account_id if account_id > 0 else None)

    ctx = ProviderContext(
        target=target,
        cookie=cookie,
        account_id=account_id,
        max_posts=target.max_posts,
        max_comments=target.max_comments,
    )

    try:
        result = await router.run(ctx)
    except Exception as exc:
        await AccountRepository.record_failure(account_id, str(exc))
        await RunRepository.mark(run_id, "error", error=str(exc))
        await TargetRepository.set_status(target.id, "error")
        return {"target_id": target.id, "status": "error", "error": str(exc)}

    # Account health based on whether we got data
    if result.access_denied:
        # structural block (removed/private group) — not the account's fault
        await RunRepository.mark(
            run_id, "partial", provider_used=result.provider_used, error=result.error or "access_denied"
        )
        await TargetRepository.set_status(target.id, "partial")
        return {"target_id": target.id, "status": "access_denied", "error": result.error}

    if not result.posts:
        await AccountRepository.record_failure(account_id, result.error or "no posts")
        await RunRepository.mark(
            run_id, "error", provider_used=result.provider_used, error=result.error
        )
        await TargetRepository.set_status(target.id, "error")
        return {"target_id": target.id, "status": "error", "error": result.error}

    # Success — account did its job
    await AccountRepository.record_success(account_id)

    # Enrich missing comments
    if enricher is not None:
        try:
            result.posts = await enricher.enrich(result.posts, cookie)
        except Exception as exc:
            log.warning("orchestrator.enrich_failed", target=target.fb_url, error=str(exc))

    # Store posts (dedup) + comments
    new_posts, total_posts = await PostRepository.upsert_many(target.id, result.posts)
    new_comments = 0
    all_comments = []
    for p in result.posts:
        for c in p.comments:
            all_comments.append(c)
    if all_comments:
        new_comments = await CommentRepository.upsert_many(target.id, all_comments)

    status = "done" if new_posts > 0 else "done"  # 'done' even if 0 new (no new posts today)
    await RunRepository.mark(
        run_id,
        status,
        provider_used=result.provider_used,
        posts_new=new_posts,
        posts_total=total_posts,
        comments_new=new_comments,
    )
    await TargetRepository.set_status(target.id, status, crawled_at=datetime.now(timezone.utc))

    log.info(
        "orchestrator.done",
        target=target.fb_url,
        provider=result.provider_used,
        new_posts=new_posts,
        total_posts=total_posts,
        new_comments=new_comments,
    )
    return {
        "target_id": target.id,
        "status": status,
        "provider": result.provider_used,
        "new_posts": new_posts,
        "total_posts": total_posts,
        "new_comments": new_comments,
    }
