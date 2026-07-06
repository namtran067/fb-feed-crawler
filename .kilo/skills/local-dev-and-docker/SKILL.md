---
name: local-dev-and-docker
description: >-
  Run, build, test, and debug the fb-feed-crawler service locally and in Docker.
  Use when setting up the dev environment, running the worker/API, building the
  Docker image, regenerating requirements.txt, or troubleshooting the known
  gotchas (lxml conflict, postgres host, PYTHONPATH, docker-compose v1).
license: proprietary
metadata:
  category: development
  project: fb-feed-crawler
---

# fb-feed-crawler — local dev & Docker

How to run, build, test, and fix the known gotchas. This project has several
non-obvious environment traps — read the Gotchas section before changing deps or
Docker config.

## Local run (two processes + postgres)

```bash
cp .env.example .env              # set DATABASE_URL, BEARER_TOKEN, COOKIE_TEXT
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium   # Crawl4AI needs Chromium

# terminal 1 — worker (APScheduler daily cron)
python -m fb_feed_crawler.scheduler.worker

# terminal 2 — API (FastAPI/uvicorn)
uvicorn fb_feed_crawler.api.app:app --port 8080
```

`.env` `DATABASE_URL` uses `localhost` for local runs. The DB is auto-created:
`db.ensure_schema()` runs `sql/migrations/001_init.sql` (idempotent) on startup.

Quick postgres for local dev:
```bash
docker run -d --name pg -e POSTGRES_PASSWORD=postgres -e POSTGRES_DB=fb_feed \
  -p 5432:5432 postgres:16-alpine
```

## Docker (full stack: postgres + api + worker)

```bash
# IMPORTANT: this host (Colima) has docker-compose v1 (hyphenated), NOT the v2 plugin
docker-compose up -d
docker-compose logs -f worker          # watch the crawl
curl localhost:8080/healthz            # -> {"status":"ok"}
docker-compose down
```

## CLI (add data / trigger runs)

```bash
python -m fb_feed_crawler.cli add-account acc1 --cookie "xs=..;c_user=..;fr=.."
python -m fb_feed_crawler.cli add-target https://www.facebook.com/SomePage
python -m fb_feed_crawler.cli add-target https://www.facebook.com/groups/123 --type group
python -m fb_feed_crawler.cli run-now                 # crawl all enabled targets now
python -m fb_feed_crawler.cli run-now --target 5
python -m fb_feed_crawler.cli backfill --target 5
```

## Tests

```bash
python -m pytest                                    # pytest.ini sets pythonpath=src
python -m pytest --ignore=tests/test_integration_live.py   # skip live-FB tests (CI)
```
`tests/test_integration_live.py` hits real Facebook (needs cookies + network) —
exclude it in CI or offline.

## Gotchas (the important part)

### 1. lxml conflict — never hand-edit requirements.txt pins

`scrapling` (P2) needs `lxml>=6.1.1`; `crawl4ai` (P1) needs `lxml~=5.3`. These
**cannot coexist** in one environment. Scrapling is deliberately excluded from
the default `requirements.txt`. When you change any dependency, regenerate the
lockfile from the seed in a clean container:

```bash
docker run --rm --platform linux/amd64 -v "$PWD":/app -w /app \
  python:3.11-slim-bookworm bash -lc '
    pip install --no-cache-dir -r requirements-seed.txt &&
    pip freeze --all | grep -v -iE "^(pip|setuptools|wheel)==" | sort' > /tmp/freeze.txt
{ echo "# Auto-generated from requirements-seed.txt";
  echo "# Scrapling (P2) intentionally excluded — lxml 5 vs 6 conflict with crawl4ai";
  grep "==" /tmp/freeze.txt; } > requirements.txt
```
`requirements-seed.txt` is the source of truth (top-level packages only).
`requirements.txt` is the generated lockfile.

### 2. lxml_html_clean — required for kevinzg (P3)

`facebook-scraper` → `requests_html` imports `lxml.html.clean`, which was removed
in lxml 5.x and split into the `lxml_html_clean` package. It is pinned in
requirements-seed.txt. Removing it makes kevinzg fail at import time
(`ImportError: lxml.html.clean module is now a separate project`).

### 3. Docker PYTHONPATH=/app/src

The Dockerfile does NOT `pip install` the package itself — it only installs
`requirements.txt`. `PYTHONPATH=/app/src` makes `import fb_feed_crawler` resolve
to the copied source. Do not remove that ENV line, or every import fails with
`ModuleNotFoundError`.

### 4. Docker DATABASE_URL must use the service hostname

Inside a container, `localhost` is the container itself — postgres is in a
separate container. `docker-compose.yml` overrides `DATABASE_URL` to
`postgresql://postgres:postgres@postgres:5432/fb_feed` for api and worker.
Symptom of getting this wrong: worker logs
`OSError: [Errno 111] Connect call failed ('127.0.0.1', 5432)`.

### 5. docker-compose v1 only

This host uses `docker-compose` (v1, hyphenated). The `docker compose` v2
subcommand is not available — `docker compose up -d` errors with
`unknown shorthand flag: 'd'`. Always use the hyphenated form.

### 6. API auth header

Routes need `auth-token: <BEARER_TOKEN>` (from `.env`). `/healthz`, `/docs`,
`/openapi.json` are public. If `BEARER_TOKEN` is unset, all authed routes return
401 `BEARER_TOKEN not set`.
