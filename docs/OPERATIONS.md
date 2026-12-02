# EzDistro Platform — Operations Runbook

Operational procedures for deploying, running, monitoring and recovering the EzDistro
platform. Audience: engineers or operators responsible for a running deployment.

```text
Documentation status:  Verified against Makefile, Dockerfile, deploy units, config, worker code
Last verified:         2026-10-25 (v1.27.3)
```

---

## 1. Topology recap

Two independent processes share one PocketBase instance:

| Process | Command | Listens |
|---|---|---|
| Web (`make web`) | `uvicorn app.main:app --reload --port 8000` | **8000** (drop `--reload` in prod; the Docker image already runs without it and binds `0.0.0.0`) |
| Worker (`make worker`) | `python -m app.workers.worker` | none (outbound only) |

External dependencies:

| Dependency | Version / notes |
|---|---|
| PocketBase | **≥ 0.23** required (collection-import API shape); auth falls back `_superusers` → `_admins` |
| Qdrant | HTTP endpoint; default `http://127.0.0.1:6333`, overridable per project integration |
| Provider APIs | LLM / embeddings / rerank / images / WordPress — configured per project in the UI |
| Google Ads, SERP | Optional research capabilities; the platform runs without them |
| Gumroad | Optional; only when `BILLING_ENABLED=true` (see [BILLING.md](BILLING.md)) |

Python 3.12 venv expected (`.venv/bin/python`). Node.js is needed only to build CSS.

## 2. First-time setup

```bash
cp .env.example .env                 # then edit values (see §4)
pip install -r requirements.txt      # or: .venv/bin/pip install -r requirements.txt
npm install && make css              # builds committed app/static/app.css
```

Create/update the schema and seed defaults (idempotent — safe to re-run):

```bash
export PB_ADMIN_EMAIL=… PB_ADMIN_PASSWORD=…   # or put them in .env
make bootstrap        # python -m app.scripts.bootstrap_pb
```

Bootstrap does, in order: import/patch all 39 collections (`delete_missing=False`),
union any new select values into live collections (`ensure_select_values`),
reconcile relation options such as `cascadeDelete` (`ensure_relation_options`),
backfill the dedicated integration `model` column, add `role`/`displayName` to
`users` and set its auth rules, seed the `app_settings` singleton + all 27 global
default prompts, seed the example billing catalog (never overwriting existing
rows), enforce OAuth-only sign-in (Google/GitHub), and promote/create the
platform admin for `SEED_ADMIN_EMAIL`.
It prints explicit confirmation lines for each step; on failure it raises with a
hint about reachability/credentials/PB version.

`SEED_ADMIN_EMAIL` / `SEED_ADMIN_PASSWORD` are read with `os.getenv`, so export them
on the `make bootstrap` command line (values that exist only in `.env` are not in the
process environment).

An alternative artifact, `pb_collections_import.json`, mirrors the same schema for a
manual import through the PocketBase Admin UI. It is generated from the code — after
any schema change run:

```bash
.venv/bin/python -m app.scripts.bootstrap_pb --export
```

`make test` asserts the file stays in sync with `COLLECTIONS`, so hand-editing it
will fail CI.

## 3. Running

### Bare metal / VM

```bash
make web       # development: --reload on :8000
make worker    # needs PB_ADMIN_EMAIL/PASSWORD at runtime
```

Run each under your process supervisor of choice. Both processes are stateless;
all durable state lives in PocketBase/Qdrant.

Example systemd units are shipped in `deploy/` and installed with
`make install-web-service` / `make install-worker-service` (they substitute `__ROOT__`
and `__USER__`). The web unit binds `127.0.0.1:8000` — put a reverse proxy in front;
add `Environment=ENV=production` there if you want JSON logs (the logger reads the
**process** environment, not `.env`).

```ini
# ezdistro-web.service (deploy/ezdistro-web.service.tpl)
[Service]
User=__USER__
WorkingDirectory=__ROOT__
ExecStart=__ROOT__/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1

# ezdistro-worker.service (deploy/ezdistro-worker.service.tpl)
[Service]
User=__USER__
WorkingDirectory=__ROOT__
ExecStart=__ROOT__/.venv/bin/python -m app.workers.worker
Restart=always
RestartSec=5
Environment=PYTHONUNBUFFERED=1
```

### Docker

Published images (built by `.github/workflows/docker-publish.yml` on `main` and
every `v*` tag, `linux/amd64` + `linux/arm64`) are the fastest path:

```bash
docker pull ghcr.io/rastin-amani/ezdistro:latest
docker run --env-file .env -p 8000:8000 ghcr.io/rastin-amani/ezdistro:latest
```

Or build locally. The included `Dockerfile` runs the web process plus a pool of
`WORKERS` worker processes (`docker-entrypoint.sh`) in one container:

```bash
docker build -t ezdistro .
docker run --env-file .env -p 8000:8000 ezdistro
# worker only:
docker run --env-file .env ezdistro python -m app.workers.worker
```

The entrypoint gives every worker slot a stable id (`worker-1…N`), forwards
`SIGTERM`/`SIGINT` to the whole pool, and restarts a crashed slot after
`WORKER_RESTART_DELAY` seconds (default 5), so `docker stop` shuts workers down
gracefully instead of killing them.

Note the image copies `requirements.txt`, `app/`, `docs/` and `docker-entrypoint.sh` —
`.env` must come from the environment (`--env-file`) since it is gitignored.

### Graceful shutdown

SIGINT/SIGTERM stop the worker cleanly: loops cancel, the job it was running
goes straight back to the queue (`job.requeued`, no lock). Metrics buffered since the
last 30 s flush are **lost** on shutdown (there is no flush-at-exit). Jobs interrupted
by a hard kill (SIGKILL / lost host) are recovered by lease expiry
(`LEASE_SECONDS`, default 300 s) — restarts never require manual cleanup. The reaper
also parks articles/topics whose job vanished, so the UI stops spinning after ~15
minutes.

## 4. Production configuration checklist

- [ ] `ENV=production`
- [ ] `SECRETS_KEY` generated and stored safely — production refuses encrypted-secret
      operations without it (there is no startup probe, so the process boots and
      fails on first use). Losing this key makes every stored integration secret
      undecryptable. Rotating it also invalidates them (re-enter credentials
      afterwards).
- [ ] `PB_URL` + `PB_ADMIN_EMAIL/PASSWORD` set (worker + bootstrap need admin creds)
- [ ] The app's public origin + `/auth/oauth2/callback` is registered
      **exactly** at both Google and GitHub (scheme, host, path; no trailing
      slash). The app builds the callback from the origin the browser reached,
      so `PUBLIC_APP_URL` being stale no longer breaks sign-in
- [ ] `make bootstrap` ran after configuring the OAuth providers — it disables
      password/OTP/MFA and prints `sign-in providers = google, github`
- [ ] `users.createRule` is `@request.context = "oauth2"` (bootstrap enforces
      it; a `null` rule blocks every first-time signup with a 403)
- [ ] Sign in once with the Google/GitHub account whose email is
      `SEED_ADMIN_EMAIL` (or re-run bootstrap after that account exists to
      promote it to `role=admin`)
- [ ] `ALLOW_PRIVATE_NETWORKS=0` (default) unless you intentionally proxy private hosts
- [ ] TLS in front of the web process — the session cookie gets its `Secure` flag
      automatically in production or on https requests
- [ ] `/docs`, `/openapi.json`, debug routes are disabled automatically in production
- [ ] Worker sizing reviewed against provider rate limits. The image defaults are
      `WORKERS=4` (container only), `MAX_CONCURRENT_JOBS=4`,
      `LLM_CONCURRENCY=4`, `EMBEDDING_CONCURRENCY=4`, `PUBLISH_CONCURRENCY=2`;
      `.env.example` ships a smaller single-box profile (2 / 3 / 4 / 2 / 1).
- [ ] Qdrant reachable and sized for your embedding dimensions (per project+model
      collections are created on first index run)
- [ ] If billing is enabled: `GUMROAD_ACCESS_TOKEN`/`GUMROAD_WEBHOOK_SECRET` set,
      every sold product linked (`gumroadProductId`, `gumroadPermalink`), and the
      resource subscriptions registered (see [BILLING.md](BILLING.md))

## 5. Health & monitoring

**Liveness probe:** `GET /health`
→ `200 {"status":"ok","version":…,"pocketbase":"ok"}` when PocketBase answers,
→ `503 {"status":"degraded","version":…,"pocketbase":"unreachable"}` otherwise.
Use it for container/orchestrator health checks; it checks PB only (Qdrant/provider
health lives in per-integration status).

**Logs:** structlog to stdout. Dev (`ENV=dev`) renders console lines; anything else
renders JSON — but the logger reads the `ENV` **process** variable, so with the
shipped systemd units add `Environment=ENV=production` if you want JSON. Correlation:
web requests carry `req_id`; workers log with job ids.
Uvicorn's access log is silenced in favour of request lifecycle events. Ship stdout
with your normal collector; there is no in-app file logging or rotation.

**In-app observability:**
- Overview (`/dashboard`) — content progress and the items needing attention.
  Derived aggregates are cached 15 s.
- Activity (`/jobs`), the dead-letter view (`/failed`), per-job event timeline with
  provider-call stats when `PROVIDER_EVENTS_ENABLED=1`.
- Workers (`/workers`) — heartbeat rows: active/stale/offline, version, counters.
- Automation (`/schedules`) — enabled/paused/overdue routines and the last schedule
  poll.
- `provider_metrics` collection — daily per `(project, provider, model, operation)`
  rows with latency histograms (P95 computed on read), token usage. Flushed every
  30 s per worker (not at shutdown).

**Retention gaps (no automated pruner exists):** `job_events`, `provider_metrics`,
`article_revisions`, `article_images` file fields and `publishing_runs` grow
unbounded by design (audit / versioned generations). Plan periodic
archiving/pruning out-of-band if volume matters.

## 6. Scaling

- **Workers:** run as many as you like on one or more machines. Atomic lease claims
  (unique `job_leases.job`) make double-execution impossible; crashed workers'
  jobs are reclaimed after lease expiry. Each worker upserts a `worker_heartbeats`
  row (unique `workerId`: hostname, pid, session counters, scheduler stats) —
  the web workers dashboard shows active/stale/offline from these beacons.
- **Provider ceilings multiply per worker:** total concurrent LLM calls ≈
  `workers × LLM_CONCURRENCY`. Tune before scaling out against provider quotas.
- **Web:** stateless — scale horizontally behind a load balancer; sessions live in
  the signed PB cookie, not server memory.
- **PocketBase:** single-writer SQLite — one PB instance; scale reads carefully and
  keep backups current.

## 7. Upgrades & schema changes

1. Read the release notes / diff of `bootstrap_pb.py`.
2. Deploy code, then re-run `make bootstrap` — it merges collection definitions
   additively (`delete_missing=False`: collections/fields removed from code are NOT
   deleted from the database).
3. Restart web + worker. A graceful stop requeues in-flight jobs immediately
   (seconds); only a hard kill waits for lease expiry.
4. If embedding model/dimensions changed for a project, trigger a full reindex
   (**Full re-index**) from the UI; collections are namespaced per model so nothing
   mixes.

## 8. Backups & disaster recovery

| Asset | Backup method | Recoverability |
|---|---|---|
| PocketBase | **You** must configure it: PocketBase's built-in backups, or a filesystem snapshot of its `pb_data` directory (SQLite). There is no backup code in this repo. **Source of truth** — projects, articles, jobs history, secrets ciphertext | Restore file, restart processes |
| `SECRETS_KEY` | Store separately from PB backups (e.g. secret manager) | Without it, encrypted credentials cannot be decrypted — re-entering them is the only recovery |
| Qdrant | Optional snapshots | Or: full reindex from WordPress (**Full re-index**) rebuilds everything deterministically from source posts + PB document metadata |
| WordPress | Out of scope (your site's own backups) | Articles always remain in PB; republishing updates existing posts |

DR drill sketch: restore PB snapshot → start web+worker with same env (incl.
`SECRETS_KEY`) → check `/health` → verify the Overview counters render → optionally
full-reindex one project into a fresh Qdrant.

## 9. Routine procedures

| Task | Procedure |
|---|---|
| Rotate a provider API key | Project → **Advanced → Connections** → edit connection → save new secret → **Test** |
| Change publishing mode | **Website setup → Publishing & automation** (`draft`/`publish`) |
| Add/remove a routine | **Automation** page or **Website setup → Scheduling & retry** (interval-based; kinds index/write/publish) — routines only fire while the website is active and a worker's schedule loop runs |
| Purge stale vectors for deleted posts | **Advanced → Site health** → **Full reindex** — the only path that deletes unseen sources' vectors |
| Requeue stuck work | Inspect the dead-letter view → **Retry** per job; running jobs self-heal via lease expiry and the reaper |
| Kill runaway generation | **Activity** → job detail → **Cancel** (cooperative; stops at next checkpoint; queued jobs are not cancelled) |
| Recover a broken article pipeline | **Articles** → open the article → **Resume <stage>** (continues from the failed step without regenerating content) |

## 10. Quick incident triage

| Symptom | First checks |
|---|---|
| Web returns redirects to login for everyone | PB reachable? `/health` 503 means auth refresh fails too — fix PB first |
| Worker idle, jobs pending | Worker process up? Its startup line lists concurrency caps; check `PB_ADMIN_EMAIL/PASSWORD`; look for `worker.poll.error` logs |
| Jobs flip to `retrying` repeatedly | Job detail error timeline names the failing provider + category (timeout/429/5xx = transient; auth/schema = permanent) |
| Index run stalls | Check the run's `lastSourceId` checkpoint and WP reachability; retry resumes from checkpoint |
| Publish failed but post exists on WP | Do NOT recreate manually — retry the publish job; orphan recovery finds the post by slug/meta and updates instead of duplicating |

Details and fixes: TROUBLESHOOTING.md · failure-mode matrix: FAILURES.md.

## 11. Known operational caveats (from the documentation audit)

1. **Unpublish flow vs schema enums** — the unpublish action writes
   `mode="unpublish"` / `status="unpublished"`, which the bootstrapped
   `publishing_runs` selects do not allow; expect validation failure until patched
   (schema migration or code fix).
2. **`generationConcurrency` has limited effect** — it is read into
   `ProjectConfig`, but section parallelism is still bounded by worker env caps.
3. **No retention pruner** for audit collections (see §5).
4. **Embedding defaults are not the global seed** — projects without explicit
   embedding settings resolve to the OpenAI-compatible adapter with
   `text-embedding-3-small` / 1536 dimensions. Set them explicitly per project.
5. **Google Ads is configured per project, not globally.** The env `GOOGLE_ADS_*`
   vars are a per-field fallback for a project's `google_ads` connection. A
   research run's refresh token lives in `google_ads_connections.refreshTokenEnc`
   (Fernet, `SECRETS_KEY`) — back up `SECRETS_KEY` as you would any integration secret.
   Research runs are stage-checkpointed, so a worker restart continues rather than
   repeating completed stages (a crash inside the keyword stage repeats that stage).
6. **The reaper runs on the schedule loop.** If the worker is down, stale articles
   are not parked and overdue routines accumulate — the **Automation** banner is the
   fastest signal.
7. **Billing is optional and has two gaps to know before enabling it:** plans are
   recorded entitlements with no feature gating, and managed-AI metering has no
   platform LLM key, so a project without its own LLM connection cannot generate
   (see [BILLING.md](BILLING.md)).

## 12. Verification commands (development)

```bash
make lint        # ruff check + format check
make typecheck   # mypy app/
make test        # pytest (~5 min, ~990 tests; no live services needed — fakes only)
make check       # all three
```

Notes: `tests/test_jobs_advanced.py::test_retry_uses_jittered_backoff` is flaky
(wall-clock bounds) — rerun it alone before debugging. `app/scripts/benchmark.py`
is a heavy load test against the real engine (defaults 10 concurrent × 100 topics);
do not run casually.
