# AGENTS.md

EzDistro Platform: FastAPI + HTMX (Jinja2/DaisyUI) SEO automation platform (WordPress indexer + LLM article writer). Modular monolith over PocketBase (source of truth) + Qdrant (vectors). **No Redis/Celery/n8n.**

## Two independent processes (both need a running PocketBase)

- **Web**: `make web` → `uvicorn app.main:app --reload --port 8000`
- **Worker**: `make worker` → `python -m app.workers.worker` (separate process; needs `PB_ADMIN_EMAIL`/`PB_ADMIN_PASSWORD`)
- Bootstrap the PocketBase schema (idempotent): `make bootstrap` → `python -m app.scripts.bootstrap_pb` (also seeds default prompts + admin user). **Re-run it after any change to `COLLECTIONS`**: the import adds new *fields* to existing collections but cannot replace an existing select's `values`, so `main()` also runs `ensure_select_values()` to union newly added select options (e.g. `google_ads` on `integrations.category`) into a live database — without it, creating a record with the new value fails with `validation_invalid_value`. That helper writes through the **raw admin API with camelCase keys**, never the SDK's `collections.update`, because the SDK snake-cases field metadata and round-tripping `fields` drops `autogeneratePattern` on the system `id` field (which then makes every create fail with `id: Cannot be blank`).

**Deployment**: production (app.ezdistro.space, db.ezdistro.space) runs on Dokploy at `dock.rastin.cloud` as project *EzDistro* → environment *production* → service *App*. It builds `Rastin-Amani/EzDistro` branch `main` and deploys **on tag**, so a shipped change reaches production only after a commit push *and* a tag. Server env lives per application and is set either in the UI (Environment tab) or via `POST /api/application.saveEnvironment` with an `x-api-key`; that endpoint also *requires* `buildArgs`, `buildSecrets` and `createEnvFile` alongside `applicationId`/`env` (omit them and it 400s). Saved env only reaches the container on the next deploy/restart, so never change `BILLING_PROVIDER`/`LLM_*` on a running old image without deploying the code that reads it.

**Working directory matters**: both processes must be launched from the repo root. Config is pydantic-settings, which reads `.env` from the *current working directory* — `make web`/`make worker` already do this, but never start them from another folder. On this host, `make install-web-service` / `make install-worker-service` install systemd units (templates in `deploy/`) that run the same commands with `WorkingDirectory=__ROOT__`.

The full schema (currently **39 collections**: 20 core, 13 SEO-research and 6 optional billing, e.g. `article_revisions`, `provider_metrics`) is defined **as code** in `app/scripts/bootstrap_pb.py` — treat the code as the source of truth. `docs/SCHEMA.md` / `docs/ARCHITECTURE.md` are committed (the Dockerfile copies `docs/` into the image) but may lag the code, so prefer the bootstrap script when they disagree.

## Setup & env

```bash
cp .env.example .env        # config is pydantic-settings in app/config.py
.venv/bin/pip install -r requirements.txt
npm install && make css
```

- **`.env` parsing gotcha**: pydantic-settings treats everything after `=` as the value, so never put trailing comments or whitespace after a value (e.g. `SECRETS_KEY= # note` would set the key to `" # note"`). Keep each value on its own line with no inline comment.

- A ready `.venv` (Python 3.12) already exists — use `.venv/bin/...` for pytest/ruff/mypy rather than reinstalling.
- **Tests need no live services**: they run against an in-memory fake PocketBase (`tests/fakes.py`, includes unique-constraint + filter emulation) and fake providers. The full suite is ~990 tests and takes **~5 min** — a handful of real-time engine tests dominate (`test_performance.py`, `test_failure_engineering.py`, `test_production_smoke.py`), so give `make test` a long timeout. For focused work run a single file: `.venv/bin/pytest tests/test_engine.py -q`.
- `tests/test_jobs_advanced.py::test_retry_uses_jittered_backoff` is **flaky** — it asserts jittered-backoff bounds against the wall clock and intermittently fails. Rerun it before debugging if the full suite reports it.
- `app/scripts/benchmark.py` is a **heavy load-test** (real engine + handlers, fake providers, defaults of 10 concurrent jobs / 100 topics) — not a fixture; don't run casually. It is excluded from mypy.
- The SSRF guard rejects private/loopback hosts by default — set `ALLOW_PRIVATE_NETWORKS=1` for local dev against localhost Qdrant/WP/PocketBase.
- **Sign-in is OAuth-only (Google + GitHub) via PocketBase.** Bootstrap disables password/OTP/MFA on `users`; `app/api/auth.py` implements the manual code-exchange flow and keeps the OAuth `state`+PKCE verifier in a signed `oauth_state` cookie. The callback is `<public origin>/auth/oauth2/callback` (derived from the request host, not a hard-coded env) and must be registered exactly at both providers. `/signup` redirects to the single `/login` page (the provider creates the account on first use). **`users.createRule` must stay `@request.context = "oauth2"`** — a locked (null) create rule makes every first-time signup fail with 403 while existing users can still log in. Never reintroduce a password form or mint session tokens by hand.
- `SECRETS_KEY` (Fernet) required in prod; dev derives a deterministic key. Stored credentials are encrypted at rest (`app/services/secrets.py`) and never logged or rendered plaintext.

## Checks

```bash
make lint       # ruff check + ruff format --check  (format is enforced, not just lint)
make typecheck  # mypy app/  (tests are excluded)
make test       # pytest tests/ -q
make check      # lint -> typecheck -> test
```

**mypy gotcha**: structlog keyword logging (`logger.info("evt", key=value)`) trips `call-arg`. Modules using it are whitelisted in the `[[tool.mypy.overrides]]` block in `pyproject.toml` — if you add structlog logging in a new module, add it there too or typecheck fails.

## Architecture rules (conventions that matter)

- **Layering** (per docs/ARCHITECTURE.md): `app/domain/` is pure & I/O-free; `app/repositories/` only talks to PocketBase; `app/providers/` only talks to external APIs; `app/services/` orchestrates. In practice `app/api/` does use repositories (access control) and `projects.py` wires providers (integration health checks). Long-running work must live in **job handlers** (see next bullet), never request handlers.
- **Job handlers self-register** via `@register_job("type")` in `app/jobs/handlers.py` (imports in `ensure_registered()` trigger the side effects). Job handlers live in `app/services/` (`indexing.py`, `writing.py`, `publishing_service.py`, `retry_service.py`, `wordpress_sync.py`, `research.py`). `JOB_TYPES` in `app/jobs/handlers.py` is the single source of truth — the worker (`app/workers/worker.py`) and `app/api/jobs.py` both derive from it, so a new job type only needs adding there. Workers claim jobs atomically via unique-constrained `job_leases`; correctness never depends on worker memory.
- **Providers are table-driven**: to add a provider, subclass a protocol in `app/providers/base.py` and register the class in `registry._load_adapters()` (`app/providers/registry.py`) — it then appears in the UI dropdowns. No provider-specific branches elsewhere.
- **PocketBase clients use `auto_snake_case=False`** (`app/pb.py`) so field names stay **camelCase** end-to-end. Never "fix" them to snake_case. Admin auth falls back `_superusers` → `_admins` for PB < 0.23.

## UI / frontend

- All mutations are HTMX POST/PUT gated by `require_hx` (`app/api/deps.py`); respond with the helpers in `app/utils.py` (`hx_toast`, `mutation_response`, `ok_with_redirect`, `delayed_redirect`) — not raw JSON/redirects.
- UI is **English-only** (the gettext/Persian layer was removed); dates go through the `loc_*` filters in `app/templates.py`.
- `app/static/app.js` is a **committed minified bundle** (htmx 2 + Alpine) — don't hand-edit it and don't expect a JS rebuild script; `package.json` only automates Tailwind. CSS source is `app/static/css/input.css`, build (`make css`) overwrites the committed `app/static/app.css` — rebuild before committing UI changes.

## SEO research engine

- See [`docs/SEO_RESEARCH.md`](docs/SEO_RESEARCH.md). **Facts first, AI second** — never invent search volume, CPC, competition, rankings or existence of content; Google Ads competition is *paid* competition, never organic difficulty.
- Google Ads is REST/JSON over `httpx` (`app/providers/google_ads.py`) with **zero new dependencies**; developer tokens were sunset (access rides on the Google Cloud project), so there is no developer-token onboarding. The OAuth **client** is configured **per project on the Connections tab** (integration category `google_ads`: client id / redirect URI / API version / login customer id in `configuration`, client secret + optional developer token encrypted in `secretsEnc`); `GOOGLE_ADS_CLIENT_ID`/`_CLIENT_SECRET`/`_REDIRECT_URI` (+ optional `_API_VERSION`) are only a fallback for a single shared client.
- No SERP integration is first-class (there is no `SERP_PROVIDER` setting); every optional capability (SERP, LLM clustering, embeddings) degrades gracefully.
- New job types: `research_run`, `wordpress_sync`, `analyze_landing_page`, `build_internal_links` and `notify_search_engines` in `app/jobs/handlers.py` `JOB_TYPES` (the worker and `app/api/jobs.py` derive from that single list).
- OAuth callback is a browser navigation → `RedirectResponse` with a `?ga=…` flag, not `HX-Trigger`. Refresh tokens are Fernet-encrypted via `SecretsService`; never log/render/return secrets.
