# EzDistro Platform — PocketBase Schema Reference

This is a **reference** of the live schema. The source of truth is code:
`app/scripts/bootstrap_pb.py` (idempotent bootstrap; `pb_collections_import.json` in
the repo root mirrors it for manual import). If this document and the code disagree,
the code wins — please fix the doc.

```text
Documentation status:  Verified against app/scripts/bootstrap_pb.py (v1.27.3)
Last verified:         2026-10-25
Requires:              PocketBase ≥ 0.23
```

## 1. Design principles

1. Domain-driven collections (topics, articles, publishing runs) — not workflow blobs.
2. Multi-project first: domain rows carry a `project` relation; access enforced at the
   app layer via `project_members`.
3. References, not copies: articles link topics; audit rows store small snapshots only.
4. No giant payloads: article HTML has explicit 100 000-char caps; vectors never enter
   PocketBase.
5. Secrets never unencrypted at rest: `integrations.secretsEnc` holds Fernet
   ciphertext.
6. Append-only audit: `job_events` and `article_revisions` are insert-only;
   `publishing_runs` keeps one row per attempt, updated in place with the outcome.
7. All collection API rules are superuser-only (`null` — PocketBase's "locked"
   state; `""` would mean **public**, guests included, not "locked"), with one
   exception: `users.createRule = '@request.context = "oauth2"'` so PocketBase
   can create an account on a first OAuth sign-in. Direct REST creates on the
   users collection still fail the rule. Project-level authorization lives in
   the app layer (`app/api/deps.py`) and all data access goes through the
   superuser client (`get_admin_pb()` / `get_data_pb()`). Never relax to
   `@request.auth.id != ''` — any
   authenticated user could then bypass tenant isolation via direct REST.

## 2. Collections overview

46 base collections (+ built-in `users`, extended with `role` / `displayName`).
The first 21 are the core platform, the next 13 are the SEO research engine
(§3.22–§3.34, [SEO_RESEARCH.md](SEO_RESEARCH.md)), then 3 Search Console
tables (§3.41–§3.43), 6 billing and payments (§3.35–§3.40,
[BILLING.md](BILLING.md)), plus 2 distribution collections
(`distribution_campaigns`, `distribution_opportunities`) and one Parasite page
inventory (`parasite_pages`).

> **Schema drift — always re-run `make bootstrap` after changing `COLLECTIONS`.**
> `import_collections` adds new *fields* to existing collections, but PocketBase
> does **not** replace an existing select field's `values` array through the
> import — so a newly added option (e.g. `google_ads`) silently misses a live DB
> and record creation then fails with `validation_invalid_value`. To cover this,
> `bootstrap_pb.main()` runs `ensure_select_values()` right after the import,
> which unions the code schema's select values into every live collection.
>
> `ensure_select_values()` writes through the **raw admin API** with camelCase
> field keys, never the Python SDK's `collections.update`: the SDK snake-cases
> field metadata on read, so round-tripping `fields` drops
> `autogeneratePattern` on the system `id` field, after which every create fails
> with `id: Cannot be blank`. `ensure_users_rules()` follows the same rule (it
> sends only rule keys, never `fields`).

| Collection | Purpose | Key uniqueness |
|---|---|---|
| `projects` | Workspace root | unique `slug` |
| `project_settings` | Flat per-project configuration (no JSON blobs for hot fields) | unique `project` (1:1) |
| `integrations` | Configurable provider credentials per category | unique `(project, category, provider, displayName)` |
| `prompts` | Versioned prompt library (project rows + global defaults) | unique `(project, type, name, version)` |
| `topics` | Editorial backlog feeding the writer | — |
| `articles` | Generated article aggregate | unique `topicId` (1:1 topic) |
| `article_sections` | Ordered section rows — the outline IS these rows | unique `(article, position)` |
| `article_revisions` | Append-only full snapshots | unique `(article, revision)` |
| `link_fixes` | One internal-link audit/repair attempt per article (plan, hashes, status `planned`→`applied`→`verified`/`unverified`, read-back gaps) | — |
| `article_images` | Versioned generated images + optimized files (v1.3.0) | unique `(article, role, sectionKey, version)` |
| `documents` | Indexed source documents (metadata) | unique `(project, sourceType, sourceId)` |
| `index_runs` | One row per indexing run | — |
| `jobs` | Persistent async jobs | unique `idempotencyKey` |
| `job_leases` | Atomic claim primitive | unique `job` (CAS) |
| `job_events` | Append-only job timeline | — |
| `publishing_runs` | Publish attempts (one row per attempt, outcome updated in place) | — |
| `provider_metrics` | Daily per-provider aggregates | unique `(project, provider, model, operation, day)` |
| `schedules` | Interval schedules (`index` \| `write` \| `publish` \| `search_console`) | — |
| `worker_heartbeats` | Worker liveness beacons (v1.1.0) | unique `workerId` |
| `app_settings` | Global defaults singleton | unique `key` (`default`) |
| `project_members` | Authorization | unique `(project, user)` |
| `google_ads_connections` | Google Ads OAuth refresh token per user (encrypted) | unique `user` |
| `google_ads_customers` | Selectable Google Ads customers per connection | unique `(connection, customerId)` |
| `search_performance` | Daily Search Console totals per page (clicks, impressions, CTR, position) | unique `(project, page, date)` |
| `search_queries` | Top Search Console queries per page for a 28-day window | unique `(project, page, query, windowStart, windowEnd)` |
| `refresh_opportunities` | Evidence-backed refresh candidate per article/kind/period, with the stored proposal and verification | unique `(article, kind, periodEnd)` |
| `research_runs` | One row per research run (stage state, targeting, counts) | — |
| `research_seeds` | Keyword/url/site/competitor seeds for a run | — |
| `keywords` | Normalised keyword catalogue per project | unique `(project, normalizedKeyword, language, locationId)` |
| `keyword_metrics` | Per-run Google Ads metrics for one keyword | unique `(run, keyword)` |
| `keyword_volumes` | Per-run monthly search-volume history | unique `(run, keyword, year, month)` |
| `clusters` | Keyword clusters (deterministic / embedding / llm) | — |
| `competitor_pages` | Crawled competitor pages (cached) | — |
| `content_gaps` | Cluster/keyword coverage gaps vs competitors | — |
| `article_ideas` | Scored opportunities (`generate`/`update`/`expand`/`support`/`reject`) | — |
| `serp_queries` | Cached SERP observations (optional provider) | unique `(project, keyword, provider, locale, location)` |
| `serp_results` | Individual organic results for a SERP query | — |
| `billing_products` | Plans / managed-AI top-ups / one-time services (trusted prices) | unique `code` |
| `billing_entitlements` | Prepaid plan periods per user (renewal extends expiry) | unique `invoice` |
| `billing_invoices` | One per checkout; snapshots the purchased terms | unique `invoiceNumber` |
| `billing_payment_events` | Verified provider webhook notifications | unique `eventKey` |
| `billing_usage` | One row per metered managed-AI generation | unique `operationKey` |
| `credit_transactions` | **Append-only** managed-AI credit ledger | unique `idempotencyKey` |
| `distribution_campaigns` | One promotion scope (website / product / service / section) or legacy source piece, with mode and cadence | — |
| `distribution_opportunities` | One planned/published piece per destination: target page, links, account, schedule, publication id/URL | unique `(project, fingerprint)` |
| `parasite_pages` | Observed website pages (sitemap / internal links / WordPress / articles) with kind, weight and suitability | unique `(project, fingerprint)` |

### Entity relationships

```
users ──< project_members >── projects
                                │ 1:1  project_settings
                                │ 1:N  integrations · prompts (nullable=global) · topics
                                │      documents · index_runs · jobs · job_events
                                │      publishing_runs · provider_metrics · schedules
topics ──1:1── articles ──1:N── article_sections
                    │─────── 1:N article_revisions · publishing_runs · article_images
jobs ──1:1(unique)── job_leases        jobs ──1:N── job_events
jobs.parent ──▶ jobs (chained jobs, e.g. publish chained from write)

users ──1:1(unique)── google_ads_connections ──1:N── google_ads_customers
projects ──1:N── research_runs ──1:N── research_seeds · keyword_metrics · keyword_volumes
                              └──1:N── content_gaps · article_ideas · serp_queries · clusters
projects ──1:N── keywords        keyword_metrics ──N:1── keywords
clusters.parentCluster ──▶ clusters        article_ideas.existingArticle ──▶ articles
serp_queries ──1:N── serp_results        research_runs.job ──▶ jobs (no cascade)

users ──1:N── billing_invoices ──1:N── billing_payment_events
users ──1:N── billing_usage ──1:1── credit_transactions
billing_products ──▶ billing_invoices      billing_invoices ──▶ credit_transactions
```

Cascade deletes (relation `cascadeDelete=true`): deleting a project removes its
settings, integrations, project prompts, topics → articles → sections/revisions/
publishing runs, documents, index runs, jobs → leases/events, metrics, schedules,
memberships, and the research rows (`research_runs`, `research_seeds`, `keywords`,
`clusters`, `competitor_pages`, `content_gaps`, `article_ideas`, `serp_queries`).
`google_ads_customers` links to a project **without** cascade; its
`google_ads_connections` parent owns the credentials. **Global prompts (empty
`project`) survive.** Deleting a user cascades their memberships. Billing records
never cascade: a user's invoices, usage rows and credit ledger survive deletion
(the ledger is append-only). Audit pointers that intentionally do NOT cascade:
`documents.lastRun`, `index_runs.job`, `publishing_runs.job`, `articles.lastJob`,
`jobs.parent`, `topics.articleId` (cleared in app code).

Field naming: all names are camelCase because PB clients run with
`auto_snake_case=False`; do not "fix" them to snake_case.

---

## 3. Field reference

Legend: `*` required · `U` unique index · `R` relation · `sel` select values listed.

### 3.1 projects

| field | type | notes |
|---|---|---|
| name* | text | |
| slug* | text | U; used in Qdrant namespace keys |
| status | sel | `active` \| `archived` |
| createdBy | text | audit |

Indexes: UNIQUE slug; status.

`description`, `language` and `timezone` were **removed** from this collection:
the market and locale live in `project_settings` (`targetLocale` /
`targetCountry`), and the writing language is derived from the locale. An
existing database keeps the orphan columns until they are dropped explicitly —
run `python -m app.scripts.drop_legacy_project_fields` (idempotent).

### 3.2 project_settings (1:1 flat)

| field | type | group |
|---|---|---|
| project* R | projects (cascade) | U unique |
| defaultLlmProvider / defaultLlmModel | text | legacy single-LLM fallback |
| outlineProvider/Model, outlineTemperature, outlineMaxTokens, outlineTimeout, outlineRetry(json) | text/num/json | OUTLINE role overrides |
| sectionProvider/Model, sectionTemperature, sectionMaxTokens, sectionTimeout, sectionRetry(json) | text/num/json | SECTION role overrides |
| metaProvider/Model, metaTemperature, metaMaxTokens, metaTimeout, metaRetry(json) | text/num/json | optional META role overrides |
| reviewProvider/Model, reviewTemperature, reviewMaxTokens, reviewTimeout, reviewRetry(json) | text/num/json | optional REVIEW role overrides |
| embeddingProvider / embeddingModel / embeddingDimensions | text/text/num | vector index identity |
| chunkSize / chunkOverlap | num | word-budget chunking (defaults applied at runtime: 500/100) |
| separatorStrategy | text | `auto` \| `paragraph` \| `sentence` \| `word` |
| maxChunkCount | num | 0 = unlimited |
| retrievalTopK / similarityThreshold | num | candidate pool / min similarity (defaults 20 / 0.35; `0` threshold = off) |
| rerankingEnabled | bool | |
| rerankerProvider / rerankerModel / rerankerTopN | text/text/num | runtime model fallback `rerank-v4.0`, top_n 8 |
| contextMaxLinks / contextMaxPassages / contextMaxChars | num | prompt-context budget (runtime fallbacks 5 / 5 / 4000) |
| generationConcurrency | num | stored & editable in UI; ⚠ not read by current engine code (see ARCHITECTURE §11) |
| minArticleWords | num | assembly validation gate (runtime default 300) |
| retryPolicy | json | `{max_attempts, backoff_base, backoff_max}` (defaults 3 / 30 s / 3600 s) |
| publishingMode | sel | `draft` \| `publish` |
| defaultCategory | text | pinned WordPress category id; blank = choose from the site's live taxonomy |
| targetLocale / targetCountry / targetAudience | text | market + locale + reader for every prompt; locale/market default to `en-US` / `US`, and a blank value falls back to that default (the writing language derives from `targetLocale`) |
| brandName | text | empty = project name |
| preferredTerminology / forbiddenTerminology | text | comma-separated wording rules |
| urlPolicy | text | slug convention for non-Latin scripts |
| productContext | text | brand offering in 1–2 sentences |
| landingPageUrl | text | page fetched by the **Analyse page** action |
| productProfile | json | structured profile from `analyze_landing_page`, injected into prompts |
| autosave | json | `{enabled, interval_minutes}` |
| autoPublish | json | auto-publish rule descriptor |
| linkRepair | json | `{autoApply, maxPerParagraph, maxPerArticle, minParagraphChars, pilotBatch}` |
| searchConsole | json | sync state `{property, lastSyncAt, lastError, rows}` |
| opportunities | json | deterministic thresholds (CTR gap, striking distance, mismatch, decay, cannibalisation) — internal heuristics |
| contentRefresh | json | `{autoApply}` (default false: proposals need approval) |
| distribution | json | `{autoRecommendOnPublish, dailyCostCapUsd}` |
| multilingual | json | `{stack: none\|polylang, defaultLang, languages: [{locale, lang}]}` — maximum 10 |
| indexing | json | `{schedule_enabled, schedule_interval_minutes, wp_status}` |
| imageCoverProvider / imageCoverModel | text | defaults `gemini` / `gemini-3-pro-image` |
| imageInteriorProvider / imageInteriorModel | text | defaults `bfl` / `flux-2-klein-9b` |
| imageFallbackProvider / imageFallbackModel | text | empty = no fallback |
| imageCoverAspectRatio / imageInteriorAspectRatio | text | default `16:9` |
| imageCoverMinWidth | num | default 1200 (SEO/Discover floor) |
| imageMaxInteriorImages | num | default 4 (hard cap; density further limits) |
| imageMaxRetries | num | default 3 |
| imageOptimizationFormat | sel | `webp` \| `avif` \| `jpeg` (default `webp`) |
| imageAiQaEnabled | bool | optional vision QA (extra cost) |
| imagePromptLanguage | text | visual-prompt language, default `en` |
| imageStyle | json | style profile passed to the plan prompt |

Note: there is no seeding of default values for new settings rows; runtime fallbacks
live in `DEFAULT_SETTINGS` (`app/repositories/projects.py`), merged on every read by
`ProjectSettingsRepo.get_for_project`, plus the derived values in `ProjectConfig`
(`app/services/settings.py`). Embedding defaults therefore resolve to
`openai_compat` / *(connection or `text-embedding-3-small`)* / `1536` — see
ARCHITECTURE §11.4.

### 3.3 integrations

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| category* | sel | `llm` \| `embedding` \| `reranker` \| `vector_store` \| `publisher` \| `image` \| `serp` \| `google_ads` \| `indexing` |
| provider* | text | e.g. `openai_compat`, `gemini`, `cohere_compat`, `qdrant`, `wordpress`, `bfl`, `serper`, `google_ads` |
| displayName* | text | part of uniqueness |
| model | text | provider/model hint for discovery-backed connections |
| configuration | json | non-secret config only (base_url, username, model, client_id, redirect_uri, api_version, login_customer_id, …) |
| secretsEnc | text | Fernet ciphertext of the secret JSON — never rendered or logged |
| enabled | bool | the active integration per category feeds the registry |
| healthStatus | sel | `unknown` \| `healthy` \| `degraded` \| `unhealthy` |
| lastTestedAt | date | set by "test connection" |
| createdBy | text | audit |

Indexes: (project, category); UNIQUE (project, category, provider, displayName).

### 3.4 prompts

| field | type | notes |
|---|---|---|
| project R | projects | empty ⇒ **global default**; project row wins resolution |
| type* | sel | `brand_voice` \| `seo_content_contract` \| `research_system` \| `research_user` \| `outline_system` \| `outline_user` \| `section_system` \| `section_user` \| `internal_linking` \| `metadata_system` \| `metadata_user` \| `article_qa_system` \| `article_qa_user` \| `article_repair_system` \| `article_repair_user` \| `image_plan_system` \| `image_plan_user` \| `output_validation` \| `content_refresh_system` \| `cluster_system` \| `cluster_user` \| `opportunity_system` \| `opportunity_user` \| `category_system` \| `category_user` \| legacy `seo_rules` \| `validation` (27 total) |
| name* | text | typically `default` |
| content* | text (≤20000) | may contain `{{ variable }}` tokens (validated registry) |
| version* | num | 1-based; each save inserts a NEW row |
| active | bool | one active per (project, type, name) |
| variables | json | `{used: [...], duplicatedFrom}` |
| updatedBy | text | audit |

Indexes: (project, type, active); UNIQUE (project, type, name, version).

Bootstrap seeds all twenty-seven global prompts (`DEFAULT_PROMPTS` in
`bootstrap_pb.py`) — the multilingual SEO-engine set (research / outline /
section / metadata / QA / repair / image-plan / cluster / opportunity / category /
contract / brand voice) plus legacy `seo_rules` and `validation` aliases carrying the
new contract / repair text. The single source of the type list is `PROMPT_TYPES` in
`app/repositories/prompts.py` (27 values).

### 3.5 topics

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| title* | text | |
| keyword | text | SEO focus keyword |
| pillar / cluster | text | topical grouping labels |
| type | sel | `article` \| `pillar_page` \| `guide` \| `news` |
| status* | sel | `planned` \| `queued` \| `planning` \| `outline_ready` \| `writing` \| `review` \| `completed` \| `publishing` \| `published` \| `failed` \| `cancelled` |
| priority | num | higher first when picking topics/jobs |
| week | num | editorial-calendar week (bulk/CSV imports) |
| url | text | published URL (bulk/CSV imports) |
| articleId R | articles | no cascade; cleared by app code |

Indexes: (project, status, priority); (project, status); (project, week).

### 3.6 articles

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| topicId* R U | topics | cascade from topic; 1:1 |
| title* | text | |
| slug | text | |
| status* | sel | `draft` \| `outline_ready` \| `generating` \| `review` \| `ready_to_publish` \| `approved` \| `sent_back` \| `publishing` \| `published` \| `failed` |
| outlineVersion | num | bumped on every outline (re)build |
| outline | json | immutable validated snapshot `{title, slug, meta_description, search_intent, audience, sections[{heading, content_brief, internal_links[], key, purpose, reader_question, required_points[], entities[], evidence[]}], research{…}}` |
| validation | json | assembler's report `{ok, issues[], stats, qa{ran, ready, summary, issues[], strengths[], repaired}}` |
| finalHtml | text (≤100k) | current displayed/stored content |
| generatedContent | text (≤100k) | last pipeline output (distinct from manual edits) |
| lastGeneratedRevision | num | revision id of last generation |
| reviewNote | text | reviewer feedback on send-back |
| metaDescription | text | |
| seoScore | num | 0–100 deterministic heuristic |
| wordCount | num | |
| generatedAt / publishedAt | date | |
| wordpressPostId | num | set on first successful publish |
| wordpressUrl | text | |
| wordpressCategoryId / wordpressCategory | text | category chosen for/returned by WordPress |
| imagePlan | json | latest `ArticleImagePlan` snapshot (v1.3.0) |
| imagePlanVersion | num | |
| lastJob R | jobs | audit pointer, no cascade |
| source | sel | `generated` \| `wordpress` (WordPress mirror) |
| syncStatus | sel | `local` \| `remote_only` \| `synced` \| `update_available` \| `remote_deleted` \| `sync_error` |
| remoteStatus | text | remote WP status (`publish`/`draft`/…) |
| remoteModified | date | remote `modified` timestamp (change detection) |
| remoteContentHash | text | last-seen remote content hash |
| remoteSlug | text | remote slug |
| remoteExcerpt | text | remote excerpt |
| remoteMeta | json | remote metadata snapshot |
| contentHash | text | local content hash |
| translationKey | text | shared identity across locale variants |
| translationOf R | articles | source article this is a translation of |
| wpLang | text | Polylang code (`en`, `fa`, `pt_BR`), not the BCP-47 locale |
| hreflangStatus | sel | `unknown` \| `verified` \| `missing` \| `unverifiable` (read-back fact) |

Indexes: (project, status); (project, wordpressPostId); UNIQUE topicId.

### 3.7 article_sections

The outline IS the ordered section rows; there is no separate outline storage beyond
the immutable snapshot on `articles.outline`.

| field | type | notes |
|---|---|---|
| article* R | articles | cascade |
| position | num | NOT marked required: PocketBase treats `0` as blank and would reject the first section |
| heading* | text | rendered as H2 |
| contentBrief | text | what the LLM must cover |
| internalLinks | json | plan links for this section |
| content | text (≤100k) | generated/sanitized HTML |
| status* | sel | `pending` \| `generating` \| `done` \| `failed` |
| generationAttempts | num | |
| promptVersion | num | active section_user version used (0 = fallback) |
| generationStartedAt | date | drives workspace elapsed display |
| provider / model | text | provenance |
| tokenUsage | json | `{prompt_tokens, completion_tokens}` |
| generationLatency | num | ms |
| error | json | structured failure |

Index: UNIQUE (article, position).

### 3.8 article_revisions (append-only)

| field | type | notes |
|---|---|---|
| article* R | articles | cascade |
| revision* | num | 1-based per article |
| kind* | sel | `generated` \| `manual` \| `checkpoint` \| `rollback` |
| snapshot | json | full article+sections state |
| note / createdBy | text | audit |

Indexes: UNIQUE (article, revision); (article, created).

### 3.9 article_images (v1.3.0)

One row per generation; `active` marks the selected version. Successful rows are
never overwritten — regenerate creates version+1, rollback flips `active`.

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| article* R | articles | cascade |
| role* | sel | `cover` \| `interior` |
| sectionKey | text | `section-N` for interiors, empty for cover |
| version* | num | 1-based per (article, role, sectionKey) |
| active | bool | selected version |
| status* | sel | `planned` \| `generating` \| `optimizing` \| `ready` \| `failed` |
| provider / model | text | provenance |
| prompt | text (≤8000) | visual prompt |
| promptHash / styleHash / fingerprint | text | dedup / style identity |
| negativePrompt | text (≤5000) | |
| width / height | num | decoded actuals (quality gate fills them) |
| aspectRatio / format | text | e.g. `16:9`, `image/webp` |
| fileSize | num | optimized bytes |
| sourceFile | file | original generation (png/jpeg/webp, ≤10 MB) |
| optimizedFile | file | re-encoded target format |
| smallFile | file | `-640` small variant |
| wordpressMediaId | num | idempotent WP upload pointer (reuse forever) |
| wordpressUrl | text | |
| altText / caption | text (≤500) | article-language SEO text |
| filename | text | |
| generationLatency | num | ms |
| estimatedCost | num | |
| attempts / seed | num | |
| error | json | structured failure |
| createdBy | text | audit |

Indexes: UNIQUE (article, role, sectionKey, version); (article, active);
(fingerprint).

### 3.10 documents

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| sourceType* | sel | `wordpress` \| `url` \| `manual` |
| sourceId* | text | WP post id (as text) |
| sourceUrl / title | text | |
| contentHash | text | sha256 of stripped plain text — freshness basis |
| embeddingProvider / embeddingModel / embeddingDimensions | text/text/num | recorded per document |
| chunkCount | num | chunk-config guard |
| indexStatus* | sel | `pending` \| `indexed` \| `failed` \| `deleted` |
| indexedAt | date | |
| lastRun R | index_runs | no cascade; audit |

Indexes: UNIQUE (project, sourceType, sourceId); (project, indexStatus).

### 3.11 index_runs

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| job R | jobs | nullable, no cascade |
| trigger | sel | `manual` \| `schedule` |
| status* | sel | `running` \| `succeeded` \| `failed` \| `cancelled` |
| totalDocuments / processedDocuments | num | discovered / processed |
| unchangedDocuments / changedDocuments / indexedDocuments / skippedDocuments / failedDocuments | num | counters |
| elapsedSeconds | num | |
| lastSourceId | text | resume checkpoint (WP post id) |
| startedAt / finishedAt | date | |
| error | json | structured |

Index: (project, created).

### 3.12 jobs

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| type* | text | one of the 19 registered types (see ARCHITECTURE §5.8) |
| entityType / entityId | text | polymorphic ref: project \| topic \| article \| section \| document \| research_run \| job |
| status* | sel | `pending` \| `running` \| `completed` \| `failed` \| `cancelled` \| `retrying` — **there is no `claimed` value** |
| priority | num | poll order desc |
| payload | json | small descriptor only (topicId / sectionId / articleId / action / force / full / trigger …) |
| progress | num | 0–100 |
| stage / progressMessage | text | UI progress line |
| currentItem / totalItems | num | granular progress |
| attempts / maxAttempts | num | |
| availableAt | date | gate for pending/retrying claims (backoff, scheduling) |
| lockedAt / lockedBy | date/text | claim stamp |
| leaseExpiresAt / heartbeatAt | date | crash-recovery window |
| startedAt / finishedAt | date | |
| errorCode / errorMessage | text | stable codes, human message |
| errorDetails | json | `{retryable, attempts, details{...}}` incl. traceback tail |
| result | json | handler result summary |
| idempotencyKey* U | text | duplicate creation returns existing job |
| cancelRequested | bool | cooperative cancellation flag |
| parent R | jobs | chain pointer (e.g. publish after write), no cascade |

Indexes: UNIQUE idempotencyKey; (status, availableAt, priority); (project, status);
(entityType, entityId); (type, status).

Worker poll query: fresh `(pending || retrying) && availableAt <= now`
(order priority DESC, created ASC) plus stale recovery
`running && leaseExpiresAt < now`.

### 3.13 job_leases

| field | type | notes |
|---|---|---|
| job* R U | jobs | cascade — the unique constraint IS the atomic claim |
| workerId* | text | |
| expiresAt* | date | extended by heartbeats |

Index: UNIQUE job; (expiresAt).

### 3.14 job_events (append-only)

| field | type | notes |
|---|---|---|
| job R | jobs | nullable (system events), cascade |
| project* R | projects | denormalized for fast filters |
| eventType* | text | see event taxonomy in ARCHITECTURE §5.7 |
| message | text | human-readable summaries |
| metadata | json | structured detail (stage, provider stats, ids) |

Indexes: (job, created); (project, created).

### 3.15 publishing_runs (publish audit)

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| article* R | articles | cascade |
| job R | jobs | nullable, no cascade |
| status* | sel | `pending` \| `published` \| `failed` \| `skipped_duplicate` — ⚠ the repository also writes `"unpublished"` (unpublish flow) which this enum does not allow (ARCHITECTURE §11.1) |
| attempt | num | 1-based per article |
| mode | sel | `draft` \| `publish` — ⚠ unpublish writes `"unpublish"` (not allowed) |
| wordpressPostId | num | |
| wordpressUrl | text | |
| wordpressCategoryId / wordpressCategory | text | category used for the published post |
| responseMetadata | json | includes `requestId`, `responseStatus`, `mode`, `link` on success |
| error | json | structured failure |
| startedAt / completedAt | date | |

Indexes: (project, created); (article, created).

> Note: the repository writes a `requestId` key on create, but the collection defines
> no such field — PocketBase drops it; the request id persists via
> `responseMetadata.requestId`. Documented as-is to match reality.

### 3.16 provider_metrics

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| provider* / model / operation* / day* | text | aggregation key; day = `YYYY-MM-DD` |
| requestCount / successCount / failureCount / retryCount | num | |
| promptTokens / completionTokens | num | token usage |
| latencySum | num | ms |
| latencyBuckets | json | histogram → P95 computed at read time |

Indexes: UNIQUE (project, provider, model, operation, day); (project, day).
Accumulated in memory per worker; flushed every 30 s and at shutdown.

### 3.17 schedules

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| name* | text | |
| kind* | sel | `index` \| `write` \| `publish` |
| enabled | bool | |
| intervalMinutes* | num | ≥1 |
| nextRunAt / lastRunAt | date | due-polling on (enabled, nextRunAt) |
| payload | json | extra descriptor |

Index: (enabled, nextRunAt).

### 3.18 worker_heartbeats (v1.1.0)

Worker liveness registry: each worker process upserts ONE row (unique
`workerId`) every heartbeat interval; the web reads the rows for the workers
dashboard (active/stale/offline + per-session job counts).

| field | type | notes |
|---|---|---|
| workerId* U | text | unique per worker process |
| hostname / version | text | |
| pid / maxConcurrentJobs | num | |
| startedAt / lastHeartbeatAt | date | beacon timestamp |
| runningJobs / completedJobs / failedJobs | num | per-session engine counters |
| scheduleLastPollAt | date | scheduler loop beacon |
| scheduleDue / scheduleCreated / scheduleFailed | num | scheduler counters |

Index: UNIQUE workerId.

### 3.19 app_settings (singleton)

| field | type | notes |
|---|---|---|
| key* U | text | `default` |
| value | json | seeded global defaults: `default_llm_provider=openai_compat`, `default_embedding_provider=openai_compat`, `default_embedding_model=""`, `default_embedding_dimensions=0`, `heartbeat_interval=15`, `llm.{outline|section|meta|review}` role configs (models empty — each project's connection supplies one; temp 0.7, max_tokens 4096, timeout 120) |

### 3.20 project_members

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| user* R | users | cascade |
| role* | sel | `owner` \| `admin` \| `editor` \| `viewer` |

Indexes: UNIQUE (project, user); (user).
Role semantics: owner/admin/editor may mutate; owner/admin for destructive ops;
platform admins bypass membership checks entirely.

### 3.21 users (built-in, extended)

Added by bootstrap if missing: `role` (sel: `admin` \| `member`) and `displayName`
(text). Sign-in is **OAuth2 only** — bootstrap disables `passwordAuth`, `otp` and
`mfa`, enables the Google/GitHub providers, and keeps the collection's API rules
superuser-only **except `createRule = '@request.context = "oauth2"'`**, which
lets PocketBase create the account on a first OAuth sign-in without opening the
REST create endpoint. New OAuth sign-ups get `role=member`; `SEED_ADMIN_EMAIL`
(with `SEED_ADMIN_PASSWORD` only when the record must be pre-created) provisions
the platform admin by email.

### 3.22 google_ads_connections

OAuth refresh token per user (encrypted), used by the research engine. One row per
user (unique `user`). Managed from the project **Find opportunities** tab after
connecting via the project's `google_ads` integration.

| field | type | notes |
|---|---|---|
| user* R | users | cascade |
| googleAccountId | text | Google account id |
| email / displayName | text | account identity |
| refreshTokenEnc | text | Fernet ciphertext — never returned/rendered/logged |
| tokenMetadata | json | scopes, expiry, token type |
| status | sel | `connected` \| `expired` \| `revoked` \| `error` |
| lastError | text | human-readable last failure |
| lastVerifiedAt | date | |
| createdBy | text | audit |

Indexes: UNIQUE user; status.

### 3.23 google_ads_customers

Selectable customers (accounts) exposed by a connection; optionally bound to a project.

| field | type | notes |
|---|---|---|
| connection* R | google_ads_connections | cascade |
| project R | projects | optional binding, no cascade |
| customerId* | text | Google Ads customer id |
| descriptiveName / currencyCode / timeZone / managerCustomerId | text | metadata |
| isManager / accessible | bool | |
| metadata | json | raw probe metadata |

Indexes: UNIQUE (connection, customerId); (project).

### 3.24 research_runs

One row per research run. Stage summaries live in `stageState` (resumable).

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| name | text | |
| researchType | sel | `keywords` \| `site` \| `competitors` \| `mixed` \| `import` \| `harvest` |
| status | sel | `pending` \| `running` \| `completed` \| `failed` \| `cancelled` \| `partial` |
| currentStage | sel | `validate` \| `wordpress_sync` \| `keyword_collection` \| `competitor_crawl` \| `serp` \| `clustering` \| `gaps` \| `opportunities` \| `finalize` |
| config / targeting | json | mode, clustering, goal, country/language/locale/network, import payload |
| progress | num | 0–100 |
| stageState | json | per-stage resume summaries |
| counts | json | row counts per stage |
| providerVersions | json | provider/model provenance |
| errorCode / errorMessage / errorDetails | text/text/json | structured failure |
| job R | jobs | no cascade |
| connection R | google_ads_connections | no cascade |
| customerId | text | |
| fingerprint | text | targeting+seeds hash → run cache dedupe |
| startedAt / completedAt | date | |
| createdBy | text | audit |

Indexes: (project, created); (project, status); (project, fingerprint).

### 3.25 research_seeds

| field | type | notes |
|---|---|---|
| run* R | research_runs | cascade |
| seedType* | sel | `keyword` \| `url` \| `site` \| `competitor` |
| value / normalizedValue | text | |

Index: (run, seedType).

### 3.26 keywords

Normalised keyword catalogue per project (identity excludes the run so keywords are
shared across runs/targeting).

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| normalizedKeyword* | text | |
| displayKeyword | text | |
| language / locale / locationId / locationName | text | targeting identity |
| source | text | e.g. `google_ads`, `keyword_planner_import` |

Indexes: UNIQUE (project, normalizedKeyword, language, locationId); (project, normalizedKeyword).

### 3.27 keyword_metrics

Per-run Google Ads metrics for one keyword (a keyword legitimately carries different
metrics per targeting).

| field | type | notes |
|---|---|---|
| run* R / keyword* R | research_runs / keywords | cascade |
| avgMonthlySearches | num | measured (Google Ads) |
| competition / competitionIndex | text/num | **paid** competition, never organic difficulty |
| averageCpcMicros / lowTopOfPageBidMicros / highTopOfPageBidMicros | num | micros |
| currencyCode | text | |
| intent | sel | `informational` \| `commercial` \| `transactional` \| `navigational` \| `local` \| `comparison` \| `unknown` |
| intentConfidence / intentSource | num/text | |
| cluster R | clusters | no cascade |
| observedAt | date | |

Indexes: UNIQUE (run, keyword); (keyword); (run, avgMonthlySearches).

### 3.28 keyword_volumes

| field | type | notes |
|---|---|---|
| run* R / keyword* R | research_runs / keywords | cascade |
| year / month | num | |
| monthlySearches | num | historical monthly volume |

Index: UNIQUE (run, keyword, year, month).

### 3.29 clusters

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| run R | research_runs | cascade |
| name* / slug | text | label / slug |
| parentCluster R | clusters | no cascade |
| size | num | keyword count |
| primaryKeyword / summary | text | |
| method | sel | `deterministic` \| `embedding` \| `llm` \| `jev` \| `mixed` |
| status | sel | `proposed` \| `accepted` \| `rejected` |
| confidence | num | |
| meta | json | |

Indexes: (project, run); (project, name).

### 3.30 competitor_pages

Crawled competitor pages (sitemap-first, robots-respecting, cached by content hash).

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| run R | research_runs | cascade |
| domain / url / canonicalUrl | text | |
| title / metaDescription / h1 | text | |
| headings / schemaTypes | json | |
| wordCount | num | |
| contentType / language | text | |
| contentHash / textHash | text | change detection |
| status | sel | `pending` \| `fetched` \| `failed` \| `skipped` \| `unchanged` |
| error | text | |
| fetchedAt / lastChangedAt | date | |

Indexes: (project, canonicalUrl); (run).

### 3.31 content_gaps

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| run R | research_runs | cascade |
| gapType | sel | `competitor_only` \| `you_only` \| `under_served` \| `expansion` \| `update` \| `supporting` \| `both` |
| cluster R | clusters | no cascade |
| keyword | text | |
| demand / competitorCoverage / yourCoverage / score | num | |
| competitorPages / notes | json | |

Index: (run, gapType).

### 3.32 article_ideas (opportunities)

| field | type | notes |
|---|---|---|
| project* R | projects | cascade |
| run R | research_runs | cascade |
| title* / suggestedTitle | text | |
| primaryKeyword / secondaryKeywords | text/json | |
| cluster R / parentCluster R | clusters | no cascade |
| intent | sel | same intent enum as keyword_metrics |
| intentConfidence / businessGoalMatch | num | |
| contentType / action* | text/sel | action `generate` \| `update` \| `expand` \| `support` \| `reject` |
| actionConfidence | num | |
| opportunityScore / scoreVersion / scoreComponents | num/text/json | transparent, versioned score |
| searchVolume / searchTrend | num/json | measured |
| googleAdsCompetition / googleAdsCompetitionIndex | text/num | **paid** competition |
| serpOpportunityScore / contentGapScore / businessRelevanceScore / coverageScore / uniquenessScore | num | score components |
| recommendedAngle / uniqueValueProposition / targetAudience / contentBrief | text | |
| questions / entities / internalLinks / evidence | json | |
| existingArticle R | articles | no cascade |
| canonicalExistingUrl | text | |
| locale / language | text | |
| status | sel | `proposed` \| `accepted` \| `roadmap` \| `rejected` \| `merged` \| `generated` |
| confidence | sel | `high` \| `medium` \| `low` |
| article R | articles | no cascade — created on handoff |
| createdBy | text | user id that accepted/proposed the idea |

Indexes: (run, status); (project, status, opportunityScore); (project, action).

### 3.33 serp_queries

Cached SERP observations (only when a `serp` integration exists).

| field | type | notes |
|---|---|---|
| project R / run R | projects / research_runs | cascade / cascade |
| keyword / provider / locale / location / device | text | identity |
| resultCount | num | |
| features / questions / relatedSearches / raw | json | |
| observedAt | date | TTL basis |

Indexes: UNIQUE (project, keyword, provider, locale, location); (run).

### 3.34 serp_results

| field | type | notes |
|---|---|---|
| query R | serp_queries | cascade |
| position | num | |
| url / domain / title / snippet | text | |
| isFeaturedSnippet / isPeopleAlsoAsk | bool | |
| metadata | json | |

Index: (query, position).

### 3.35 billing_products

Purchasable plans, managed-AI top-ups and one-time services — trusted server-side
rows (prices are integers in minor units, never floats). Seeded once by
`seed_billing_products` (never overwritten); legacy credit-pack codes are retired
(inactive), not deleted.

| field | type | notes |
|---|---|---|
| code* | text | U; stable identifier used by checkout |
| name* / description | text | |
| type* | sel | `plan` \| `credit_pack` \| `service` |
| active | bool | only active rows are listed/purchasable |
| priceCents* | num | integer minor units (cents) |
| currency* | text | e.g. `USD` |
| credits | num | managed-AI articles included (0 for BYO-only plans) |
| planDays | num | hosting days granted (0 for top-ups/services) |
| features | json | display bullets |
| sortOrder | num | display order |
| gumroadProductId | text | Gumroad product id; verifies the webhook's `product_id` |
| gumroadPermalink | text | slug after `https://gumroad.com/l/`; builds the checkout URL |
| metadata | json | |

Indexes: UNIQUE code; (active, sortOrder).

### 3.36 billing_entitlements

One row per purchased plan period. Plans are prepaid periods: a Gumroad membership
renewal extends the period from the current expiry rather than creating a second one.

| field | type | notes |
|---|---|---|
| user* R | users | |
| product R | billing_products | |
| planCode / planName | text | snapshot |
| status* | sel | `active` \| `expired` \| `cancelled` |
| startsAt / expiresAt | date | prepaid window |
| invoice R | billing_invoices | U; exactly one entitlement per paid invoice |
| metadata | json | |

Indexes: (user, status); (expiresAt); UNIQUE invoice.

### 3.37 billing_invoices

One row per checkout attempt; snapshots the purchased terms so later product edits
never change an existing invoice.

| field | type | notes |
|---|---|---|
| user* R | users | no cascade |
| product R | billing_products | |
| invoiceNumber* | text | U; `INV-<epoch>-<hex>` |
| productCode / productName / productType | text | snapshot |
| priceCents / currency / credits | num/text/num | snapshot |
| planDays | num | snapshot of the plan period |
| status* | sel | `pending` \| `awaiting_payment` \| `paid` \| `partially_paid` \| `failed` \| `expired` \| `cancelled` \| `refunded` \| `needs_review` |
| provider / providerReference / checkoutUrl | text | provider linkage (`providerReference` = Gumroad sale id) |
| correlationToken | text | random per checkout; echoed by Gumroad in `url_params` / custom fields |
| gumroadSubscriptionId | text | set once the sale belongs to a membership; matches renewals |
| expectedAmountUsd / paidAmountUsd / overpaidAmountUsd | num | USD |
| expiresAt / paidAt / fulfilledAt | date | |
| error | text | last failure reason |
| metadata | json | |

Indexes: UNIQUE invoiceNumber; (user, created); (provider, providerReference); (correlationToken); (gumroadSubscriptionId); (status).

### 3.38 billing_payment_events

Verified provider webhook notifications (dedup key unique). Append-mostly.

| field | type | notes |
|---|---|---|
| provider* / eventKey* | text | eventKey U; provider + status + confirmation counters |
| invoice R | billing_invoices | |
| eventType / providerStatus | text | provider-native status preserved |
| processed | bool | idempotency guard |
| receivedAt / processedAt | date | |
| error | text | |
| payload | json | raw notification |

Indexes: UNIQUE eventKey; (invoice); (processed).

### 3.39 billing_usage

One row per metered generation attempt — **managed-AI only**. Projects with their
own LLM integration (BYO keys) are unmetered and create no usage row.

| field | type | notes |
|---|---|---|
| user* R | users | no cascade |
| project R | projects | |
| operationKey* | text | U; e.g. `write:article:<topicId>` |
| source* | sel | `credit` \| `free` (both permitted; `free` is legacy free-tier usage) |
| quantity | num | managed-AI credits consumed |
| unit | text | `article` |
| status* | sel | `reserved` \| `completed` \| `released` |
| job | text | job id (audit, not a relation) |
| creditTransaction R | credit_transactions | set for a credit spend |
| completedAt / releasedAt | date | |
| metadata | json | `{metered: "managed_ai"}` |

Indexes: UNIQUE operationKey; (user, created); (user, source, status); (job).

### 3.40 credit_transactions

**Append-only** managed-AI credit ledger: `grant` (+) on a paid plan/top-up,
`spend` (−) on a managed-AI generation, `refund` (+) on release, `adjustment` (±)
manual. Never edited.

| field | type | notes |
|---|---|---|
| user* R | users | no cascade |
| kind* | sel | `grant` \| `spend` \| `refund` \| `adjustment` |
| quantity* | num | signed |
| reason | text | |
| invoice R | billing_invoices | |
| usage R | billing_usage | |
| idempotencyKey* | text | U; `invoice:<id>:credits`, `usage:<id>`, `refund:<id>` |
| metadata | json | |

Indexes: UNIQUE idempotencyKey; (user, created); (invoice).

### 3.41 link_fixes

One internal-link audit/repair attempt per article; a new attempt after a later
edit is a new row. `plan` holds the operations and their offsets, so a diff is
re-renderable without rescanning.

| field | type | notes |
|---|---|---|
| project* R | projects | |
| article* R | articles | cascade delete |
| status* | select | `planned` → `applied` → `verified` / `unverified`; `rolled_back`, `skipped` |
| reason | text | why the plan has work (or why it was skipped) |
| plan | json | operations, targets, options and the pre-edit outline |
| beforeHash / afterHash | text | sha256 of `finalHtml` before/after the local write |
| beforeRevision | number | checkpoint revision saved before the local write |
| checkedLinks / placedLinks | number | counts for the UI |
| missingAfterPush | json | read-back gaps; a non-empty list means `unverified` |
| error | json | last failure (provider message trimmed) |
| verifiedAt | date | set only after a successful read-back |

### 3.42 search_performance

Daily per-page Search Console totals. A missing day is missing data, never zero
demand; every query filters by project.

| field | type | notes |
|---|---|---|
| project* R | projects | |
| page* R | text | exact Search Console page URL |
| date* R | date | the reported day (UTC midnight) |
| clicks / impressions | number | Google's numbers, unmodified |
| ctr / position | number | fraction (0–1) and average position |

### 3.43 search_queries

Top queries per page for one 28-day window (top 20 per page, by impressions).
Rows are upserted per window, so a re-sync never duplicates.

| field | type | notes |
|---|---|---|
| project* R | projects | |
| page* R | text | exact Search Console page URL |
| query* R | text | the query string |
| windowStart / windowEnd | date | inclusive window |
| clicks / impressions / ctr / position | number | Google's numbers for that window |

### 3.44 refresh_opportunities

One evidence-backed refresh candidate per `(article, kind, periodEnd)`. The
detector never invents demand: a row exists only when the Search Console rows
support it, and `evidence` carries the numbers that justified it.

| field | type | notes |
|---|---|---|
| project* R | projects | |
| article* R | articles | cascade delete |
| kind* | select | `ctr_gap`, `striking_distance`, `query_mismatch`, `decay`, `cannibalization` |
| severity | select | `low` / `medium` / `high` |
| evidence | json | period, observations, benchmark note (`internal heuristic, not Google data` where applicable) |
| status* | select | `open`, `approved`, `dismissed`, `done` |
| periodStart / periodEnd | date | the Search Console window |
| proposedChange | json | deterministic action, the stored LLM `proposal`, apply metadata and read-back `verification` |

---

## 4. Vector payload contract (Qdrant)

Collection naming: `ezdistro-{project_slug}-{model_slug}`, sanitized and truncated to
63 chars — namespaced per project AND embedding model so switching models never mixes
vectors. Point ids are stable strings `{slug}:{wp_post_id}:{chunk_index}` → idempotent
upserts.

Every point payload carries:

```json
{
  "project":      "<namespace key>",
  "project_id":   "<PB id — EVERY query filters by it>",
  "document_id":  "<PB documents record>",
  "source_id":    "<WP post id>",
  "source_url":   "https://…",
  "title":        "…",
  "chunk_index":  3,
  "content_hash": "sha256…",
  "language":     "fa",
  "created_at":   "YYYY-MM-DD HH:MM:SS.SSSZ",
  "chunk_text":   "…(truncated at 4000 chars)"
}
```

Freshness = `content_hash` equality + matching embedding model/dimensions + unchanged
chunk count. Metadata-only changes update payloads without re-embedding; stale-vector
deletion happens only on explicit full reindexes.

---

## 5. Known drift vs older revisions of this document

- The old document described `publishing_runs.request_id` / `response_status` columns
  and a `claimed` job status; none exist (see §3.15 note and ARCHITECTURE §11).
- Section numbering duplication (two “3.7b”/“3.15” blocks) fixed here.
- Collection count is **46**: the core 21 (`article_images` added in v1.3.0,
  `worker_heartbeats` in v1.1.0, `link_fixes` in Phase 1), the 13 research
  collections added in 2026-10 (§3.22–§3.34), the 3 Search Console tables
  (§3.41–§3.43), and the 6 billing collections added in v1.19.0 (§3.35–§3.40),
  plus the 2 distribution collections and `parasite_pages`.
  The `prompts.type` select carries 35 values and `jobs`
  recognises the job types listed in `app/jobs/handlers.py` — both corrected here.
