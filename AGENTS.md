# AGENTS.md — fb-feed-crawler

Instructions for AI agents working in this repo. Read this first.

## What this is

Multi-provider Facebook **Page / Group** post + comment crawler. Daily scheduled,
incremental, 100% open-source. **Raw data only — no AI analysis** (that lives in
the sibling repo `customer-lens`).

Two processes share PostgreSQL:
- **worker** (`fb_feed_crawler.scheduler.worker`) — APScheduler fires a daily cron,
  crawls enabled targets concurrently under a semaphore, stores incremental
  posts/comments. State is DB-backed → crash-safe (resumes on restart).
- **api** (`fb_feed_crawler.api.app:app`, uvicorn :8080) — manage accounts/targets,
  view provider health, browse runs, export JSON/CSV.

## Commands

### Environment
```bash
cp .env.example .env          # set DATABASE_URL, BEARER_TOKEN, COOKIE_TEXT
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

### Run (local, two terminals)
```bash
# needs a running postgres; DATABASE_URL in .env
python -m fb_feed_crawler.scheduler.worker    # worker
uvicorn fb_feed_crawler.api.app:app --port 8080   # api
```

### Run (Docker — full stack)
```bash
# NOTE: this machine uses docker-compose v1 (hyphenated), NOT `docker compose`
docker-compose up -d                 # postgres + api + worker
docker-compose logs -f worker
docker-compose down
```

### CLI
```bash
python -m fb_feed_crawler.cli add-account acc1 --cookie "xs=..;c_user=.."
python -m fb_feed_crawler.cli add-target https://www.facebook.com/SomePage
python -m fb_feed_crawler.cli add-target https://www.facebook.com/groups/123 --type group
python -m fb_feed_crawler.cli run-now                # crawl all enabled targets
python -m fb_feed_crawler.cli run-now --target 5     # crawl one
python -m fb_feed_crawler.cli backfill --target 5    # alias for run-now --target
```

### API auth
All routes (except `/healthz`, `/docs`, `/openapi.json`) require header
`auth-token: <BEARER_TOKEN>`. The token is read from `BEARER_TOKEN` in `.env`.

### Tests
```bash
python -m pytest                     # pytest.ini sets pythonpath=src
```
`tests/test_integration_live.py` hits live Facebook — it needs cookies + network;
skip it in CI with `python -m pytest --ignore=tests/test_integration_live.py`.

### Build / lint
There is no separate lint/typecheck step configured. After changes that touch deps,
**rebuild `requirements.txt` from `requirements-seed.txt`** in a clean container
(see the "Dependency conflicts" gotcha below) — do not hand-edit pins.

## Project layout

```
src/fb_feed_crawler/
  config.py            # Settings dataclass — ALL env knobs live here
  db.py                # asyncpg pool + ensure_schema() (runs 001_init.sql)
  models.py            # Pydantic: TargetInfo, Post, Comment, Account, Run
  logging.py           # structlog wrapper (log.info("event", k=v))
  cli.py               # add-target / add-account / run-now / backfill
  js_code.py           # injected JS: scroll + intercept /api/graphql/
  repositories/        # accounts·targets·posts·comments·runs·health (async CRUD + upsert)
  providers/           # multi-provider core (SEE provider-chain SKILL)
    base.py            # ABC FacebookPostsProvider (returns None on failure, never raises)
    circuit_breaker.py health_registry.py router.py merger.py block_check.py
    posts/{crawl4ai,scrapling,kevinzg}_provider.py
    comments/kevinzg_enricher.py
    graph/             # SHARED GraphQL parser for P1+P2 (single place to fix FB drift)
  crawler/orchestrator.py   # flow for one target: block_check → router → enrich → store
  scheduler/worker.py       # APScheduler + async queue + crash recovery
  api/{app.py, routes/{accounts,targets,health,runs,export}.py}
sql/migrations/001_init.sql   # schema DDL — 7 tables
```

## Conventions

- **Logging**: use `from .logging import log` and `log.info("event_name", key=val)`.
  Structured events, snake_case event names. Never bare `print()`.
- **Providers never raise** on crawl failure — they return `None`. The router
  handles fallback. Only raise for programmer errors.
- **Config**: add new knobs to `config.py` `Settings`, not scattered `os.getenv`.
- **DB access**: always through `repositories/`. Connections come from the asyncpg
  pool in `db.py` (`get_pool()`); never open raw connections.
- **Incremental upsert**: `posts` PK is `(post_id, target_id)`. `first_seen_at` is
  set once. Comments dedup by `comment_id`. Don't INSERT without ON CONFLICT.
- **Async first**: all I/O (DB, HTTP, browser) is `async`. Don't mix blocking calls.

## Critical gotchas

1. **Dependency conflict (lxml)** — `scrapling` needs `lxml>=6.1.1`; `crawl4ai`
   needs `lxml~=5.3`. They **cannot coexist**. Scrapling (P2) is excluded from the
   default `requirements.txt` on purpose. To change deps, regenerate
   `requirements.txt` from `requirements-seed.txt` inside a clean `python:3.11-slim`
   container, not by hand.

2. **`lxml_html_clean` required** — `facebook-scraper` → `requests_html` imports
   `lxml.html.clean`, removed in lxml 5.x. `lxml_html_clean` is pinned in
   requirements. Dropping it breaks kevinzg (P3) at import time.

3. **Docker `PYTHONPATH=/app/src`** — the package is NOT pip-installed into the
   image (Dockerfile only `pip install -r requirements.txt`). `PYTHONPATH` makes
   `import fb_feed_crawler` resolve. Don't remove that ENV.

4. **Docker `DATABASE_URL` uses the service hostname** — inside a container the
   postgres host is `postgres` (the compose service name), NOT `localhost`.
   `docker-compose.yml` overrides `DATABASE_URL` to `@postgres:5432/...` for api
   and worker. The `.env` `localhost` value is only for local (non-Docker) runs.

5. **docker-compose v1** — this host (Colima) has `docker-compose` (hyphenated),
  not the `docker compose` v2 plugin. Use the hyphenated form.

## Tech stack

Python 3.11 · FastAPI + Uvicorn · APScheduler · asyncpg + PostgreSQL 16 ·
Pydantic v2 · Crawl4AI + Playwright (P1) · Scrapling (P2, opt-in) ·
facebook-scraper/kevinzg (P3 + comment enricher) · httpx · structlog ·
Docker Compose.

See `context.md` for the full design rationale and `README.md` for usage.
