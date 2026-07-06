---
name: provider-chain
description: >-
  Work with the fb-feed-crawler multi-provider fallback chain (Crawl4AI →
  Scrapling → kevinzg), the circuit breaker, health registry, router, and shared
  GraphQL parser. Use when adding/modifying a provider, debugging a crawl
  failure, fixing Facebook GraphQL schema drift, or wiring the scrapling
  optional tier.
license: proprietary
metadata:
  category: development
  project: fb-feed-crawler
---

# fb-feed-crawler — provider chain

The multi-provider fallback is the core stability mechanism. No single scraping
method survives Facebook forever, so the system chains independent engines and
takes the first success. This skill covers how the chain works, how to add a
provider, and how to fix FB schema drift.

## The chain

Per-target posts are fetched by trying providers in cost-tier order; the router
returns the first success:

| Tier | Provider | Mechanism | Default image? |
|---|---|---|---|
| **P1** | Crawl4AI + GraphQL interception | real browser, captures `/api/graphql/` (`timeline_list_feed_units` / `group_feed_units`) + JSON-in-DOM parse | yes |
| **P2** | Scrapling `StealthyFetcher` | alt browser engine + anti-bot bypass | **no (opt-in)** |
| **P3** | kevinzg `facebook-scraper` | mbasic HTML | yes |

**Why P2 is excluded by default**: `scrapling` needs `lxml>=6.1.1`, `crawl4ai`
needs `lxml~=5.3` — incompatible in one environment. The shipped chain is
**Crawl4AI → kevinzg** (GraphQL browser vs mbasic HTML — two genuinely different
engines). The P2 code stays and is skipped gracefully when Scrapling isn't
importable. To enable P2, use a separate venv/image per
`requirements-scrapling.txt`.

## Key components

```
src/fb_feed_crawler/providers/
  base.py              # ABC: FacebookPostsProvider
  circuit_breaker.py   # closed/open/half-open, persisted
  health_registry.py   # loads/saves breaker state <-> provider_health table
  router.py            # walks the chain, skips open breakers, merges partial
  merger.py            # dedup posts by post_id, merge missing fields
  block_check.py       # detect page/restricted/private-group before crawling
  posts/
    crawl4ai_provider.py
    scrapling_provider.py
    kevinzg_provider.py
  comments/
    kevinzg_enricher.py    # back-fill comments for posts that came back empty
  graph/                  # SHARED GraphQL parser for P1 + P2
```

## The provider contract (important)

`providers/base.py` defines `FacebookPostsProvider`:
- `fetch_posts(target, account) -> list[Post] | None`
- `health_check() -> bool`

**On crawl failure a provider returns `None` — it NEVER raises.** This lets the
router uniformly try the next provider. Only programmer errors (bad config,
import bugs) should raise. If you write a provider, catch network/parse failures
and return `None` with a `log.warning(...)`.

## Circuit breaker + health registry

- 3 states: `closed` (normal) → `open` (tripped) → `half-open` (probing).
- After `CB_FAIL_THRESHOLD` (3) consecutive failures the breaker opens for
  `CB_COOLDOWN_SEC` (300s), then a half-open probe retries.
- `HealthRegistry` persists state to the `provider_health` table so it survives
  worker restarts. Always `await health.load()` before building a router, and
  let the orchestrator persist after a run.
- `ProviderRouter` skips any provider whose breaker is open.

## Router flow

`router.fetch_posts(target, account)`:
1. Iterate providers sorted by `cost_tier`.
2. Skip providers whose breaker is `open`.
3. Call `fetch_posts`; on success record ok + return.
4. On `None`, record fail (breaker may trip) + try next.
5. If all fail → return `None`/merge partial.

## Comments enrichment

The post chain may return posts without comments. After storing posts, the
orchestrator calls `KevinzgCommentsEnricher` (kevinzg is the strongest comment
source) to back-fill comments for posts missing them. This is what guarantees
"full comments & replies" even when P1/P2 only captured posts.

## Shared GraphQL parser (`providers/graph/`)

P1 (Crawl4AI) and P2 (Scrapling) both intercept Facebook GraphQL. They share
**one parser** so when FB changes its response schema, there's a single file to
fix. P3 (kevinzg) parses mbasic HTML independently and usually survives GraphQL
breakage — which is why it's the last-resort tier.

**When P1/P2 break but P3 works**: that's expected; the chain keeps delivering
data via mbasic. Fix the shared parser; don't disable P1/P2.

## Adding a new provider

1. Create `providers/posts/<name>_provider.py` implementing
   `FacebookPostsProvider` (`fetch_posts` returns `list[Post] | None`,
   `health_check` returns `bool`). Set a `cost_tier`.
2. `fetch_posts` must catch all crawl/parse failures and return `None` (never
   raise on crawl failure).
3. Register it in `_build_router()` (in `scheduler/worker.py`) and in the CLI's
   `_crawl_one()` health list, in tier order.
4. `ProviderRouter` picks it up automatically via tier ordering + breaker state.
5. If it needs special deps, add to `requirements-seed.txt` and **regenerate**
   `requirements.txt` in a clean container (see the `local-dev-and-docker`
   skill) — never hand-edit the lockfile, and check for the lxml conflict.

## Page vs Group

`fb_type` is detected from the URL (`/groups/<id>` → group). The GraphQL endpoint
and the kevinzg `group=` parameter differ by type, so each provider has a
per-type branch. Private groups (require membership) are detected and the target
is marked `access_denied` (skipped, not a crash).

## Debugging a crawl failure

1. `GET /health/providers` (with `auth-token`) — see breaker states. An `open`
   breaker means that provider is failing repeatedly.
2. `GET /runs` — recent run status, `provider_used`, `posts_new`,
   `error`.
3. Run one target with full logs:
   `python -m fb_feed_crawler.cli run-now --target <id>` and watch the
   `provider.*` structured events.
4. If P1/P2 return nothing but P3 works → FB changed GraphQL; fix
   `providers/graph/`.
5. If all providers fail for one target → check `block_check`:
   the page may be restricted/unpublished, or the cookie account may be
   banned/resting (check `accounts.health_score`/`status`).
