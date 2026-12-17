# AGENTS.md

EzDistro Platform: FastAPI + HTMX (Jinja2/DaisyUI) SEO automation platform (WordPress indexer + LLM article writer). Modular monolith over PocketBase (source of truth) + Qdrant (vectors). **No Redis/Celery/n8n.**

## Processes & setup

- **Web**: `make web` → `.venv/bin/python -m uvicorn app.main:app --reload --port 8000`
- **Worker**: `make worker` → `.venv/bin/python -m app.workers.worker` (separate process; needs `PB_ADMIN_EMAIL`/`PB_ADMIN_PASSWORD`)
- **Bootstrap**: `make bootstrap` → `app/scripts/bootstrap_pb.py` (idempotent schema + default prompts + app settings + optional seed admin). Re-run after any `COLLECTIONS` change. PocketBase adds new *fields* but cannot replace an existing select's `values`, so `main()` also runs `ensure_select_values()` to union new options into a live DB — without it, creating a record with the new value fails `validation_invalid_value`. That helper writes through the **raw admin API with camelCase keys**, never the SDK's `collections.update` (the SDK snake-cases field metadata and round-tripping `fields` drops `autogeneratePattern` on `id`, making every create fail with `id: Cannot be blank`).
- After schema edits, `make schema-export` regenerates the tracked `pb_collections_import.json` (manual Admin-UI import).
- Both processes must launch from the **repo root**: pydantic-settings reads `.env` from the CWD. `make install-web-service` / `make install-worker-service` install the systemd units in `deploy/` (`WorkingDirectory=__ROOT__`).
- Setup: `cp .env.example .env`; `.venv/bin/pip install -r requirements.txt && npm install && make css`. A ready `.venv` (Python 3.12) already exists — use `.venv/bin/...` rather than a global interpreter.
- **`.env` gotcha**: pydantic-settings takes everything after `=` as the value, so no trailing comments/whitespace (`SECRETS_KEY= # note` sets `" # note"`). Keep each value on its own line.
- The SSRF guard rejects private/loopback hosts; set `ALLOW_PRIVATE_NETWORKS=1` for localhost Qdrant/WP/PocketBase.
- `SECRETS_KEY` (Fernet) is required in prod; dev derives a deterministic key. Credentials are encrypted at rest (`app/services/secrets.py`) and never logged or rendered plaintext.

## Deployment

- Production (app.ezdistro.space, db.ezdistro.space) runs on Dokploy at `dock.rastin.cloud` as project *EzDistro* → environment *production* → service *App*. It builds `Rastin-Amani/EzDistro` branch `main` and deploys **on tag**, so production only moves after a commit push *and* a tag. `APP_VERSION` (`app/config.py`) tracks the tag.
- The Docker image runs **web + `WORKERS` supervised worker slots in one container** (`docker-entrypoint.sh`; default 4, each slot gets `WORKER_ID=worker-N`). The entrypoint forwards SIGTERM so in-flight jobs requeue, and restarts crashed slots; a container-level `WORKER_ID` is deliberately ignored.
- Server env is per application, set in the UI or via `POST /api/application.saveEnvironment` with an `x-api-key`; that endpoint also requires `buildArgs`, `buildSecrets` and `createEnvFile` (omit them → 400). Saved env reaches the container only on the next deploy/restart, so never change `BILLING_PROVIDER`/`LLM_*` against an old image without deploying the code that reads it.

## Checks

```bash
make lint       # ruff check + ruff format --check (format is enforced, not just lint)
make typecheck  # mypy app/  (tests excluded)
make test       # pytest tests/ -q
make check      # lint -> typecheck -> test
```

- CI runs the same three steps on push to `main` and every PR (`.github/workflows/ci.yml`). Commit/PR conventions are in `CONTRIBUTING.md` (conventional-commit subjects; `make check` before a PR).
- **Tests need no live services**: an in-memory fake PocketBase (`tests/fakes.py`, with unique-constraint + filter emulation) and fake providers. ~1,100 tests take **~5 min**; a few real-time engine tests (`test_performance.py`, `test_failure_engineering.py`, `test_production_smoke.py`) dominate, so give `make test` a long timeout. Iterate with `.venv/bin/pytest tests/test_engine.py -q`.
- `tests/test_jobs_advanced.py::test_retry_uses_jittered_backoff` is **flaky** (wall-clock jitter bounds) — rerun before debugging.
- `app/scripts/benchmark.py` is a **heavy load-test** (real engine + handlers, fake providers; defaults 10 concurrent jobs / 100 topics), not a fixture; excluded from mypy.
- **mypy + structlog**: `logger.info("evt", key=value)` trips `call-arg`; whitelist modules using it in `[[tool.mypy.overrides]]` in `pyproject.toml`.

## Architecture rules

- **Layering**: `app/domain/` pure & I/O-free; `app/repositories/` only PocketBase; `app/providers/` only external APIs; `app/services/` orchestrates. In practice `app/api/` uses repositories for access control and `projects.py` wires providers for integration health. Long-running work lives **only** in job handlers, never request handlers.
- **Job handlers self-register** with `@register_job("type")`; the imports in `ensure_registered()` trigger that. Handlers live in `app/services/`. `JOB_TYPES` in `app/jobs/handlers.py` is the single source of truth (the worker and `app/api/jobs.py` derive from it): a new type needs an entry there plus the decorated handler and module import.
- **Providers are table-driven**: subclass the protocol in `app/providers/base.py`, register the class in `registry._load_adapters()`; it then appears in the UI dropdowns. No provider-specific branches elsewhere.
- **PocketBase clients use `auto_snake_case=False`** (`app/pb.py`), so field names stay **camelCase** end-to-end. Never "fix" them to snake_case. Admin auth falls back `_superusers` → `_admins` for PB < 0.23.
- **Parasite** (`app/api|domain|repositories|services/parasite.py`): scope-first off-site promotion. `parasite_pages` is the observed page inventory; campaigns live in the existing 2 `distribution_*` collections (scope/mode/schedule fields). Publishing accounts are `integrations` rows with category `parasite` (encrypted `secretsEnc`) and adapters in `app/providers/parasite.py`. `parasite_tick` runs from the schedule poll: automatic campaigns plan/write/publish; any active campaign publishes a piece whose schedule is due. `parasite_preflight` runs daily and on connect (one cheap authenticated call per account; a failure disables that account), and `parasite.api_sunset` is logged within 90 days. Links are UTM-tagged (`utm_source`/`utm_medium=parasite`), per-post cost is stored in `costUsd` and refused before sending past `distribution.dailyCostCapUsd`, and the public page is read back after publish into `verificationStatus`/`observedRel`/`canonicalUrl` (403 or no public page → `unverifiable`). Ambiguous platform responses set `publishState="uncertain"` and are never retried automatically; a 401/403 disables that account. Publishing records a real id/URL — never equates it with indexing, ranking or conversions. The legacy distribution flow (`distribution_sync` etc.) still prepares manual drafts for article/topic sources.
- **Multilingual** is **one project per locale** (max 10), not a locale column on every table: `project_settings.multilingual` holds `{stack: none|polylang, defaultLang, languages: [{locale, lang}]}`. Articles carry `translationKey`/`translationOf`/`wpLang`/`hreflangStatus`. The WordPress publisher appends `?lang=` on create and calls `POST /wp-json/ezdistro/v1/translations` from `deploy/ezdistro-translations.php` (free Polylang cannot create a translation group); the published page is then read back for `hreflang` alternates. Details in `docs/MULTILINGUAL.md`.

## Schema & docs

- The schema (**46 collections**: 21 core, 13 SEO-research, 3 Search Console (performance, queries, refresh opportunities), 6 optional billing, 2 distribution, 1 Parasite page inventory) is defined **as code** in `app/scripts/bootstrap_pb.py` — the code wins over `docs/SCHEMA.md` / `docs/ARCHITECTURE.md`, which are committed and copied into the image but may lag.
- `docs/` is served in-app at `/help/` (auth-gated); update the relevant doc when behavior changes. Internal pricing/positioning/PRDs go in `private/` (gitignored, never copied into the image), not `docs/`.

## UI / frontend

- Mutations are HTMX POST/PUT gated by `require_hx` (`app/api/deps.py`); respond with the helpers in `app/utils.py` (`hx_toast`, `mutation_response`, `ok_with_redirect`, `delayed_redirect`, `error_response`) — not raw JSON/redirects.
- UI is **English-only** (the gettext/Persian layer was removed); dates go through `loc_date`/`loc_dt` in `app/templates.py`.
- `app/static/app.js` is a **committed minified bundle** (htmx 2 + Alpine) — don't hand-edit it and don't expect a JS rebuild script; `package.json` only automates Tailwind. CSS source is `app/static/css/input.css`; `make css` (or `make css-watch`) overwrites the committed `app/static/app.css` — rebuild before committing UI changes.
- **Sign-in is OAuth-only (Google + GitHub) via PocketBase.** `app/api/auth.py` implements the manual code exchange and keeps the OAuth `state`+PKCE verifier in a signed `oauth_state` cookie. The callback is `<request origin>/auth/oauth2/callback` (derived from the request, not a hard-coded env) and must be registered exactly at both providers. `/signup` redirects to the single `/login` page (the provider creates the account on first use). **`users.createRule` must stay `@request.context = "oauth2"`** — a locked (null) create rule makes every first-time signup fail with 403 while existing users can still log in. Never reintroduce a password form or mint session tokens by hand.

## SEO research engine

- See [`docs/SEO_RESEARCH.md`](docs/SEO_RESEARCH.md). **Facts first, AI second** — never invent search volume, CPC, competition, rankings or existence of content; Google Ads competition is *paid* competition, never organic difficulty.
- Google Ads is REST/JSON over `httpx` (`app/providers/google_ads.py`) with **zero new dependencies**; developer tokens were sunset (access rides on the Google Cloud project), so there is no developer-token onboarding. The OAuth **client** is configured **per project on the Connections tab** (integration category `google_ads`: client id / redirect URI / API version / login customer id in `configuration`, client secret + optional developer token encrypted in `secretsEnc`); `GOOGLE_ADS_CLIENT_ID`/`_CLIENT_SECRET`/`_REDIRECT_URI` (+ optional `_API_VERSION`) are only a fallback for a single shared client.
- No SERP integration is first-class (there is no `SERP_PROVIDER` setting); every optional capability (SERP, LLM clustering, embeddings) degrades gracefully.
- The Google Ads OAuth callback is a browser navigation → `RedirectResponse` with a `?ga=…` flag, not `HX-Trigger`. Refresh tokens are Fernet-encrypted via `SecretsService`; never log/render/return secrets.
