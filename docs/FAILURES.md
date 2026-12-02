# FAILURES.md — Failure Engineering Matrix

Every external dependency can fail. This document defines, for each failure mode,
the exact behavior: **retry? how many? backoff? user-visible message? permanent?
manual recovery?**

Two retry layers exist:

1. **Adapter layer** (`with_retry` in `app/providers/http.py`) — retries
   network-level errors *inside a single call* (timeouts, connect errors, transient
   HTTP statuses). Default `attempts=3`, exponential backoff from a 2 s base delay;
   the provider's `Retry-After` header is captured into error details so the job
   layer can honor it.
2. **Job layer** (engine `_finalize_failure`) — a transient failure marks the job
   `retrying` with exponential backoff + jitter (±50 %), honoring the provider's
   `Retry-After` when present (`delay = max(delay, retry_after_seconds)`).
   `max_attempts` comes from the job row (the writer copies it from the project
   `retryPolicy`, default 3; most other enqueue sites use 3); backoff base
   30 s, cap 3600 s. After the last attempt → `failed` (permanent).

Transient ⇒ retryable. Permanent ⇒ job fails; the UI shows the error and the job can
be re-dispatched manually (**Retry**).

```text
Documentation status:  Refreshed & verified against current code (v1.27.3)
Last verified:         2026-10-25
```

## Embeddings (OpenAI-compatible) & reranker

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| timeout (read/connect) | adapter + job | 3 + 3 | exp 2 s; jittered job backoff | "Provider timeout" on job failure | no | re-dispatch the job |
| 429 rate limit | adapter + job | 3 + 3 | honors `Retry-After` | "Provider rate limit" | no | none (auto) |
| 500 / 5xx | adapter + job | 3 + 3 | exp | "Temporary provider error" | no | none (auto) |
| malformed response (wrong shape / fewer embeddings than requested) | **no** | — | — | "Invalid provider response" | **yes** | check provider/model config; re-dispatch |

The reranker is optional: a **missing** reranker integration falls back to vector
order. A configured reranker that **fails** propagates the provider error out of
retrieval; the writer catches it and continues with no retrieved context (warning
event), so the article is written without knowledge-base context rather than failing.
For indexing, embedding failures follow the rows above.

## LLM (OpenAI-compatible / Gemini)

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| timeout | adapter + job | 3 + 3 | exp 2 s; jittered | "Language model timeout" | no | none (auto) |
| 429 | adapter + job | 3 + 3 | honors `Retry-After` | "Language model rate limit" | no | none (auto) |
| invalid JSON output | **job only** (ValueError ⇒ transient) | 3 | jittered | "Model output could not be parsed" | no | none (auto) |
| truncated response (missing content) | **no** | — | — | "Incomplete model response" | **yes** | re-dispatch |
| empty response (200, no content, `finish_reason=stop`) | adapter + job | 3 + job budget | exp; jittered | "empty completion content" | no | none (auto) — a gateway that returns no text on a long generation is retried, not treated as a dead article |

Note: outline JSON additionally gets **one deterministic repair pass** through the
`validation` prompt before the error is raised.

## Qdrant (vector store)

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| timeout | job layer (raw `TimeoutError` ⇒ transient) | 3 | jittered | "Qdrant timeout" | no | none (auto) |
| connection failure | job layer (raw `ConnectionError` ⇒ transient) | 3 | jittered | "Could not connect to Qdrant" | no | check Qdrant is up; auto |
| dimension mismatch (`ensure_collection` ValueError) | **no** — classified `PermanentError` by the indexing handlers | — | — | "Vector dimensions are incompatible with the embedding model" | **yes** | fix embedding model/dimensions; full reindex into the new namespace |

Per-post indexing failures never abort the run: they increment `failedDocuments`,
mark that document `failed`, and the run continues.

## WordPress

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| timeout | adapter + job | 3 + 3 | exp 2 s; jittered | "WordPress timeout" | no | none (auto) |
| 401 auth error | **no** | — | — | "WordPress authentication failed" | **yes** | fix application password in Integrations; re-dispatch |
| invalid content (400) | **no** | — | — | "Content rejected by WordPress" | **yes** | fix content/template; re-dispatch |
| duplicate post (crash between `create_post` and storing the id) | job (safe retry) | up to max_attempts | jittered | recovery is silent — "Article published" | no | none — the retry looks up the orphaned post **by slug** (`find_post_by_slug`, WP REST slug filter) and UPDATEs it; created posts also carry `ezdistro_article_id` meta |

Workflow-gate refusals ("article is not approved for publishing…") are permanent,
non-retried errors — approval state is enforced in the handler, not just the UI.

> ⚠️ **Unpublish caveat:** `_unpublish` writes `mode="unpublish"` /
> `status="unpublished"` values that the bootstrapped `publishing_runs` select enums
> do not include (`mode`: draft\|publish; `status`: pending\|published\|failed\|
> skipped_duplicate). Expect schema-validation failure until either the schema or the
> code is fixed. See SCHEMA.md §3.15 and TROUBLESHOOTING.md §8.

## Image generation (gemini / bfl FLUX / openai_compat)

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| transient provider error (timeout, 429, 5xx) | job layer | `max(48, imageMaxRetries)` (~2 days of backoff) | jittered (+ Retry-After floor) | provider message (human-readable wrapper) | no | none (auto); fallback provider tried when configured |
| permanent provider error (auth, 4xx, bad request) | fallback only | — | — | provider message | **yes** (if fallback also fails) | fix key/model in Connections or **Article images**; re-dispatch |
| provider/integration mismatch (slot provider has no active integration) | **no** — fail fast | — | — | mismatch message | **yes** | fix the **Article images** mapping |
| quality-gate rejection (bad dimensions/format) | **no** (`PermanentError`) | — | — | validation message | **yes** | adjust prompt/size config; regenerate |
| oversized file (>8 MiB / size limit) | **no** (`PermanentError`) | — | — | size message | **yes** | regenerate at smaller dims |
| missing source file on re-optimize | **no** (`PermanentError`) | — | — | "Missing source file — regenerate" | **yes** | regenerate the image first |
| WordPress media upload failure | **no** (`PermanentError`) | — | — | "Image upload to WordPress failed" | **yes** | check WP connectivity/credentials; re-dispatch |
| no active image integration at plan time | chain skipped (warning event), plan still stored | — | — | warning in timeline | n/a | enable integration; re-plan or generate per slot |

Idempotency: `image:{role}:{sectionKey}:{articleId}:v{version}` keys +
`(article, role, sectionKey, version)` uniqueness make regeneration safe;
`ensure_wp_media` reuses stored `wordpressMediaId` so retries never duplicate
media. Missing cover blocks `publish_article` (permanent) unless
`publishWithoutCover=true`.

## Google Ads (research)

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| timeout / 5xx | adapter + job | 3 + 3 | exp 2 s; jittered | humanised on the run page | no | none (auto) |
| 429 rate limit | adapter + job | 3 + 3 | honors `Retry-After` | humanised | no | none (auto); Keyword Planning concurrency defaults to 2 |
| refresh token expired/revoked | **no** | — | — | "reconnect Google Ads" | **yes** | reconnect the account on **Find opportunities** |
| access/permission denied (cloud project not allowed for Keyword Planning) | **no** | — | — | actionable message | **yes** | enable Google Ads API on the Cloud project that owns the OAuth client |
| unresolvable language/country constant | **no** | — | — | "Google Ads does not recognise the language '…'" | **yes** | use an ISO code (e.g. `en`, `fa`, `es`) |

Research runs are stage-checkpointed: a restart skips stages whose summary exists.
A crash **inside** the keyword stage repeats that stage (stored rows are not
duplicated, but the Google Ads calls are paid again). The run-level fingerprint cache
prevents duplicate work for identical targeting+seeds on the Google Ads path; harvest
and import runs are not fingerprinted.

## SERP (research, optional)

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| timeout / 5xx | adapter + job | 3 + 3 | exp 2 s; jittered | run page | no | none (auto) |
| 429 | adapter + job | 3 + 3 | honors `Retry-After` | run page | no | none (auto) |
| 401 auth | **no** | — | — | "SERP provider rejected the key" | **yes** | fix the `serper` key in Connections; refresh the keyword |
| no `serp` integration | n/a | — | — | SERP fields shown *unavailable* | n/a | add a `serper` integration if SERP data is wanted |

The keyword drawer's on-demand SERP lookup currently passes empty provider/location
and never matches stored observations, so it reports *unavailable* even when a
provider is configured; the run's **SERP** tab shows what was actually observed.

## PocketBase

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| temporary unavailability during polling | worker loop catches; polls again next cycle | ∞ (until recovery) | poll interval | none | no | none (auto) |
| temporary unavailability **during config load** | **no** — the PocketBase SDK wraps transport errors in `ClientResponseError`, which the engine does not classify as transient | 1 | — | the job fails with the SDK error | **yes** | retry the job once PocketBase is reachable |
| temporary unavailability during other PB calls | job layer when the raw error is `ConnectionError`/`TimeoutError` | 3 | jittered | "Temporary database error" | no | none (auto) |
| stale job (worker died mid-flight; lease expired) | reclaimed by any worker once `leaseExpiresAt` passes | 1 (re-execution) | n/a | none | no | none (auto) |

The reaper (schedule loop, every ~60 s) also requeues or fails articles/topics that
are parked in `generating`/`publishing` with no live job after 15 minutes.

## Payments (Gumroad — optional, only when billing is enabled)

| Failure | Retry? | Attempts | Backoff | User-visible | Permanent? | Manual recovery |
|---|---|---|---|---|---|---|
| checkout URL build fails (no permalink / provider error) | **no** | 1 | — | toast + invoice `failed` with `error` | no | fix the product mapping, retry checkout |
| webhook secret mismatch / unset secret | **no** | — | — | `401` to Gumroad; event not stored | n/a | fix `GUMROAD_WEBHOOK_SECRET` (and the registered URL) |
| webhook for an unknown reference | n/a | — | — | stored `processed=true` with `error="unknown provider reference"`, returns 200 | n/a | inspect `billing_payment_events` |
| authoritative re-read fails (Gumroad unreachable) | Gumroad retries delivery | — | provider-side | `503`; invoice unchanged | no | **Check status** or reopen the return page |
| sale product/amount does not match the invoice | **no** | — | — | invoice `needs_review` + error | yes (needs a human) | refund in Gumroad, or correct the catalog/mapping |
| duplicate webhook | deduplicated by event key | — | — | 200 | n/a | none |
| partial refund | **no** | — | — | invoice `needs_review`, access kept | yes | decide manually in the admin |
| unknown provider status | n/a | — | — | invoice maps to `failed` | n/a | reconcile in the admin (`status=paid` + entitlement) |

Only a verified `paid` sale grants a plan/credits, exactly once. A webhook is never
trusted for the amount: the service re-reads the sale from Gumroad
(`GET /v2/sales/{id}`). See [BILLING.md](BILLING.md).

## Worker crash simulations (kill + restart)

Verified by tests in `tests/test_failure_engineering.py`:

| Crash point | Duplicated sections? | Duplicated WP posts? | Corrupt article state? | Recovery |
|---|---|---|---|---|
| during indexing | n/a | n/a | run record resumes from checkpoint; **no duplicate vector points** (deterministic point ids `{slug}:{wp_id}:{chunk}`) | restarted worker reclaims the stale run and finishes it |
| during section generation | **no** — `(article, position)` unique forces UPDATE of the same row | n/a | article stays `generating`; assemble keeps waiting (20 s retry-after) — if the section job is gone, assemble fails it deterministically and the reaper parks it | sections regenerate into the same rows; assemble completes → `review` |
| between WP `create_post` and storing the post id | n/a | **no** — retry finds the orphan via slug lookup and UPDATEs it (exactly one CREATE ever) | article stuck in `publishing`; the same job's retry is allowed (guard checks the job's own run record) | publish completes; article → `published` |
| during outline generation | n/a | n/a | topic stuck in `planning` | retried `write_article` detects the crash artifact, resets to `planned` and resumes; saved outline reused when present |
| full batch (write_article × 3) | **no** — exactly 9 sections, unique (article, position) | n/a | all articles end `review` with `finalHtml` | every job completes; exactly 3 assembles |

Guarantees:

- Job execution is **at-least-once**; side effects are made idempotent (deterministic
  ids, unique constraints, slug/meta lookups, update-instead-of-create).
- The only unavoidable duplicate window (WP `create_post` + immediate crash) is closed
  by the slug-based orphan recovery on retry.
- A job is never lost: `pending`/`retrying`/`running` states are all claimable
  (running only after lease expiry).

## Operational notes

- Retry policy is per-project (`retryPolicy`): `max_attempts` (3),
  `backoff_base` (30 s), `backoff_max` (3600 s). The writer copies `max_attempts`
  onto the jobs it enqueues; other job types use their own attempt budget. Formula:
  `delay = min(base × 2^(attempts−1), cap) × uniform(0.5–1.5)`.
- `Retry-After` from 429 responses is always honored as a delay floor.
- Permanent failures keep the full error (`errorCode`, `errorMessage`,
  `errorDetails`) — technical detail renders for admins only; manual retry creates a
  fresh attempt under the same idempotency key and resets the attempt budget.
- No retry storms: bounded concurrency (job / LLM / embedding / publish semaphores)
  plus adapter-level attempt caps keep cascading failures contained.

### Known gaps (documented, not yet fixed)

1. Unpublish flow vs `publishing_runs` enums — see the WordPress table above.
2. `PublishingRunRepo.start` writes a `requestId` field that is not part of the
   collection schema; PocketBase drops it at rest. Request ids remain available via
   `responseMetadata.requestId` written on completion/failure paths that set metadata.
