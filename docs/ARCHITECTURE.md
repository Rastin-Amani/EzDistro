# EzDistro Platform — Architecture

A production SEO-automation platform: it **indexes** WordPress content into a vector
database and **writes** complete, SEO-scored articles from topics with an LLM, then
publishes them back to WordPress through an explicit human review workflow.

Built as a **modular monolith**: one FastAPI web process (HTMX + DaisyUI UI),
one standalone asyncio worker process, PocketBase as the source of truth, Qdrant for
vectors. No Redis, no Celery, no n8n.

```text
Documentation status:  Verified against the working tree (v1.27.3)
Last verified:         2026-10-25
Companion documents:   SCHEMA.md · CONFIGURATION.md · OPERATIONS.md · TROUBLESHOOTING.md
                       USER-GUIDE.md · FAILURES.md · SEO_RESEARCH.md · BILLING.md
```

---

## 1. System context

```
┌────────────────────┐        ┌──────────────────────────────┐
│  Web process       │        │  Worker process (asyncio)    │
│  FastAPI + HTMX    │        │  poll → claim → run handlers │
│  creates jobs      │        │  schedules → jobs            │
│  (idempotent)      │        │  heartbeat / retry / cancel  │
└─────────┬──────────┘        └───────────┬──────────────────┘
          │                               │
          └───────────┬───────────────────┘
                      ▼
             ┌─────────────────┐        vectors only
             │   PocketBase    │  ───▶  ┌─────────┐
             │ (source of      │        │ Qdrant  │◀─ worker
             │  truth)         │        └─────────┘
             └─────────────────┘
                      ▲ provider HTTP calls (worker side)
   ┌──────────┬───────┼──────────────┬───────────────┬──────────────┐
   ▼          ▼       ▼              ▼               ▼              ▼
 LLM APIs  Embedding  WordPress   Google Ads      SERP          (Qdrant
(OpenAI-   /Rerank    REST        API (OAuth;     provider       above)
 compat,   (Cohere-   application optional,       (optional,
 Gemini,   compatible) passwords  research only)  research only)
 Ollama)
```

### Data ownership

| Store | Owns |
|---|---|
| **PocketBase** | Everything relational: projects, settings (incl. image-generation, multilingual and landing-page config), integrations (encrypted secrets; categories incl. `image`, `serp`, `google_ads`), prompts (incl. `image_plan_*`, `research_*`, `cluster_*`, `opportunity_*`, `category_*`), topics, articles (incl. WordPress-mirror fields), sections, revisions, article images, documents metadata, index runs, jobs / leases / job events, publishing runs, provider metrics, schedules, worker heartbeats, app settings, project members, the 13 research collections (`google_ads_connections`/`customers`, `research_runs`/`seeds`, `keywords`, `keyword_metrics`, `keyword_volumes`, `clusters`, `competitor_pages`, `content_gaps`, `article_ideas`, `serp_queries`/`results`) and the 6 optional billing collections (`billing_products`, `billing_entitlements`, `billing_invoices`, `billing_payment_events`, `billing_usage`, `credit_transactions`) |
| **Qdrant** | Vectors + payload (chunk text, source URL, title, ids). No vector data is duplicated into PocketBase; no secrets live in Qdrant payloads |
| **External providers** | LLM generations, embeddings, reranking, WordPress posts, Google Ads Keyword Planner (research), SERP observations (research), images, Gumroad checkout/payments (optional) |

## 2. Process model

Two independent processes share the PocketBase database; correctness never depends on
worker memory.

| Process | Command | Notes |
|---|---|---|
| Web | `uvicorn app.main:app --reload --port 8000` (`make web`) | Serves the HTMX UI on port **8000**; creates jobs idempotently |
| Worker | `python -m app.workers.worker` (`make worker`) | Needs `PB_ADMIN_EMAIL` / `PB_ADMIN_PASSWORD` |

The worker runs four async tasks until SIGINT/SIGTERM:

1. **Job poll loop** — every `POLL_INTERVAL_SECONDS` (default 5): claims due jobs and
   executes them under a global semaphore. When a cycle claims nothing it backs off
   multiplicatively up to 5× the interval, resetting as soon as work is found.
2. **Schedule loop** — every `SCHEDULE_POLL_INTERVAL_SECONDS` (default 60, floor 10):
   turns due per-project schedules into jobs (idempotent per time window) and runs the
   **reaper** on the same tick.
3. **Heartbeat loop** — upserts this worker's `worker_heartbeats` row (version,
   running/completed/failed counters, schedule counters).
4. **Metrics loop** — every 30 s: flushes accumulated provider metrics to PocketBase
   and closes idle pooled HTTP clients. Buffered metrics since the last tick are lost
   on shutdown (there is no flush-at-exit).

The **reaper** (`app/services/reaper.py`) looks for work that is stale rather than
running: articles/topics parked in `generating`/`publishing` with no live job for
15 minutes are re-queued (assembly/publish) or marked `failed`, and a second
recovery exhausts the retry budget. It is what stops a crashed job from leaving the
UI spinning forever.

Any number of workers can run concurrently; atomic lease claiming makes this safe.

## 3. Code layout & layering

```
app/
  main.py            FastAPI app factory (web process); mounts routers + middleware
  config.py          pydantic-settings; all env-driven configuration
  middleware.py      AuthMiddleware: PB cookie auth + req-id correlation + gate
  pb.py              PocketBase client factories (auto_snake_case=False!)
  templates.py       Jinja2 env + locale date/number filters + status badge styles
  utils.py           HTMX response helpers (hx_toast, mutation_response, …)
  api/               HTTP/HTMX routers — auth, dashboard, projects, articles,
                     images, research, workspace, jobs, schedules, workers, logs,
                     billing, errors (+ dev-only debug)
  routes/            pwa (manifest/sw/offline), debug (dev only)
  domain/            Pure logic, zero I/O: chunker, parsing, prompt_render,
                     article_html, sanitize, seo_score, validation,
                     article_validation, keywords, images, seo_enforce, geo,
                     gutenberg, product_profile, publishing_category
  schemas/           Pydantic models for LLM outputs & retrieval results
  repositories/      The ONLY code that talks to PocketBase (42 collections)
  providers/         External adapters behind protocols + table-driven registry
                     (llm, embedding, reranker, vector_store, publisher, image,
                     serp, google_ads, keyword_source, payments)
  services/          Orchestration: indexing, writing, publishing_service,
                     retrieval, internal_linking, link_building, landing_page,
                     scheduler, reaper, secrets, settings, stats, metrics,
                     revisions, outline_editor, prompt_service, wordpress_sync,
                     wp_categories, topic_import, project_clone, billing, and the
                     research engine (research, research_keywords,
                     research_competitors, research_clustering,
                     research_opportunities, research_handoff, research_import,
                     google_ads)
  jobs/              Engine: state machine, claim/heartbeat/retry/finalize,
                     handler registry (@register_job), JobContext
  workers/worker.py  Worker entrypoint
scripts/bootstrap_pb.py  Idempotent schema bootstrap (source of truth for schema)
```

Layering conventions (by convention, not enforced):

- `domain/` is I/O-free and unit-testable.
- `repositories/` only touch PocketBase.
- `providers/` only touch external APIs; they never know PocketBase exists.
- `services/` orchestrate repositories + providers.
- Long-running work lives **only in job handlers**, never request handlers.
- `app/pb.py` sets `auto_snake_case=False`: field names stay camelCase end-to-end.

## 4. Web request lifecycle

1. `AuthMiddleware` assigns an 8-char `req_id`, binds structured-log context, resolves
   the `pb_auth` cookie against the PocketBase `users` collection, and gates access:
   unauthenticated requests are redirected to `/login` (303); HTMX requests get
   `200` + `HX-Redirect` instead of a body, except public paths
   (`/login`, `/signup`, `/auth/oauth2/*`, `/webhooks/*`, `/static/*`,
   `/manifest.json`, `/sw.js`, `/favicon.ico`, `/health`, `/openapi.json`, `/docs`,
   `/offline`, and `/`).
2. Route dependencies enforce authorization:
   - Platform roles: `users.role ∈ {admin, member}`. Global admins see everything.
   - Project membership: non-admins are restricted to projects where they have a
     `project_members` row (role `owner > admin > editor > viewer`). An empty
     membership list means **no** access anywhere.
   - `ensure_record_in_project()` rejects records addressed by raw id that belong to a
     different project (anti ID-substitution guard).
   - Mutations additionally require a member role of owner/admin/editor;
     destructive/administrative operations require owner/admin.
3. Mutations are POST/PUT gated by `require_hx` (the `HX-Request` header must be
   present) — a lightweight CSRF mitigation for the HTMX front end.
4. Responses use the helpers in `app/utils.py` (`hx_toast`, `mutation_response`,
   `ok_with_redirect`, `delayed_redirect`, `error_response`) — user-facing toast messages,
   HX event triggers, never raw JSON from UI routes.

Authentication is PocketBase-native **OAuth2 only** (Google and GitHub). There is
no password sign-in: `make bootstrap` disables password/OTP/MFA on the `users`
collection and enables the two providers. There is a **single page**: `/login`
(or `/signup`, which redirects there) asks PocketBase for the enabled providers,
appends the app callback (`<request origin>/auth/oauth2/callback`) to each
provider URL, and keeps the one-off `state` + PKCE `codeVerifier` in a signed,
HttpOnly `oauth_state` cookie (10 min, path `/auth`). The provider returns to
`GET /auth/oauth2/callback`, the app exchanges the code with
`users.auth_with_oauth2`, and stores the token in the `pb_auth` cookie
(`HttpOnly`, `SameSite=Lax`, `Secure` when in production or arrived over TLS,
30-day max-age). `POST /login` is intentionally gone but answers 303 to
`/login?error=password` so stale cached forms never 405; `POST /logout` clears
both cookies. Sign-up is the same action — PocketBase creates the record on the
first provider login (role `member`), and links an existing record by verified
email. That first-time create runs through `users.createRule`, which bootstrap
sets to `@request.context = "oauth2"` (direct REST creates stay blocked); a
locked rule makes every new signup fail with 403 while existing users still log
in.

Dev-only surface (disabled when `ENV=production`): Swagger UI at `/docs`,
`/openapi.json`, and a debug router.

## 5. Job engine

The engine (`app/jobs/engine.py`, `app/jobs/state.py`) is the heart of both pipelines.
Every decision is re-read from PocketBase, so a worker may crash at any point without
losing or duplicating work.

### 5.1 States and transitions

Job status enum (PocketBase select): `pending | running | completed | failed | cancelled | retrying`.
There is **no separate `claimed` status** — claiming moves a job straight to `running`
(`job.claimed` is only an *event*).

```mermaid
stateDiagram-v2
    [*] --> pending: create (idempotency key)
    pending --> running: claim (unique lease)
    retrying --> running: claim after backoff
    running --> running: lease expired → re-claimed by another worker
    running --> completed: success
    running --> failed: permanent error / retries exhausted
    running --> retrying: transient error (attempts left)
    running --> pending: graceful shutdown requeue
    running --> cancelled: cancel acknowledged at checkpoint
    pending --> cancelled
    retrying --> cancelled
    failed --> retrying: manual retry (retry_failed_job job)
    completed --> [*]
    cancelled --> [*]
```

Transitions are validated centrally (`validate_transition`) on the claim path;
`cancel`, `requeue`, `fail` and `schedule_retry` write status directly.

### 5.2 Claiming (atomic)

Each poll cycle fetches up to 100 candidates (50 fresh + 50 stale):

- **fresh**: `(status = pending || status = retrying) && availableAt <= now`,
  ordered by priority desc, created asc;
- **stale**: `status = running && leaseExpiresAt < now` (crash recovery).

The claim is a compare-and-swap built on the **unique index on `job_leases.job`**:
inserting the lease row wins; losers back off. If the existing lease is already
expired it is deleted and the acquire retried once (abandoned-job recovery). After
acquiring, the winner re-reads the job, verifies it is still claimable, transitions it
to `running` with lock fields (`lockedBy`, `lockedAt`, `leaseExpiresAt`, `startedAt`)
and emits `job.claimed`.

### 5.3 Execution

Per claimed job the engine:

1. Emits `job.started`.
2. Loads `ProjectConfig` (project + merged flat settings + resolved active prompts +
   global LLM defaults — ~7 queries, cached for 60 s per project).
3. Builds a lazy `ProviderStack`: providers are constructed on first access and wrapped
   in bounded-concurrency proxies (`BoundedLLM`, `BoundedEmbedding`, `BoundedPublisher`).
   A publish-only job never constructs (or fails on) LLM/embedding credentials.
4. Starts a **heartbeat task**: every `HEARTBEAT_INTERVAL_SECONDS` (default 15) it
   extends `heartbeatAt` + `leaseExpiresAt` on the job and the lease row.
5. Runs the registered handler with a `JobContext` (progress, stage events, structured
   info/warning/error events, cancellation checkpoints).
6. Finalizes:
   - return value → `completed` + `result` JSON;
   - `JobCancelled` → `cancelled`;
   - `ProviderError` → classified by `retryable`;
   - any other exception → treated as **transient** (retryable) with the traceback tail
     (last 2000 chars) stored in error details;
   - unknown job type → permanent failure.
7. Releases the lease and closes the providers that were actually built.

### 5.4 Retries, backoff and Retry-After

A transient failure with attempts remaining marks the job `retrying`:

```
delay = min(backoff_base × 2^(attempts−1), backoff_max) × uniform(0.5…1.5)
delay = max(delay, provider_retry_after_seconds)   # when the provider sent Retry-After
availableAt = now + delay
```

`backoff_base` (30 s) and `backoff_max` (3600 s) come from the project's
`retryPolicy`; `max_attempts` comes from the job row (the write pipeline copies it
from `retryPolicy`, most other enqueue sites use 3). When retries are exhausted — or the error
is permanent (`PermanentError`: bad credentials, invalid requests, schema/validation
failures) — the job lands in `failed` with `errorCode` / `errorMessage` /
`errorDetails`. Only a human retry (`retry_failed_job` job or the UI button) revives a
failed job.

Adapter-level retries are independent: `with_retry` in `app/providers/http.py` wraps
single provider calls (default 3 attempts, exponential base delay 2 s) and captures
the provider's `Retry-After` header into error details so the job layer can honor it.

### 5.5 Cancellation

The UI sets `cancelRequested` on the job (`POST /jobs/{id}/cancel`). Handlers call
`ctx.check_cancelled()` at checkpoints (between posts, between sections, between
batches); when set, `JobCancelled` is raised, the current step finishes cleanly and
the job becomes `cancelled`. Only *running* handlers observe the flag: cancelling a
`pending`/`retrying` job records the request but the job still runs when claimed.

### 5.6 Idempotency

Every job carries a unique `idempotencyKey`; creating a duplicate returns the existing
record instead of raising. Keys used by the system include:

- section generation: `generate:section:{sectionId}`
- assembly: `assemble:article:{articleId}:{timestamp}`
- scheduler windows: `index:project:{projectId}:{scheduleId}:{window}` and
  `write:article:{topicId}:{window}` — `window = epoch // interval`,
  so a worker restart inside the same interval never double-fires a schedule.
- publish and single-document index keys are action-scoped and include the second
  they were created, so a double-click in the same second deduplicates but a
  deliberate second trigger later does not.

Handlers are idempotent by construction (deterministic point IDs, unique constraints,
update-instead-of-create guards); execution is at-least-once, side effects are
effectively-once. See FAILURES.md for the crash matrix.

### 5.7 Event timeline

Append-only `job_events` rows (never updated) form the audit trail shown in the UI:

| Event | Emitted when |
|---|---|
| `job.created` | job record created |
| `job.claimed` | worker won the lease |
| `job.started` | handler begins |
| `job.stage_started` / `job.stage_completed` | pipeline stage boundaries |
| `info` / `warning` / `error` | handler progress notes |
| `job.provider_error` | classified provider failure |
| `provider_call` | every provider call (only when `PROVIDER_EVENTS_ENABLED=1`) — size/latency/tokens, never content |
| `job.retry_scheduled` | transient failure scheduled for retry |
| `job.requeued` | a running job was put back to `pending` on worker shutdown |
| `job.completed` / `job.failed` / `job.cancelled` | terminal states |
| `config.model_changed` | AI-model configuration change audit |

### 5.8 Registered job types

Thirty-two types, listed in `JOB_TYPES` (`app/jobs/handlers.py`) — which the worker
and `app/api/jobs.py` derive from — and self-registered via `@register_job(...)`
(imports triggered by `ensure_registered()`):

| Type | Purpose |
|---|---|
| `index_project` | Full/incremental WordPress indexing run (resumable) |
| `index_document` | Index/re-index a single WordPress post |
| `write_article` | Orchestrator: topic → outline → section jobs → assembler |
| `generate_outline` | Outline-only granular job |
| `generate_section` | One independent job per article section |
| `assemble_article` | Wait for sections, assemble, validate + editorial QA → review (auto-chains `plan_article_images` when an image-plan prompt resolves) |
| `publish_article` | WordPress publish/update/unpublish (idempotent, audited; uploads images, sets featured media) |
| `notify_search_engines` | IndexNow push of a live URL (Bing/Yandex/Naver/Seznam/Yep); queued by publish/update and by the Index Now page (§6.11) |
| `build_internal_links` | Add one contextual inbound link on up to 3 already-published related pages (§6.9) |
| `audit_article_links` | Scan one article's `finalHtml`, classify anchors R1–R11, store a `link_fixes` plan (§6.9) |
| `repair_article_links` | Re-validate and apply one stored link plan, then queue a `publish_article` update (§6.9) |
| `ingest_search_console` | Read the last 28 complete days from Search Console and detect refresh opportunities (§6.9a) |
| `content_refresh` | Propose, guard, apply and publish one evidence-backed article refresh (§6.9a) |
| `retry_failed_job` | Human retry: resets a failed target job to `retrying` |
| `plan_article_images` | LLM image plan: exactly one cover + ≤ `imageMaxInteriorImages` interiors (§6.6) |
| `generate_cover_image` | Generate the cover slot (role-scoped provider/model, fallback on failure) |
| `generate_interior_image` | Generate one interior slot (`sectionKey` bound) |
| `generate_article_image` | Generic single-image generation entry point (same pipeline as role jobs) |
| `optimize_article_image` | Decode + quality-gate + re-encode to WebP/AVIF/JPEG + small variant |
| `publish_article_image` | Upload one image to the WP media library (idempotent via stored media id) |
| `wordpress_sync` | Mirror WordPress posts into `articles` (research engine; §6.8) |
| `research_run` | The research pipeline (§6.7) |
| `analyze_landing_page` | Fetch the project's landing page and store a factual product profile (§6.10) |
| `find_distribution_opportunities` | Match one source piece against the code platform catalog (optional SERP evidence; provisional without it) |
| `generate_distribution_draft` | Write one destination-specific contribution with a deliberate link decision |
| `distribution_sync` | On publish/update: resolve pending links, flag stale drafts, optionally start a campaign |
| `parasite_refresh_pages` | Observe the site's real pages (sitemap, home links, WordPress, articles) into `parasite_pages` |
| `parasite_plan` | Scope-first planning: rank uncovered pages, assign platform/account/format and a multi-link plan |
| `parasite_generate_draft` | Write one complete platform piece with `[[LINK]]` tokens from verified page material |
| `parasite_publish` | Publish through the selected account's adapter; records id + URL, never equates it with ranking |
| `parasite_preflight` | Daily/on-connect capability check; a failure disables that account |
| `parasite_tick` | Autonomous heartbeat: plan/write for automatic campaigns, publish due pieces, flag stale `publishing` as uncertain |

Adding a type = implement a handler decorated with `@register_job(...)` and add it to
`JOB_TYPES` (the worker and jobs API read that single list).

## 6. Pipelines

### 6.1 Writer pipeline (`write_article` orchestrator)

```
topic → config + prompts → retrieval context → outline (LLM)
  → strict schema validation (+ one repair pass) → immutable outline snapshot
  → section records (outline IS the ordered rows)
  → N independent generate_section jobs → assemble_article
  → whole-article validation → LLM editorial QA (+ one repair) → review
  → (auto-publish only for schedule-generated articles that clear the score gate)
```

Details verified in `app/services/writing.py`:

- **Topic gating**: accepted source statuses are `queued`, `planned`, `failed`,
  `outline_ready`. A topic stuck in `planning` (crash artifact) is reset
  to `planned` and resumed. `cancelled` is deliberately excluded so cancelling
  stops a queued write. Topics already in the pipeline are skipped when their
  article exists. On any failure the topic (and article, unless published/in review)
  is marked `failed`.
- **Outline generation**: builds retrieval context (query = topic title + keyword),
  renders stored prompts via safe regex substitution, generates, extracts JSON,
  validates against a strict pydantic schema (`ArticleOutline{title, slug,
  sections[{heading, content_brief, internal_links[]}]}`). Invalid output triggers
  exactly **one** repair pass using the `validation` prompt (raw output truncated to
  12 000 chars); failure raises. Slug falls back deterministically to a slugified title.
- **Resume semantics**: if the article already has a saved outline (version > 0) and
  regeneration was not requested, the saved outline is reused. Regeneration first
  snapshots the previous full article as a `checkpoint` revision — history is never
  destroyed.
- **Section fan-out**: one `generate_section` job per section (parent-linked, inherits
  topic priority, `max_attempts` from the project retry policy) plus one
  `assemble_article` job whose attempt budget is deliberately generous
  (`max(10, 3×sections + 30)`).

**Section generation** (`generate_section`): marks the row `generating`, renders the
section prompts (built-in fallbacks exist for empty prompts), calls the role-configured
LLM, normalizes + sanitizes the HTML, and validates it with `SectionValidator`
(structural balance, forbidden patterns such as `<script>`/`<iframe>`/event
handlers/`javascript:` URLs/markdown fences/raw wrappers, no H1, minimum length).
Invalid output fails the section permanently — garbage is never silently accepted.
Valid output is persisted immediately with provider, model, token usage, latency and
the active `section_user` prompt version.

**Assembly** (`assemble_article`): if sections are still pending it raises a
transient error carrying `retry_after_seconds=20` (the engine reschedules it — a
deterministic wait). A pending section whose `generate_section` job no longer exists
can never finish, so the pipeline marks those sections failed and the article fails
explicitly instead of waiting forever. If any section failed, the article fails.
Otherwise:
ordered `done` sections → `build_article_html` (deduped H2 headings, sanitized, no
arbitrary separators, intended internal links preserved) → `ArticleValidator`
(minimum word count configurable via `minArticleWords`, default 300) → **editorial QA
pass** (`article_qa_*`: critical/high findings trigger one `article_repair_*` pass,
re-validated deterministically; the verdict is stored under `validation.qa` and shown
on the review page) → report stored
on the article → deterministic SEO score computed → final HTML persisted → revision
snapshot (`kind=generated`) → topic moves to `review` → image planning chained.

**Auto-publish** is opt-in per project (`autoPublish.enabled`). It applies only to
articles whose writer job was triggered by a schedule: score ≥ `min_score` (default
90) sets the article to `approved` and queues `publish_article`; below the threshold
the writer regenerates up to `max_attempts` (default 3) and then leaves the article in
review. Manual **Write** never auto-publishes.

### 6.2 Review → publish workflow

Generated articles do not publish until they are approved — except when the project
turns on auto-publish for scheduled runs (§6.1). The explicit workflow:

```
generated → review → approved → publishing → published
                 └── send back ──→ sent_back ──→ regenerate
```

Publishing is gated **in the job handler**, not just the UI: allowed from `approved`,
from `published` for updates (content refresh), from **any** `failed` state (retry of
a first publish or of a failed refresh), and from `publishing` as crash recovery when
the article was already published or this same job has a run record. Anything else is
refused as a permanent error. Publishing also waits (transient retry) while image jobs
for the article are still queued, so a post never goes live before its images exist.

Safe publishing (`app/services/publishing_service.py`):

1. Leading `<h1>` is stripped (WordPress themes render the title themselves).
2. Publishing mode comes from project settings (`publish` by default, or `draft`).
3. Every attempt writes a `publishing_runs` row (attempt number,
   mode, timestamps, response metadata, errors), updated in place with the outcome,
   with a fresh request id.
4. If the article already has a `wordpressPostId` → **UPDATE** that post (never
   duplicate), refusing when another article in the project already points at the same
   post. Otherwise the article slug is made unique within the project first, then the
   adapter looks up an orphaned post by slug (recovery from a crash between WP create
   and storing the id) and updates it only when no other article owns that post; only
   if none exists is a new post created, tagged with `ezdistro_article_id` /
   `ezdistro_request_id` meta.
5. Success records post id + URL on the article (plus the WordPress category);
   topic → `published`. In `publish` mode it then chains `index_document` (the live
   post joins the retrieval corpus immediately), `build_internal_links` (§6.9) and
   `notify_search_engines` (§6.11). Draft pushes chain none of them.
6. Unpublish sets the WordPress post to **private** (WP has no true unpublish) —
   requires a stored WP post id. ⚠️ See §11: the unpublish path currently writes enum
   values the bootstrapped schema does not allow.

### 6.3 Indexer pipeline (`index_project` / `index_document`)

```
load settings → resolve WP publisher → ensure Qdrant collection (dimension check)
→ paginated id-ordered fetch (per_page=100, published posts only)
→ per post: strip HTML → sha256 content hash → compare stored metadata
    ├─ unchanged (hash + model + dims + chunk count match) → skip (or metadata-only update)
    ├─ changed/new → upsert metadata (status=pending) → chunk → batch embed
    │               → Qdrant upsert (stable point ids) → mark indexed
    └─ empty text → skipped counter
(checkpoint counters + lastSourceId every 10 documents)
```

- **Freshness is decided by content hash** plus a chunk-count guard and an embedding
  model/dimension match — never by mere existence of the post id. Records left
  `pending` by crashed runs are always re-indexed.
- Runs are **resumable**: progress persists every 10 documents (`lastSourceId`);
  a retried run continues from its checkpoint. Per-post failures increment a counter
  and do not abort the run.
- Metadata-only changes (title/URL) update the document record **and** the vector
  payloads without re-embedding.
- **Full reindexes** (`payload.full=true`) additionally delete stale vectors: points
  whose `source_id` was not seen during the run (document replacement), deleted in
  batches of 100. Incremental runs never delete.
- Qdrant collections are namespaced per project+model: `ezdistro-{slug}-{model}`
  (sanitized, ≤63 chars). Point ids are stable `{slug}:{wp_post_id}:{chunk_index}` →
  idempotent upserts. Dimension mismatches fail fast as permanent errors.
- Run counters (discovered / unchanged / changed / indexed / skipped / failed /
  elapsed) persist on the `index_runs` record and render in the UI.

### 6.4 Scheduler

Interval-based per-project schedules (`kind`: `index`, `write` or `publish`). The
worker's schedule loop picks up due schedules of **active** projects and creates the
matching job with a window-derived idempotency key (§5.6), then advances `nextRunAt`
by the interval. Cron expressions are not supported (deliberate non-goal).

### 6.5 Manual retry

`POST /jobs/{id}/retry` enqueues a `retry_failed_job` job whose handler resets the
target to `retrying` (immediately claimable). It is a no-op unless the target is
actually `failed`.

### 6.6 Image pipeline (`plan_article_images` → generate → optimize → publish)

Article imagery is data-driven: model ids live in `project_settings`
(`imageCoverProvider/Model`, `imageInteriorProvider/Model`,
`imageFallbackProvider/Model`), never hardcoded in the pipeline.

```
assemble_article (auto-chain) → plan_article_images (1 LLM call)
  → per slot: generate_cover_image / generate_interior_image
      → optimize_article_image → ready
publish_article → ensure_wp_media per image → placeholder resolution
  → WP create/update → set_featured_media (cover)
```

Details verified in `app/services/image_planning.py` + `app/services/images.py`:

- **Planning**: requires article content (`finalHtml`/`generatedContent`), else a
  permanent error. Builds prompt context (title, keyword, language, section
  headings, style profile, density cap from `recommended_interiors`: <400 words →
  0, <900 → 1, <1800 → 2, <3200 → 3, else 4, clamped by `imageMaxInteriorImages`
  default 4). The LLM returns strict JSON (exactly one `cover`, purposeful
  interiors only — decorative/repetitive images forbidden by the seeded
  `image_plan_*` prompts and `validate_plan`). The snapshot persists on
  `articles.imagePlan` (+ `imagePlanVersion`). Visual prompts use
  `imagePromptLanguage` (default `en`); `alt_text`/`caption` always use the
  article language; no text is ever rendered inside images.
- **Generation chaining**: the plan handler queues one generation job per slot
  (idempotency `image:{role}:{sectionKey}:{articleId}:v{version}`,
  `max_attempts = max(48, imageMaxRetries)` — a transient provider outage is not
  an article defect, and a budget in the minutes kills the article), skipped with
  a warning when no active `image` integration exists. Role jobs resolve
  provider/model from the slot role (cover vs interior) with configured fallback
  on failure.
- **Versioning**: `article_images` holds one row per generation
  (`(article, role, sectionKey, version)` unique); `active` marks the selected
  one. Regenerate creates version+1; rollback flips `active`. Successful rows
  are never overwritten.
- **Quality gate + optimization**: bytes are decoded and validated *before*
  storage (dimensions, format); `optimize_article_image` re-encodes to
  `imageOptimizationFormat` (default `webp`, `avif`/`jpeg` supported) plus a
  `-640` small variant. A re-optimized image keeps its old `wordpressMediaId` —
  WordPress serves the previous file until the next publish re-attaches.
- **Publish integration**: `publish_article` calls `apply_images_to_html`
  (pre-publish validation, idempotent media upload via stored media id,
  placeholder resolution), then `set_featured_media` for the cover (drives
  `og:image`). A missing cover blocks publishing unless the payload sets
  `publishWithoutCover=true`.
- **Management**: the article workspace **images pane** (`_images_pane.html`)
  shows plan version, per-slot versions, prompts, and regenerate/use actions;
  the project **Article images** settings tab (`tabs/images.html`) edits all
  `image*` settings plus a one-click generation test that replicates real
  cover-request dimensions.

### 6.7 Research pipeline (`research_run`)

The SEO research engine (`app/services/research*.py`, handlers in
`app/services/research.py`) turns real demand data into an article roadmap. It is
**facts first, AI second** — it never invents volume, CPC, competition or rankings;
Google Ads competition is *paid* competition, never organic difficulty. Full detail
lives in [SEO_RESEARCH.md](SEO_RESEARCH.md); the shape is:

```
validate → wordpress_sync → keyword_collection → competitor_crawl → serp
  → clustering → gaps → opportunities → finalize
```

- **Stage summaries** are written into `research_runs.stageState` after each stage
  finishes; a re-run or worker restart skips a stage whose summary already exists.
  A crash **inside** a stage repeats that stage (Google Ads batches re-run; stored
  keyword rows are not duplicated).
- **Keyword sources** (three): free autocomplete **harvest** (`researchType="harvest"`,
  `keyword_source`/`autocomplete` adapter, no credentials), Google Ads Keyword
  Planning (GAQL/REST via `app/providers/google_ads.py`), or an uploaded Keyword
  Planner CSV/XLSX (`research_import.parse_keyword_file`, stdlib-only) with
  `researchType="import"`. Metrics/volumes persist (`keyword_metrics`,
  `keyword_volumes`) keyed per run/targeting. Harvest and import runs store demand
  only where the file/data provides it — never estimates.
- **Competitor crawl** is sitemap-first, robots-respecting, cached by content hash
  (`competitor_pages`). **SERP** is optional (`serp_queries`/`serp_results`); without a
  provider the SERP component is simply excluded and reported as unavailable.
- **Clustering** modes: `auto` (embedding if available, else lexical),
  `deterministic` (pure lexical, zero AI), `embedding`, `llm` (degrades to
  deterministic per failing batch).
- **Opportunities** (`article_ideas`) are scored transparently (`scoreVersion`,
  `scoreComponents`) and classified `generate`/`update`/`expand`/`support`/`reject`.
  Operators can accept, reject, mark `roadmap`, act in bulk, cancel/resume a run and
  export opportunities or keywords as CSV.
- **Handoff** (`research_handoff.accept_opportunity`): an accepted idea becomes a
  planned topic (keyword + cluster); for `update`/`expand` of an existing page the
  topic points at that page and its keyword/cluster are refreshed. The content brief
  stays on the idea — it is not copied onto the topic. The writer creates the article
  when the topic is actually written. The engine never writes or publishes itself.
- **Run cache**: `ResearchRunRepo.fingerprint(targeting, seeds)` reuses an identical
  previous run unless **Refresh cached data** is ticked. Harvest and import runs are
  not fingerprinted (they always create a run).
- Job key `research_run:{runId}` makes double submission a no-op.

### 6.8 WordPress synchronisation (`wordpress_sync`)

`app/services/wordpress_sync.py` mirrors WordPress posts into the existing `articles`
collection (auto-creating a topic per post, since `articles.topicId` is required) so
existing WP content appears in the **same Articles section** as generated drafts,
marked with `source=wordpress` (the list shows status/words/date; the mirror fields are
available on the record and to the sync itself). Remote identity is
`(project, wordpressPostId)`; a cheap paged
inventory (`id, status, modified`) runs first and full content is fetched only for new
or changed posts. Local edits are never overwritten — a remote change over local work
flags `syncStatus='update_available'`; remote deletions flag
`remoteStatus='deleted'`/`syncStatus='remote_deleted'`. Changed published posts are
handed to the existing indexing pipeline (`index_project`/`index_document`).

## 6.9 Inbound internal link building (`build_internal_links`) and link repair

A new article ships with outbound internal links. `app/services/link_building.py`
closes the other half: it asks the retrieval store which already-published pages are
most related to the new article and adds **one contextual link to each** (max 3).

- Text-preserving by construction: no LLM, no rewriting. It only wraps an existing
  whole-word occurrence of the new article's keyword or title inside a text node, and
  never touches text inside an existing `<a>`.
- A page with no safe occurrence, or one that already links to the target, is
  skipped.
- Only the live post's `content` field is sent to WordPress; nothing else about the
  post changes, and each edited post is re-queued for indexing (`index_document`).
- Triggered automatically after a successful live publish (`mode=publish`).
- **The vector store is an optimisation, not a dependency.** When embeddings or
  Qdrant fail, both this job and the writer's outline prompts fall back to
  `published_link_candidates()` (`app/services/internal_linking.py`), which ranks the
  project's own published pages in PocketBase lexically. Without it, a provider
  outage silently produced articles with no internal links at all.
  `app/scripts/backfill_internal_links.py` repairs articles published during such an
  outage (contextual links where the text allows).

The assembler (`build_article_with_links`) uses the same planner: outline links are
wrapped inside existing sentences, and at most three links whose sentence does not
exist remain in a trailing `Related` list with `links.needsReview` set. A `Related`
list is never treated as contextual coverage.

**Audit and repair** (`app/domain/link_audit.py`, `app/domain/link_repair.py`) run as
per-article jobs, never in a request handler:

- `audit_article_links {articleId, httpCheck?}` scans `finalHtml` once with an
  offset-preserving tag scanner and classifies anchors R1–R11 (related block,
  contextual, anchor mismatch, wrong target, confirmed-dead, unknown internal,
  duplicate, orphan/missing target, external-in-place, density, heading). It reports
  contextual coverage (internal link inside a paragraph) and stores the plan in
  `link_fixes`; the list-page summary is `articles.linkAuditedAt` / `linkIssueCount`.
- `repair_article_links {articleId, fixId}` re-validates the plan against the current
  body (a changed hash means recompute, never apply stale offsets), snapshots a
  `checkpoint` revision, then applies only text-preserving operations: wrap an
  existing phrase, unwrap a confirmed 404 / duplicate / heading / over-density link,
  and remove or trim the Related block (max 3 leftovers, needs review). "Click here"
  anchors, wrong targets and missing sentences are reported and left alone. The
  result is pushed through the normal `publish_article` update job.
- After that push, the publisher reads the post back. A repair becomes `verified`
  only when the anchors are actually present, there are no new duplicates, the
  Related block is gone when planned, and the word count did not move more than 2%.
  A mismatch sets `unverified` with the missing anchors and never fails the publish
  or retries identical content; a read-back failure leaves it `applied`.
- Project settings `linkRepair` set `autoApply` (default on), `maxPerParagraph` (1),
  `maxPerArticle` (4), `minParagraphChars` (80) and `pilotBatch` (20).

## 6.9a Search Console ingestion and content refresh (Phase 2)

Search Console is the only first-class demand source for refreshing existing pages.
Facts first: every number below comes from Google's Search Analytics rows, and the
expected-CTR table used to flag a gap is an **internal heuristic**, labelled as such
in the evidence payload.

**Connection.** One `integrations` row per project with `category="search_console"`
stores `property`, `client_id` and `redirect_uri` in `configuration`; the client
secret and refresh token are Fernet-encrypted in `secretsEnc`. The OAuth scope is
`https://www.googleapis.com/auth/webmasters.readonly`. The callback must be
registered exactly as `<request origin>/integrations/search-console/callback`;
in production that is
`https://app.ezdistro.space/integrations/search-console/callback`
(`/auth/search-console/callback` is kept as an alias). The browser navigation
returns to `/projects/{id}?tab=opportunities&gsc=…`, not an `HX-Trigger`.

**Ingestion** (`ingest_search_console`, manual or the `search_console` schedule).
Reads the last 28 complete days, ending `today − 3` because the API lags. Two
queries: `[date, page]` daily totals and `[page, query]` (top 20 per page by
impressions). Rows are upserted on their natural keys (`search_performance` unique
per page/day; `search_queries` per page/query/window). A 25,000-row request page and
a 100,000-row run cap are logged when reached — the tail is never silently treated
as zero. Retention is 13 months. Each run writes `searchConsole.lastSyncAt`,
`lastError` and `rows` to project settings and marks the integration healthy or
unhealthy, then calls the detector.

**Detection** (`app/services/opportunities.py`, no LLM). Five kinds, each requiring
supporting rows: `ctr_gap` (impressions and position thresholds, CTR far below the
internal benchmark), `striking_distance` (positions 11–20 by default with
impressions/clicks), `query_mismatch` (an evidenced query absent from the page's
title and H2s), `decay` (clicks down beyond the ratio while impressions held within
tolerance, above a click floor), and `cannibalization` (several project pages
ranking for one query). Thresholds live in project settings `opportunities` with
documented defaults. The unique `(article, kind, periodEnd)` key makes a re-sync
update a row rather than duplicate it; a dismissed row stays dismissed for that
period.

**Refresh** (`content_refresh`). A refresh is always a proposal first: the review
model returns strict JSON naming outline section keys, and the pure splicer
(`app/domain/content_refresh.py`) replaces only those blocks. Guards reject a
proposal that moves the word count more than ±15% or adds external links; a
proposed title that drops the topic keyword is discarded (the existing title is
kept), and the slug/URL is never changed. A checkpoint
revision is saved before the local write. `contentRefresh.autoApply` defaults to
**off**: an operator reviews the diff and approves. On apply, the article's
`finalHtml`/title/meta update locally, `audit_article_links` is queued, and a
`publish_article` update carries `opportunityId`; after the push the live post is
read back and the opportunity becomes `done` only when the title, meta and changed
section text are actually present. A mismatch records the missing pieces and keeps
the opportunity open. The Opportunities tab shows the connection, property, sync
state, evidence table, diff and bulk actions.

## 6.10 Landing-page analysis (`analyze_landing_page`)

`app/services/landing_page.py` turns the brand's own page into product context:

1. read the project's `landingPageUrl`;
2. fetch it through the SSRF guard and extract visible text (20 000-char cap);
3. ask the configured LLM to extract a **factual** product profile (JSON only; the
   prompt forbids invented prices, metrics or claims);
4. normalize the profile and store it on `project_settings.productProfile`.

Every research, outline and section prompt can then read `{{ product_profile }}` /
`{{ product_context }}`, so the writer knows what the site sells. Run it from
**Website setup → Analyse page**; it is a durable job, so the page can be closed.

## 6.11 Search-engine notification (`notify_search_engines`)

`app/services/search_engines.py` + `app/providers/indexnow.py` tell the engines a
page is live. **Facts first:** Google is *not* a participant of IndexNow and has no
per-URL indexing API for ordinary content, so nothing pretends a Google push
happened — the UI offers Google's Search Console *URL Inspection* link instead.

- **Protocol.** One POST of up to 10 000 URLs to one participating endpoint
  (default `https://api.indexnow.org/indexnow`) is shared with Bing, Yandex, Naver,
  Seznam, Yep and the rest of the participant list. No per-engine keys, no
  accounts.
- **Ownership.** Every engine fetches `https://<host>/<key>.txt` and drops the
  *whole batch* when it cannot verify it — a `202 Accepted` is a receipt, not a
  success. The page therefore ships a **Verify key file** button that checks
  *both* the domain root and the configured location and reports what each one
  returned, and the connection's health turns `unhealthy` when a submission is
  rejected.
- **Checked before every send.** A submission first proves the key file where an
  engine looks: the domain root wins (and then no `keyLocation` is sent, the
  format every engine supports); otherwise the configured location is used and
  the job logs a note. If neither serves the key the job fails with both URLs and
  their HTTP status — the alternative is the engine's opaque "one or more URLs are
  not related to your site verified", which is that same missing/unreachable file.
- **Key.** Generated by the app (32 hex chars) and stored in the integration's
  `configuration` **on purpose**: the key is served publicly on the site, so it is
  not a secret.
- **Install.** EzDistro never writes to the site. The owner places `<key>.txt`
  (the page offers the exact file to download and the exact URL it must open
  at: `https://<host>/<key>.txt`); if the domain root belongs to something else
  — a WordPress in `/blog`, for instance — the file can live anywhere on the
  same host and the page's **Key file URL** field names that location, which is
  sent as IndexNow's `keyLocation`. The **Verify key file** button then fetches
  the root and the configured URL and reports exactly what an engine would get
  (HTTP status, a redirect, or wrong content).
- **Storage.** One `integrations` row with `category = "indexing"`,
  `provider = "indexnow"`, `configuration = {host, key, endpoint, key_location,
  auto_publish, auto_update, gsc_property}`. It is managed by the **Index Now**
  project tab, not the generic Connections editor.
- **Google.** The Google buttons open Search Console's URL Inspection on the page
  (Request indexing is manual, per URL, rate-limited). `resource_id` must be a
  property Google recognises — `sc-domain:example.com` by default, or a
  URL-prefix property `https://example.com/` from the **Search Console property**
  field. A bare host is rejected by Google with a 400, so it is never sent.
- **Triggers.** After a live publish (`publish`) and after a content refresh
  (`update`) a job is queued, deduped per article+source+hour. The tab is the
  manual path: arbitrary URLs, one article, or **Submit all N** for every live
  article at once (chunked to the 10 000-URL protocol limit, foreign hosts
  skipped). Manual submissions always run.
- **Isolation.** The push is its own job and the publish hook is wrapped: a slow or
  failing search engine never delays or fails a publish. Every attempt is visible
  in **Activity** with the endpoint receipt or the rejection reason.
- **History.** The job records *are* the history — no extra collection.

## 6.12 Parasite (scope-first off-site promotion)

Parasite promotes what the project already has, without requiring a blog post:
pick a scope (whole website / product / service / section), connect publishing
accounts once, then the worker decides pages, platforms, formats, links and
cadence.

- **Observed inventory.** `parasite_pages` is built from the sitemap, the home
  page's real links, WordPress URLs and published articles. Page kind, weight and
  suitability are inferred from URL/title, never from word count; a planned
  article URL stays visible but is not a valid link destination yet.
- **Planning.** `parasite_plan` ranks uncovered pages (commercial/evaluation
  pages first), assigns a connected account where one exists, and produces one
  piece per page with a primary + supporting link plan. A page covered by an
  existing piece moves behind uncovered ones. Batches are throughput, not caps.
- **Writing.** `parasite_generate_draft` writes one platform-complete piece from
  the stored page material and inserts `[[LINK]]` / `[[LINK:n]]` tokens. At
  publish time unresolved links are dropped from the body; an unresolved
  *primary* link blocks publication and becomes a dependency.
- **Connections.** Publishing accounts are `integrations` rows with category
  `parasite`, provider = platform key, encrypted `secretsEnc`. The piece stores
  the chosen account id; publishing never falls back to "the first enabled one".
  LinkedIn uses OAuth (personal author, optional company URN); DEV.to, Hashnode,
  X and Reddit use API keys / tokens. Formats without a documented API stay
  manual, labelled as such.
- **Publishing.** Adapters are table-driven (`app/providers/parasite.py`).
  A 401/403 marks the connection unhealthy and the piece `needs_account`; a
  timeout after the request may have been accepted raises
  `AmbiguousPublishError`, which sets `publishState="uncertain"` and is never
  retried automatically. `parasite_tick` (called from the schedule poll) does
  the autonomous plan/write/publish cycle with idempotency keys, and only an
  automatic campaign plans on its own; a manually scheduled piece still publishes
  because scheduling is an explicit approval. Published ids/URLs are recorded;
  they are not evidence of indexing, ranking or conversions.
- **Capability metadata and preflight.** Every `Platform` carries `api_version`
  and `api_sunset` (logged when within 90 days), `verified_at`, the preflight
  adapter key, per-post cost with/without a link, canonical support, verification
  mode, rate limit and a policy note. `parasite_preflight` runs daily (queued by
  the schedule poll) and on connect: one cheap authenticated call per connected
  platform; failure marks the integration unhealthy and disables it, so a dead
  API is never retried silently. X link posts and Reddit automatic posting need
  an explicit per-account opt-in.
- **Cost.** A measured `costUsd` is stored on the piece before anything is
  claimed. With `distribution.dailyCostCapUsd` set, the job refuses *before*
  sending when today's recorded cost plus this post exceeds the cap.
- **UTM and verification.** Every included link gets `utm_source=<platform>`,
  `utm_medium=parasite` and `utm_campaign=<campaign id>` so referral traffic is
  measurable. After publish, the live page is fetched (SSRF-guarded) and parsed
  with `html.parser`: the anchor's presence and `rel` are recorded, plus
  `<link rel="canonical">`, into `verificationStatus` / `observedRel` /
  `canonicalUrl` / `verifiedAt`. A 403, missing page or platform without a
  public check is `unverifiable` — honest, not a failure. No API read-back is
  used where the public page is the observable.

## 6.13 Multilingual publishing (Polylang, maximum 10 locales)

**One project per locale.** Research, prompts, publishing, internal links and
Search Console ingestion are already project-scoped; a separate project reuses
all of it instead of adding a locale dimension to every table and query. The
project settings `multilingual` value holds `stack` (`none` / `polylang`),
`defaultLang` and at most 10 `{locale, lang}` pairs (`locale` is BCP-47, `lang`
is Polylang's code — they differ, e.g. `pt_BR`).

Article fields: `translationKey` (shared identity across variants),
`translationOf` (the source article), `wpLang` (Polylang code) and
`hreflangStatus` (`unknown` / `verified` / `missing` / `unverifiable`).

- **Create.** When the stack is Polylang and the article has `wpLang`, the
  WordPress publisher appends `?lang=<code>` to `POST /wp-json/wp/v2/posts`.
- **Translation linking.** Free Polylang's REST API cannot create the
  translation group, so `deploy/ezdistro-translations.php` adds
  `POST /wp-json/ezdistro/v1/translations` (`post_id`, `lang`,
  `translation_of`) and calls `pll_save_post_translations()`. It authenticates
  with the same application password and checks `edit_post` on both posts.
  Install it as `wp-content/mu-plugins/ezdistro-translations.php`. A missing
  endpoint or failed call records `hreflangStatus="unverifiable"` and warns; it
  never fails the publish.
- **Read-back.** After a successful push the public page is fetched (SSRF-
  guarded) and scanned for `<link rel="alternate" hreflang>`: alternates →
  `verified`, none → `missing` with a warning, blocked/unreachable →
  `unverifiable`. A post is never claimed multilingual without this check.

Content strategy and measurement are in [MULTILINGUAL.md](MULTILINGUAL.md).

## 7. Retrieval subsystem

Used by the writer and exposed as a diagnostics tab in the project UI:

1. **Query** = topic title + keyword.
2. **RetrievalService**: embed query (`embed_queries`) → Qdrant nearest-neighbour
   search with a **mandatory `project_id` payload filter**, candidate pool =
   `retrievalTopK` (default 20), optional similarity threshold → optional rerank
   (top_n default 8). Reranking is optional; a missing reranker falls back to vector
   order.
3. **InternalLinkingService**: drops results missing title/url, excludes the current
   article (URL or exact-title match), deduplicates URLs (normalized, keeps highest
   score), ranks by score, caps at `contextMaxLinks` (default 5).
4. **ContextBuilder**: budgeted passages (`contextMaxPassages` default 5,
   `contextMaxChars` default 4000, per-passage cap ≈ chars/passages, min 120) —
   the LLM receives a compact context block and structured link candidates, never a
   document dump. Retrieval failures degrade gracefully to "no context" (warning
   event), they never abort the article.

## 8. Provider layer

All external access goes through protocols in `app/providers/base.py` —
`LLMProvider`, `EmbeddingProvider`, `RerankerProvider`, `VectorStoreProvider`,
`ImageGenerationProvider`, `PublisherProvider`, `KeywordResearchProvider`,
`SERPProvider`, `PaymentProvider` — resolved by a **table-driven registry** (`app/providers/registry.py`).
The Google Ads OAuth client is a separate adapter (`GoogleAdsOAuthProvider`, category
`google_ads`) used by the research engine; the autocomplete harvester lives in
`app/providers/keyword_harvest.py` (category `keyword_source`, needs no credentials).
There are no provider-specific branches in
application code; adding a provider = subclass a protocol and register the class in
`registry._load_adapters()`.

| Category | Provider name | Adapter | Notes |
|---|---|---|---|
| llm | `openai_compat` | OpenAI-compatible chat completions | generate / JSON / stream; works with any compatible endpoint |
| llm | `gemini` | native Gemini REST | `generateContent` / streaming |
| llm | `ollama` *(alias)* | same OpenAI-compat adapter | selectable only when `OLLAMA_ENABLED=1` |
| llm | `custom` *(alias)* | same OpenAI-compat adapter | user-supplied base URL + model id |
| embedding | `openai_compat` | OpenAI-compatible `/embeddings` | the only embedding adapter; `search_document` vs `search_query` is done via the API shape, not a separate adapter. A legacy stored `cohere` value is normalised to this adapter rather than failing resolution |
| reranker | `cohere_compat` | Cohere-compatible rerank | scores + metadata preserved |
| vector_store | `qdrant` | Qdrant HTTP (async client) | namespaced per project+model |
| image | `gemini` | Gemini native image generation | default for cover (`gemini-3-pro-image`) |
| image | `bfl` | Black Forest Labs FLUX | default for interiors (`flux-2-klein-9b`, megapixel pricing) |
| image | `openai_compat` | OpenAI-compatible image endpoint | fallback / custom endpoints |
| publisher | `wordpress` | WordPress REST | application-password auth; list/get/create/update/unpublish, taxonomy fetch, find-by-slug, media upload + featured-media attach |
| serp | `serper` | serper.dev Google SERP API | optional; organic results, PAA, related searches |
| serp | `none` | no-op provider | first-class state: SERP data simply unavailable, never estimated |
| google_ads | `google_ads` | Google Ads OAuth + Keyword Planning REST | per-project connection; refresh token encrypted; research only |
| keyword_source | `autocomplete` | search-suggest harvesting | free, no credentials; used by the harvest run |

Resolution rules:

- **LLM roles** (`outline`, `section`, optional `meta`, `review`): provider =
  role override → global default → project `defaultLlmProvider` → `openai_compat`;
  model = role override → global default → legacy `defaultLlmModel` → **the
  connection's own model**. There is no hardcoded model: if all of those are empty
  the provider raises a permanent error. Temperature 0.7, max tokens 4096, timeout
  120 s are the parameter defaults.
- Other categories resolve through the project's **active integration** of that
  category (enabled flag); a missing reranker integration simply disables reranking.
- Model discovery (`list_models`) caches per integration for 10 minutes; manual model
  ids always allowed.
- "Test" pings the provider (and lists models for LLMs), recording
  latency + health status (`healthy` / `unhealthy` / `degraded`) on the integration.

Failure taxonomy: `TransientError` (network, timeout, 429, 5xx) vs `PermanentError`
(auth, 4xx, schema) drives the retry engine. Observability: every provider call flows
through a metrics observer chain — structured debug logs, the in-memory metrics
accumulator (flushed to `provider_metrics` every 30 s), and opt-in `provider_call`
events. Records contain provider/model/operation/latency/request **size**/tokens/
error category — never prompt content.

## 9. Domain layer highlights (pure functions, no I/O)

- **Chunker**: strips HTML (ZWNJ normalized to space for correct Persian word
  splitting), packs semantic units into word-budgeted chunks. Strategies
  `auto | paragraph | sentence | word`; oversized units fall back sentence-aware
  (auto) then hard word-split. Size default 500 words (floor 50), overlap default 100
  (clamped below size), `maxChunkCount` caps output.
- **Prompt rendering**: prompts are data. `{{ variable }}` substitution is pure regex
  against a fixed variable registry (71 variables, with descriptions in the UI);
  unknown variables fail **before** anything reaches the LLM; unclosed `{{` is an
  error. No template engine, no code execution.
- **Sanitization**: bleach allowlist — headings h1–h5, paragraphs, lists, emphasis,
  links (`href/title/rel/target`), blockquote/code/pre, tables (with `colspan`/
  `rowspan`), `img`/`figure`/`figcaption`, `br`/`hr`; protocols
  http/https/mailto; everything else stripped.
- **SEO score** (deterministic, 0–100): keyword in title (25) / first paragraph (15)
  / headings (20) / sane density 0.5–3 % (10); structure points for title, meta
  description, 2–10 H2s, ≥500 words, lists, outbound links.
- **Validation**: `SectionValidator` + `ArticleValidator` produce structured reports
  (tag balance, forbidden patterns, duplicate H2s, broken link formats, length,
  keyword requirements) stored on the article and rendered in the UI.

## 10. Security model

Concrete mechanisms (verified in code):

- **Authentication**: PocketBase users + `pb_auth` HttpOnly cookie (SameSite=Lax,
  Secure in production/TLS, 30-day expiry); middleware gate on every route. Session
  validation is cached for 30 s for rendering, but a disabled account is evicted
  immediately (`?error=disabled`), so revocation is not delayed by the cache.
- **Authorization**: platform `admin`/`member` roles; per-project membership roles
  `owner > admin > editor > viewer` enforced per route; cross-project id substitution
  blocked by `ensure_record_in_project`; empty membership = no access.
- **Mutation hardening**: `require_hx` rejects non-HTMX mutations (CSRF-lite); the
  exceptions are `/logout` and the Gumroad webhook (constant-time URL secret or an
  `X-Gumroad-Signature` HMAC).
- **Secrets at rest**: integration API keys/passwords Fernet-encrypted into
  `integrations.secretsEnc` under `SECRETS_KEY`. Production raises when a secret is
  first used if `SECRETS_KEY` is unset (there is no boot probe); dev derives a
  deterministic key from `pb_url`+env. Only masked
  previews (first 4 … last 4 chars) reach the UI; plaintext is decrypted server-side
  only for provider calls and never logged. Rotating `SECRETS_KEY` makes previously
  stored credentials undecryptable (they must be re-entered).
- **SSRF guard**: provider URLs validated for scheme (http/https) and private/
  loopback/link-local targets; override only via `ALLOW_PRIVATE_NETWORKS=1` (intended
  for local development against localhost services; nothing enforces that in prod).
- **Content safety**: LLM HTML sanitized with bleach allowlists before storage/display;
  forbidden-pattern validators reject scripts/iframes/event-handlers before acceptance.
- **PocketBase rules**: every app collection is `null` (locked = superuser-only),
  except `users.createRule = '@request.context = "oauth2"'`, which PocketBase
  requires to create the account on a first OAuth sign-in. Direct REST creates on
  the users collection still fail the rule; finer-grained access is enforced in
  the app layer.

Not claimed: penetration-tested security, rate limiting on login, or audit-grade
tamper evidence. `job_events` is append-only by convention of the application code,
not enforced by PB rules; `publishing_runs` keeps one row per publish attempt and is
updated in place with the outcome.

## 11. Known issues found during this documentation audit

These were discovered while verifying the docs against the code. They are recorded
here honestly rather than papered over:

1. **Unpublish path conflicts with the schema enums.** `publishing_service._unpublish`
   writes a `publishing_runs` row with `mode="unpublish"` and later
   `status="unpublished"`, but the collection's selects only allow
   `mode ∈ {draft, publish}` and `status ∈ {pending, published, failed,
   skipped_duplicate}` (both in `bootstrap_pb.py` and `pb_collections_import.json`).
   Against a bootstrapped schema the unpublish flow should be expected to fail
   validation. Needs either a schema migration or a code fix.
2. **`requestId` column does not exist.** `PublishingRunRepo.start` writes a
   `requestId` field, but no such field is defined on `publishing_runs`; PocketBase
   drops it at rest. The request id survives only inside `responseMetadata.requestId`
   (which *is* written on completion). The older SCHEMA.md documented
   `request_id`/`response_status` columns that do not exist.
3. **Collection count.** The bootstrap defines **39** base collections: the core 20
   (`article_images` in v1.3.0, `worker_heartbeats` in v1.1.0), the 13 research
   collections added in 2026-10, and the 6 billing collections added in v1.19.0 —
   plus the extended `users` collection. Older
   revisions said "17"/"18"/"20"/"33"/"38".
4. **Embedding defaults differ by path.** `ProjectConfig.embedding` fixes the provider
   to `openai_compat`, takes the model from project settings (falling back to
   `text-embedding-3-small` at the provider) and dimensions 1536. Unlike LLM roles,
   embedding settings do **not** consult global defaults — a project without explicit
   embedding settings gets those fallbacks. Configure embeddings explicitly per
   project.
5. **Unused/dead settings.** `schedule_window_minutes` is defined in config but not
   referenced anywhere; `generationConcurrency` is read into `ProjectConfig.generation`
   but section generation is still bounded by the job/LLM semaphores, so it does not
   add parallelism.
6. **Managed-AI execution is not wired.** The billing service meters projects without
   an enabled `llm` integration, but the provider registry can only build an LLM from
   a project integration — there is no platform-level LLM key. A project without an
   LLM connection therefore cannot generate, whatever its credit balance. Treat
   managed-AI credits as recorded entitlements until a platform key is added.
7. **Docs lag.** The previous ARCHITECTURE/SCHEMA documents described a `claimed` job
   status and other superseded details; this rewrite supersedes them.

## 12. Performance engineering notes

Measured-first tooling: `app/scripts/benchmark.py` runs the real engine and handlers
against instrumented fakes (defaults: 10 concurrent jobs, 100 topics). It is a load
test, not a fixture. Optimizations present in code: batched prompt resolution (~7
queries per job config, cached 60 s per project), pooled keep-alive HTTP clients, batch
embeddings, bounded concurrency at job and provider level, pagination everywhere,
`fanout()` (`app/utils.py`) to overlap independent PocketBase round trips (dashboard
aggregates, N+1 indexing/provider-health scans) into one wave, a process-wide warm
PocketBase connection pool with batched `/api/batch` bulk writes (50 per request),
HTMX partial updates with modest polling intervals (dashboard stats 8 s, jobs table
5 s, workspace sections 4 s, indexing 10 s), and a 15-second TTL cache for derived
dashboard and queue-depth aggregates (mutable entity state is never cached).
Historical throughput
numbers from earlier revisions are intentionally not reproduced here; re-run the
benchmark to measure current behavior.

## 13. Deliberate non-goals (current state)

- Member-management UI (roles exist in data; no admin screen yet)
- Cron-expression scheduling (interval-based only)
- Server-sent events / log streaming (HTMX polling instead)
- Multi-region/sharded workers, Kubernetes autoscaling manifests
- Team invitations, user-facing outbound webhooks
- Managed-AI execution (billing meters it; no platform LLM key exists yet — §11.6)
- Automatic embedding-drift detection (manual re-index instead)
- Article diff preview against live WordPress content
