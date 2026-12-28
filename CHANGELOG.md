# Changelog

All notable changes to EzDistro Platform. Versions follow the repository's git
tags (`git tag`); see [docs/](docs/README.md) for the architecture that each
release builds on. Format is based on [Keep a Changelog](https://keepachangelog.com/).

> `APP_VERSION` in `app/config.py` tracks the release tag (env-overridable
> app label).

## [v1.37.0] — 2026-12-28

### Added
- **Article workspace prose preview.** Finished sections render as readable prose
  with an **Edit section** switch into the source form; saving returns to preview.
  The writing desk is three panes at ≥1280px with a sticky outline and context rail.
- **Review blocker breakdown.** The review page separates validation issues from
  Editorial QA findings and explains next steps for draft, in-review and
  out-of-review states.
- **Help & docs link** in the account menu opening `/help/README.md`.

### Changed
- **Flat editorial operations ledger UI.** DESIGN.md and PRODUCT.md document the
  Svelte 5 + shadcn-svelte system: flat paper-and-ink hairline sheets, 8px radii,
  no card shadows, gradients or glows, a flat 15rem sidebar, solid four-item mobile
  dock, underline project tabs, a 12px text floor and AA status colors. Primitives,
  app wrappers and every page/tab were restyled; the rebuilt SPA bundle is committed
  under `app/static/ui/`.
- Overview, Websites and project tabs now use flat hairline ledgers instead of card
  grids; website CTAs deep-link to topics, articles or failed jobs by attention state.
- Dark theme lifts primary to `#7575ff` with dark ink on fills for contrast.

### Fixed
- Billing-off installs hide plan purchase actions and show **Unlimited** managed-AI
  usage instead of zero credits.

## [v1.36.2] — 2026-12-27

### Fixed
- **Publishing a second article with the same slug overwrote the first article's
  live WordPress post.** Crash recovery looked up a post by slug and adopted it
  without checking ownership, leaving two local articles pointing at one WordPress
  post; link repair then correctly refused to write either. New publishes now get
  a unique local slug suffix before any lookup/create, orphan recovery never adopts
  a post another article already owns, and updates refuse a shared post id. Existing
  duplicate rows were detached from WordPress and the failed link repair was retried
  and verified by read-back.

## [v1.36.1] — 2026-12-17

### Fixed
- **The Docker build failed in the frontend stage at `npm ci`.** The committed
  `frontend/package-lock.json` was out of sync with `frontend/package.json`: its
  root entry lacked `mode-watcher` and `@internationalized/date`, and it
  installed `tailwind-variants` 4.x instead of the declared 3.x. The lockfile is
  now regenerated from `package.json` (`npm ci` and `npm run build` pass) and
  the prebuilt `app/static/ui/` bundle is rebuilt from it.

## [v1.36.0] — 2026-12-17

### Added
- **Svelte 5 + shadcn-svelte workspace UI.** New Vite + TypeScript frontend under
  `frontend/` with shadcn-svelte primitives, Tailwind 4 theme tokens, Geist
  typography, a dark palette and lazy-loaded page routes with a skeleton
  fallback. The production bundle is committed under `app/static/ui/`.
- **SPA shell and JSON page bridge.** `SpaMiddleware` serves the Svelte shell for
  browser page navigations, while `/api/ui` exposes allowlisted page contexts
  and mutations (mutations require `HX-Request`). Login context is exposed via
  `ui_context`, and disabled accounts get stale `pb_auth` cookies cleared.
- **Multi-stage frontend Docker build.** The Dockerfile builds `frontend/` in a
  Node stage and copies fresh Vite assets into the Python image; `.dockerignore`
  keeps `node_modules`, `dist` and the prebuilt bundle out of the build context.

### Changed
- **Faster workspace page loads.** Repository list and count queries request
  only needed fields (counts fetch just `id`), PocketBase gains composite
  indexes for article and job list ordering, and dashboard, project tab,
  schedule and links contexts fan independent reads out in parallel waves.
  Search Console and publisher integration rows are loaded once per context,
  and opportunity lookups fetch only the referenced published articles.

## [v1.35.0] — 2026-12-17

### Added
- **Internal-link audit and repair.** New domain scanners and planners classify
  anchors R1–R11, report contextual coverage, and apply only text-preserving
  fixes (inline placement, unwrap dead/duplicate/heading/over-dense links, trim
  Related leftovers). New jobs `audit_article_links` and `repair_article_links`,
  `link_fixes` history, and the Internal links project tab. Every push is read
  back from WordPress before a fix counts as `verified`; `unverified` records
  the missing anchors without failing the publish. New articles place outline
  links inside existing sentences and flag leftovers for review instead of
  dumping a Related list.
- **Search Console ingestion and refresh opportunities.** Per-project Search
  Console OAuth connection, 28-day page/query ingestion into
  `search_performance` / `search_queries`, and deterministic evidence-backed
  opportunities (`ctr_gap`, `striking_distance`, `query_mismatch`, `decay`,
  `cannibalization`) in `refresh_opportunities`. The Opportunities tab reviews
  evidence, creates guarded section-level refresh proposals, shows diffs, and
  verifies the live page after push. Refresh requires approval by default.
- **Multilingual publishing with Polylang.** One project per locale (maximum
  10), Polylang language on create, translation-group linking through the
  bundled `deploy/ezdistro-translations.php` mu-plugin, and `hreflang` read-back
  into `hreflangStatus`. Details in `docs/MULTILINGUAL.md`.
- **Parasite capability safeguards.** Platform metadata now carries API version
  and sunset warnings, cost per post (with/without link), opt-ins for X link
  posts and Reddit automatic posting, UTM-tagged links, a per-project daily
  cost cap, a daily/on-connect `parasite_preflight` job that disables failing
  accounts, and post-publish public-page verification of the anchor, `rel` and
  canonical URL.

### Fixed
- **The Links tab's "Apply planned fixes" button queued nothing.** With no
  explicit selection it now queues every planned fix for the project.
- **Escaped link hrefs in read-back verification** are unescaped before
  comparison, so entities such as `&amp;` do not make a verified repair look
  missing.

### Changed
- The schema grows to **46 collections** (adds `link_fixes`,
  `search_performance`, `search_queries`, `refresh_opportunities`) and
  **32 registered job types**.

## [v1.34.1] — 2026-12-04

### Fixed
- **The Parasite tab went blank when the page inventory was unreadable.**
  A schema that lags the code (for example a database that has not run
  `bootstrap` since `parasite_pages` was added) made the whole tab fail, so the
  start form lost its scope, mode and platform options. Options now come from a
  DB-free helper and each database-backed section degrades independently with a
  warning in the log; the form still renders and the page map explains that it
  is empty.

## [v1.34.0] — 2026-12-04

### Added
- **Parasite: scope-first off-site promotion.** A campaign now promotes a whole
  website, product, service or section instead of one article. The agent observes
  the site's real pages (sitemap, home links, WordPress, published articles) into
  the new `parasite_pages` collection, ranks uncovered commercial/evaluation
  pages first (never by word count), and plans one piece per page with a primary
  plus supporting link plan.
- **Autonomous plan → write → schedule → publish loop.** New jobs
  `parasite_refresh_pages`, `parasite_plan`, `parasite_generate_draft` and
  `parasite_publish`, plus a `parasite_tick` heartbeat in the schedule poll.
  Automatic campaigns keep planning and writing on their cadence; any active
  campaign publishes a due, explicitly scheduled piece.
- **Publishing accounts and adapters.** `integrations` category `parasite` with
  encrypted secrets; table-driven adapters for LinkedIn (OAuth), DEV Community,
  Hashnode, X and Reddit. A format publishes only when the connected account's
  documented API supports it; everything else stays a prepared manual draft.
- **Ambiguity is never retried blindly.** A timeout after the request may have
  been accepted sets `publishState="uncertain"` and waits for a human; a 401/403
  marks the account unhealthy, disables it and sets the piece to `needs_account`.
  Published ids and URLs are recorded as facts, never as ranking or conversion
  claims.
- **Parasite workspace UI** on the renamed Distribution tab: scope form, piece
  queue with publish state and target page, coverage view, page map, connection
  editor and per-piece publish/schedule/uncertain flows.

### Changed
- Distribution campaigns and opportunities carry scope, target-page, multi-link,
  account, schedule and publish-state fields; legacy article/topic campaigns keep
  working and stay manual.
- New default prompts for Parasite planning (`parasite_plan_*`) and drafting
  (`parasite_draft_*`).

## [v1.33.3] — 2026-12-04

### Fixed
- **The real cause of the 500-on-every-request outage.** The image resolved
  `opentelemetry-api` 1.46.0, which changed `_logs.get_logger()`'s signature
  and made its default logger provider look configured. FastAPI 0.142.2's
  automatic request telemetry calls it with three positional arguments, so
  every request (even `/health`) raised `TypeError` and returned 500 while the
  workers kept running. Pin `opentelemetry-api==1.45.0`.

## [v1.33.2] — 2026-12-04

### Fixed
- **Every request returned 500 after a fresh image build.** `requirements.txt`
  only asked for `fastapi>=0.115`, so the build picked up 0.165.1 (with
  starlette 1.10.0), whose `fastapi.terminal` ASGI wrapper raises
  `TypeError: get_logger() takes 1 positional argument ...` on every request.
  FastAPI and Starlette are now pinned to the pair the app is tested with.

## [v1.33.1] — 2026-12-04

### Fixed
- **Valid articles failed assembly because they discussed code.** The
  suspicious-output check flagged any `{{`/`}}` (including `{{customer_name}}`
  inside `<code>` examples) and treated the ordinary words `TODO`/`FIXME` as
  leftover placeholders. Code samples are now ignored and only template tokens
  shaped like the prompt templates (`{{ article.title }}`) are rejected.
- **`&` in a keyword failed the keyword-in-heading check.** Keyword comparison
  now treats `&` and `and` (and HTML entities such as `&amp;`) as equivalent.

## [v1.33.0] — 2026-12-03

### Added
- **Distribution workspace.** A project tab that answers "where should this
  article be published besides my site?" — it matches one source piece against
  a curated platform catalog, prepares a destination-specific contribution with
  a deliberate link decision, and records the public URL afterwards. Publication
  stays manual; nothing posts anywhere. Reddit, Quora, Stack Overflow and
  editorial pitches stay `needs_research` until the user names a specific
  destination, and without a SERP source every match is marked provisional.
  Adds `distribution_campaigns` / `distribution_opportunities`, 4 prompt types
  and the `find_distribution_opportunities`, `generate_distribution_draft` and
  `distribution_sync` job types.
- **Local dev sign-in bypass.** `DEV_AUTO_LOGIN_EMAIL` signs in as one user
  without the OAuth round trip when `ENV` is not `production`; ignored in
  production.

### Fixed
- **A Gumroad return link without an invoice number showed "payment not
  found".** Gumroad sends buyers back to a fixed per-product URL, so the return
  page now reconciles the newest open invoice of the signed-in user.

## [v1.32.0] — 2026-12-02

### Fixed
- **A retried generation after a release was free.** Ledger idempotency keys were
  per usage row, so the second reservation for the same `operationKey` collapsed
  into the first (refunded) debit. Keys now include the attempt number.
- **Web and worker could jointly spend the last managed-AI credit.** The per-user
  lock is per process; the debit is now re-checked against the ledger and backed
  out with a compensating refund when the balance goes negative.
- **A `FILLED` payment below the invoice total no longer grants anything.** The
  filled amount is compared with the snapshot price and stored as `partially_paid`
  instead of granting the plan/credits.
- **Billing is only live when it can actually sell.** `BILLING_ENABLED=true` with no
  Gumroad credentials used to paywall users the instance could not take money from;
  `BillingService.enabled` now also requires a configured provider, and the page
  shows a setup notice instead.

### Changed
- **Payments moved from PayRam to Gumroad.** Gumroad hosts checkout, so the
  self-hosted `/checkout/{reference}` page, the deposit-address/QR/countdown flow,
  the card on-ramp hand-off and the arbitrary-amount `POST /api/checkout` API are
  gone (`app/api/checkout.py`, `app/providers/payments/payram.py`,
  `app/templates/pages/checkout/*`, `app/static/js/checkout.js`,
  `app/static/js/qrcode.js`). The checkout button now `HX-Redirect`s to the plan's
  Gumroad product page; the webhook is `POST /api/webhooks/gumroad`
  (alias `/api/gumroad/webhook`). New settings: `GUMROAD_ACCESS_TOKEN`,
  `GUMROAD_WEBHOOK_SECRET`, `GUMROAD_CHECKOUT_BASE_URL`,
  `GUMROAD_CHECKOUT_REFERENCE_FIELD`, `GUMROAD_TIMEOUT_SECONDS`; all `PAYRAM_*`
  settings are removed. New `billing_products` fields `gumroadProductId` /
  `gumroadPermalink`, and `billing_invoices` fields `correlationToken` /
  `gumroadSubscriptionId`. Existing PayRam invoices and events are preserved as
  history.
- Removed the dead `BILLING_OVERPAYMENT_POLICY` setting; the documented policy is
  fixed (record the excess, grant only the invoice terms).

## [v1.31.3] — 2026-11-17

### Fixed
- **A five-hour image outage still killed articles.** The retry floor was 12
  attempts (~4 h) and the live gateway answered `503 no_healthy_sellers` for
  longer than that; the cover died, the publish behind it died, and the article
  was parked as `failed`. Image generation now gets a 48-attempt floor (~2
  days of jittered backoff) and publishing 60, so it outlasts the horizon it
  waits on.
- **An empty completion is retried, not fatal.** The gateway answers 200 with
  no text on long generations (`deepseek-v4.1-flash`), which was classified
  `PermanentError` — one hiccup killed a section or a whole write job, and
  assembly then failed with "3 section(s) have no job left". Empty content with
  a normal `finish_reason` is now a transient error; the "model burned its
  token budget" case keeps its actionable permanent message.
- **A pooled HTTP client is no longer closed behind a provider's back.** The
  worker's idle sweeper closed keep-alive clients after two minutes; a provider
  caches its client for its lifetime, so its next call failed with "Cannot send
  a request, as the client has been closed" (seen live on a retry hours later).
  The pool is bounded by the number of integrations, so the sweeper is gone.

## [v1.31.2] — 2026-11-15

### Fixed
- **A provider blip no longer kills an article for good.** Image jobs died
  after three attempts (~90 seconds of backoff) when a gateway answered
  `503 no_healthy_sellers`, and the publish that was waiting on the cover then
  failed permanently, leaving the article `failed` with no retry. Image
  generation now gets a twelve-attempt floor (~4 hours of jittered backoff,
  `imageMaxRetries` can raise it), publishing waits the same distance, and
  `python -m app.scripts.requeue_failed_work --apply` re-queues articles that
  were failed this way. The fallback provider also keeps the smaller canvas the
  primary stepped down to instead of asking the size with no sellers again.
- **Alt text can no longer block an article.** The image-plan validator
  rejected alt text over 300 characters while the prompt never stated the
  limit, so a chatty model made the plan permanent and every publish behind it
  failed. Overshooting alt text is now trimmed at a word boundary and the
  prompt states the limit.
- **Waiting for images is not a failed publish attempt.** The wait check ran
  inside the publish `try`, so every 30-second poll recorded a failed
  `publishing_runs` row and flipped the article to `failed` (513 of the 581
  failed runs on the live install were these polls). The check now runs before
  any publish state is written.
- **Manual publishing waits for the article's images like auto-publish does**
  (40 attempts instead of 3).

## [v1.31.1] — 2026-11-01

### Fixed
- **The deposit QR scans on the first try.** The encoder drew the symbol edge
  to edge; ISO/IEC 18004 requires four modules of quiet zone, which phone
  cameras in poor light are unforgiving about. The viewBox and background are
  now padded by exactly that margin. The encoded payload is unchanged.

### Changed
- **The checkout page says what it is doing.** Each state is announced through
  a live region, focus moves to the new state's heading, and the panel reports
  `aria-busy` while loading. The coin picker opens with four methods and a
  "Show N more" control instead of a long scroll; copying the address confirms
  on the button and in the live region and no longer claims success when both
  clipboard paths fail. State changes cross-fade, and the ping/pulse
  animations and transitions respect `prefers-reduced-motion`. Small labels
  gained contrast, the page respects safe-area insets, and a partial payment
  links back to the same deposit address.

## [v1.31.0] — 2026-11-01

### Added
- **Customers pay on our domain.** `/billing` now opens a self-hosted crypto
  checkout at `/checkout/{reference}` instead of redirecting to PayRam's hosted
  page: one card with the order total, a coin/network picker, the deposit
  address with a client-generated QR code, a live expiry countdown and the
  paid/partial/expired/error end states. PayRam stays the payment rail; the API
  key remains server-side. New routes: `POST /api/checkout`,
  `GET /api/checkout/{ref}` (three fields only), `GET /api/checkout/{ref}/options`
  and the webhook alias `/api/payram/webhook`. The QR encoder is a small
  byte-mode/ECC-M implementation in `app/static/js/qrcode.js` — no new
  dependency and no image API.
- **Card / Apple Pay / bank hand-off.** The method chooser now offers PayRam's
  card and fiat on-ramp alongside crypto, with a short wallet/KYC explainer and
  a same-tab jump to PayRam's hosted page (never iframed). The tab is hidden for
  currency/network-restricted orders (`PAYRAM_CARD_ONRAMP_ENABLED=false` turns
  it off entirely). `/checkout/{reference}/return` shows processing with a
  manual refresh while the provider confirms, then thank-you/expired; the
  webhook still fulfils exactly once. No create-onramp-session endpoint exists
  in this PayRam version (`/swagger` and `/openapi.json` are disabled), so the
  app does not invent one.

## [v1.30.2] — 2026-10-30

### Fixed
- **Internal links no longer disappear when retrieval is down.** The outline
  only offered the writer the pages the vector store returned, so a failed
  embedding or Qdrant call silently produced articles with zero internal links
  (and zero inbound links in `build_internal_links`). Link candidates now fall
  back to the project's own published pages in PocketBase, ranked lexically.
  `app/scripts/backfill_internal_links.py` repairs articles that were published
  without links.
- **Inbound link building actually places links.** It only searched for the new
  article's full keyword or title inside older pages, and a long-tail keyword
  almost never appears verbatim — 71 of 76 completed jobs linked nothing. It now
  also tries the keyword's shorter word runs (longest first), so a page saying
  "automate content creation" can link to "how to automate content creation
  with AI" without rewriting a single word.
- **`mistral-embed` is a known embedding model.** It maps to 1024 dimensions, so
  a Mistral embedding connection no longer creates a collection with the wrong
  vector size.

## [v1.30.1] — 2026-10-30

### Fixed
- **The Search Console deep link no longer carries session-bound extras.**
  Google's own UI rewrites an inspection page to `…&id=<inspection-id>`, and that
  form is bound to the browser session — re-opening it from the app landed on the
  property home instead of the page. The link now sends only `resource_id` and
  `url` (what Google's own form uses) and never an `id` or `hl`.

### Changed
- **The published-articles rows trade the dead-end Google button for a copy-URL
  control.** Google inspects one URL at a time and the tab already links the
  property, so the row now copies its page URL (to paste into "Inspect any URL").
  The article title is the clickable live URL, which drops the separate URL
  column and keeps long URLs readable.

## [v1.30.0] — 2026-10-29

### Added
- **Submit every published article at once.** The Index Now tab gained
  **Submit all N**, which queues every live article on the configured host in one
  go — chunked to the protocol's 10 000-URL limit, with articles on another host
  skipped and counted, and the count shown being the project's real number of
  live articles. Search Console has no bulk endpoint, so Google keeps the
  per-article URL Inspection button; the tab adds a link to the property itself.
- **A project can set its Search Console property.** The Google buttons default
  to the Domain property of the website host (`sc-domain:example.com`). A site
  verified as a URL-prefix property (`https://example.com/`) can now name it in
  the setup form, with a warning when the value is the shape Search Console would
  offer to "add" — meaning it does not exist in the account.

### Fixed
- **The Google deep links use a property Google accepts.** `resource_id` was sent
  as a bare host, which Google rejects with a 400 (only `sc-domain:host` or a
  URL-prefix property are valid), so the per-article "Request indexing on Google"
  action could not open URL Inspection. A bare host is now promoted to the Domain
  property and URL-prefix values are normalized with their trailing slash.

## [v1.29.3] — 2026-10-29

### Changed
- **The Index Now setup is read-only, and every submission is verified first.**
  EzDistro no longer uploads the key file into the WordPress media library: most
  engines do not honour a non-root `keyLocation`, so the upload proved the wrong
  thing and wrote into the customer's site. The owner places `<key>.txt` (the tab
  gives the download and the exact URL it must open at), and the app checks it.
  **Verify key file** now checks both the domain root and the configured key-file
  URL and reports the HTTP status, redirect target or wrong content for each,
  instead of one combined line.
- **A submission now proves the key file before sending.** The domain root is
  tried first (when it serves the key, no `keyLocation` is sent — the format every
  engine supports); the configured URL is the fallback. If neither serves the
  key, the job fails naming both URLs and their results instead of receiving the
  engine's opaque "one or more URLs are not related to your site verified".

### Removed
- **Automatic key-file upload (added in v1.29.0).** The install route, its button
  and the WordPress `.txt` MIME mapping are gone; use **Download** and the
  documented URL instead. Regenerating a key clears the stale key-file URL.

## [v1.29.2] — 2026-10-29

### Fixed
- **IndexNow host mismatches are caught before the batch is dropped.** The
  engine verifies the key file on the host it receives and then requires every
  submitted URL to belong to it, so a `www.`/bare-domain difference, a mixed
  batch or a key file served from another host (a CDN, a different subdomain)
  was rejected as an opaque "URLs are not related to your site verified". The
  submission now derives the host from the URLs and refuses a disagreeing
  batch, key file or configured host, naming the fix in the message.
- **Engine rejections are readable.** The JSON body IndexNow returns
  (`errorCode` + `message`) is parsed: the message leads with a human sentence
  and keeps the provider's own words plus the error code in the text and in the
  job details, instead of one generic line per status.

### Changed
- **The host follows the key file.** When WordPress returns the uploaded file
  from a different host than the one typed (typically `www.`), that host becomes
  the website host on save, regenerate and reinstall — with a toast saying so.
  A stored disagreement is flagged in the tab with the two ways to resolve it.

## [v1.29.1] — 2026-10-29

### Fixed
- **"Request indexing on Google" landed on the property picker.** The Search
  Console link sent the site origin (`https://example.com`) as the property,
  which Google does not match; it now sends the bare domain (or a
  `sc-domain:` Domain property verbatim), so URL Inspection opens on the page.
- **An older database no longer blocks the Index Now save.** A deployment that
  upgraded the code without re-running bootstrap had an `integrations.category`
  select without `indexing`, so every save failed with "Invalid value: indexing."
  The first save now unions the code's select values into the live schema (the
  same idempotent reconciler bootstrap uses) and retries once.

### Changed
- **The Index Now host is filled from the WordPress connection** and the tab
  shows which site the project publishes to. The key-file steps now spell out
  the subfolder case (a `/blog` install whose domain root belongs to something
  else), where the key has to be served from wherever the site can serve it.

## [v1.29.0] — 2026-10-29

### Added
- **Tell the search engines a page is live (IndexNow).** A new **Index Now**
  project tab sets the site host, generates the `<key>.txt` file, submits URLs
  by hand and lists every submission with the engine's reply. With a WordPress
  connection the key file is installed for you: it is uploaded to the media
  library, fetched back and compared to the key, and stored as the submission's
  `keyLocation` — the manual "download and put it in the site root" path stays
  for hosts that block `.txt` uploads, and **Verify key file** re-checks the
  live address at any time. After a live
  publish (`publish`) and after a content refresh (`update`) a
  `notify_search_engines` job is queued — deduped per article per hour, and the
  publish never depends on it. One submission reaches Bing, Yandex, Naver,
  Seznam and Yep; a `202` is a receipt, not a promise. Google is deliberately
  absent: it never joined IndexNow, so the UI offers Search Console URL
  Inspection ("Request indexing") per URL instead of faking a push. The article
  page offers both actions once the article has a live URL. Details:
  `docs/ARCHITECTURE.md` §6.11.

### Fixed
- **The prompt tester no longer dies with an optional retrieval subsystem.**
  With a topic selected it built live retrieval context, and a broken or
  unconfigured embedding/vector connection raised instead of rendering. It now
  renders without context, as the writer does.
- **`venice-embed-1` is a known embedding model.** It maps to 3072 dimensions,
  so a Venice embedding connection no longer creates a Qdrant collection with
  the wrong vector size.

## [v1.28.2] — 2026-10-28

### Fixed
- **Long-lived workers stay online past 24 hours.** The worker authenticated
  with PocketBase once at startup, but the superuser token expires after 24 h
  (`_superusers.authToken.duration`), so every request afterwards was a 401:
  heartbeats stopped, the Workers page showed the worker offline, no job was
  claimed and schedules stalled while the process itself was still running.
  The worker now re-authenticates every 10 minutes (retrying every 60 s while
  PocketBase is unreachable); the web process was already covered by its
  5-minute superuser client cache.

## [v1.28.1] — 2026-10-26

### Fixed
- **Local scripts survive Cloudflare Rocket Loader.** Inline and first-party
  scripts in `base.html` now carry `data-cfasync="false"`, so proxied sites
  keep theme, UI-store and bundle execution order. Third-party scripts are
  unaffected.

## [v1.28.0] — 2026-10-25

### Added
- **Privacy-friendly product analytics (Umami, optional).** Leave
  `UMAMI_WEBSITE_ID` empty and nothing renders, nothing is sent. When set,
  the tracker counts pageviews across HTMX navigations and five milestones
  answer the product questions: `signup_completed`, `project_created`,
  `wordpress_connected`, `article_publish_requested`, `purchase_completed`.
  Setup, event dictionary and funnels: `docs/analytics/umami-measurement-plan.md`.

### Documentation
- **The whole doc set was re-verified against the working tree.** Counts and
  contracts now match the code: 39 collections (20 core + 13 research + 6 billing),
  18 job types, 27 prompt types, 8px selector radius, `publish` as the effective
  default publishing mode, and the marketing-facing tab labels (Websites, Content
  plan, Find opportunities, Site health, Article images, Writing rules, Activity).
  `docs/BILLING.md` now describes what billing actually does — plans are recorded
  entitlements with no feature gating, and managed-AI metering has no platform LLM
  key yet, so a project needs its own LLM connection to generate. README, PRODUCT,
  DESIGN, CONTRIBUTING, SECURITY and AGENTS were corrected alongside.

### Fixed
- **Covers are no longer square, and no longer watermarked.** A cloned project
  copied the source project's image-connection id into its settings, so every
  image job in the copy died with "unknown image provider"; the id is now
  remapped to the copy's own connection. The OpenAI-compatible image adapter
  also sends the requested `aspect_ratio` (gateways such as Venice ignore
  `size` and hand back a square canvas that themes then hard-crop). The
  Chroma model bakes a "Venice" signature into every image, so both projects
  now generate with a clean model.
- **Cheaper images with a real fallback.** Primary model is now
  `venice-flux-2-pro` ($0.03/image, 16:9); the fallback can also be a different
  model on the same connection (previously both had to be different
  connections), so a model with no healthy sellers degrades to the next one
  instead of failing the article.

## [v1.27.3] — 2026-10-25

### Fixed
- **First-time Google/GitHub sign-up works.** The `users` collection had every
  API rule locked to superusers, including `createRule`. PocketBase's OAuth2
  signup creates the account through that rule, so any identity that did not
  already exist failed with `403 Only superusers can perform this action` —
  existing accounts could still sign in, which made it look like "login works,
  signup doesn't". `createRule` is now `@request.context = "oauth2"`: OAuth2
  signup is allowed, direct REST creates on `/api/collections/users/records`
  remain blocked (they get a 400 rule failure).

### Changed
- **Sign-in and sign-up are one page.** `/signup` redirects to `/login`, which
  reads "Sign in or create an account": the provider signs in an existing
  email or creates the account on first use, so a separate signup page only
  added a step. The login page no longer branches on mode.

## [v1.27.2] — 2026-10-24

### Fixed
- **Version strings read the release again.** The `APP_VERSION` default and
  its documented literals still said `1.27.0` after the v1.27.1 tag, so the
  footer, `/health`, worker versions and the PWA cache key reported a stale
  version. They now read `1.27.1`.

## [v1.27.1] — 2026-10-24

### Fixed
- **Sign-in no longer depends on a correct `PUBLIC_APP_URL`.** The OAuth
  callback was built from the configured canonical origin, so a stale value
  made every provider reject the login with `redirect_uri_mismatch`. The
  callback is now built from the scheme and host the browser actually reached
  (falling back to the setting without a Host header); register that exact URL
  at both providers. Billing return URLs still use `PUBLIC_APP_URL`.

## [v1.27.0] — 2026-10-24

### Changed
- **Sign-in and sign-up are Google and GitHub only.** Passwords are gone:
  bootstrap disables password, OTP and MFA auth on the PocketBase `users`
  collection, and `/login` and `/signup` render one provider card each instead of
  a form. The app implements PocketBase's manual OAuth2 code exchange
  (`/auth/oauth2/callback`), keeps the one-off `state` + PKCE verifier in a
  signed, HttpOnly, 10-minute cookie, rejects forged/expired states, refuses
  disabled accounts, and sets the same `pb_auth` session cookie as before. A
  first-time provider login creates the account (`role=member`); an existing
  record is linked by verified email, so a `SEED_ADMIN_EMAIL` account keeps its
  admin role. `PUBLIC_APP_URL` now also defines the callback origin and must
  match the redirect URI registered at both providers. Bootstrap can provision
  the provider credentials from `GOOGLE_OAUTH_CLIENT_ID/SECRET` and
  `GITHUB_OAUTH_CLIENT_ID/SECRET`, and promotes an existing `SEED_ADMIN_EMAIL`
  account to admin on re-run.

## [v1.25.1] — 2026-10-23

### Fixed
- **Deleting a website works again.** PocketBase removes non-cascade relations
  by unlinking them (`prompts.project` → `""`) before deleting the record, and
  that unlink collided with the global prompt of the same type/name/version in
  the unique index — so any project with a prompt failed with
  `validation_not_unique`. Project prompts now cascade with their project
  (global prompts still survive), and a schema test keeps every unique
  `project` index backed by a cascade relation.
- **Creating a website with an existing name no longer fails.** The slug is
  derived from the name, so a second "My Site" hit the unique slug index; the
  generated slug now gets a `-2`, `-3`… suffix. A clone that fails mid-copy
  also deletes the half-created project instead of leaving a broken one whose
  slug blocks the retry.
- **A worker that dies comes back, and a retried job can actually succeed.**
  The container entrypoint only supervised the web process, so workers that
  exited (an unavailable PocketBase during a redeploy, a crash) stayed dead
  while the app kept serving — jobs queued, schedules went late and retries sat
  untouched. Each worker slot is now restarted in place, and worker startup
  retries PocketBase instead of exiting on the first failed login. Manual retry
  now resets the attempt budget, and the retry toast says so when no worker is
  alive instead of promising a run that cannot happen.
- **Assembly can no longer fail the whole article on a repeated H2.** Section
  writers often echo their heading as the first block of the body, so the
  assembler printed the same `<h2>` twice; the article validator rejected it
  (`duplicate_heading`) as permanent, and every retry re-ran the identical
  stored content and failed again. The assembler now drops a section's repeated
  leading heading and de-duplicates any H2 that still collides, so the
  validator's invariant holds on the output it produces.

## [v1.25.2] — 2026-10-23

### Fixed
- **Deleting a website works in production too.** The cascade rule shipped in
  v1.25.1 only reached fresh databases — `collections.import` never updates an
  existing relation field, so production kept `cascadeDelete=false` and deletes
  still failed. Bootstrap now reconciles drifted relation options
  (`cascadeDelete`/`required`) on the live database, the same way it already
  reconciles select values, and a schema test pins the invariant.
- **Copying a website no longer clones its content.** The copy carried the
  source's WordPress connection, so the first indexing/research run mirrored
  that site's published posts into the new project as articles (with the source
  site's `wordpressPostId`, so publishing from the copy would have UPDATED the
  original posts). The site connection and its schedules now stay with the
  source; models, credentials, prompts and settings still copy.
- **Covers generate instead of failing forever.** Some image gateways route per
  (model, size) and answer `no_healthy_sellers` for the planned 1600×896 cover
  while 1280-wide has sellers. A generation now retries one size bucket smaller
  (same aspect ratio, never below the 1200px SEO floor) instead of failing every
  attempt. An article's failed image jobs and the publish that gave up waiting
  for them are resumed together, so "Resume" actually moves the article.
- **Live research progress no longer stalls the app.** The progress fragment
  polled every second and each poll ran a dozen `article_ideas` count queries;
  while a run was active this saturated PocketBase and the browser's connection
  pool. It now polls every 5s and summarises the run with one paged read.
- **Article opportunities generate in parallel.** A 339-cluster run issued 170
  sequential LLM calls (~40s each) and sat at 94% for over an hour. Independent
  batches now run four at a time; prompts and merge order are unchanged, so the
  output is identical — the stage just takes minutes instead of hours.
- **A 429's own wait time is honoured.** Some gateways send the recovery window
  in the body ("reset after 1m 4s") instead of a `Retry-After` header; the engine
  retried inside that window and burned every attempt on a transient capacity
  blip (internal linking failed right after publishing). The hint is parsed into
  `retry_after_seconds`, so the retry waits it out.

## [v1.25.3] — 2026-10-24

### Fixed
- **Approving an opportunity adds it to the content plan, nothing else.** The
  handoff created a draft article (and sometimes a write job) at approval time,
  so "approve all" filled Articles with hundreds of empty drafts for topics that
  were only planned. It now creates a planned topic and stops; the writer makes
  the article when the topic is actually written. Empty drafts from the old
  behaviour were removed and their topics kept in the plan.
- **"Needs attention" counts broken work, not failed history.** It counted every
  failed job row, so one stuck article looked like four problems and the number
  stayed after the article was fixed. It now counts failed articles/topics plus
  failed jobs that own no artifact.

## [v1.26.0] — 2026-10-24

### Changed
- **Billing is now plans, not credit packs with a free allowance.** Users who
  bring their own LLM key are unmetered; only managed-AI generation consumes
  credits. Paid plans (`Cloud`, `Cloud+AI`) grant prepaid access periods that
  stack on renewal, plus a one-off `Setup` service — tracked in a new
  `billing_entitlements` ledger. The free allowance and its reset are gone;
  existing invoices keep their snapshots and nothing historical is reinterpreted.

## [v1.25.0] — 2026-10-20

### Changed
- **Interface refresh.** The shell, page headers, dashboard pipeline, project
  tabs, lists, tables, forms and modals were rebuilt on the same DaisyUI theme
  with a calmer display scale, a single 44px control height, consistent
  hairline surfaces, accessible secondary-text contrast, an underline project
  tab strip, a solid-blue active mobile dock, press feedback, one reduced-motion-
  safe page entrance and a foreground-only progress bar. `DESIGN.md` documents
  the updated tokens; no bespoke CSS classes or new dependencies were added.
- **Billing stays in the rail** under an Account group (also in the account
  menu), so the plan is one click from anywhere.
- **Status badges are softer** (8px corners, no hard 2px tag variants), and
  **closed accordions no longer show a stray divider** — the rule appears only
  while a disclosure is open.
- **Workers, Events, Activity and Automation** were rebuilt on the same list
  vocabulary (status dots, medallions, live badges, coloured schedule kinds),
  and every filter form now uses one stacked label + control alignment instead
  of DaisyUI's floating `fieldset` legends.
- **Dark theme is a graphite ramp, not a void.** Ground `#1a1b21` (page) →
  `#23252d` (panels) → `#383b47` (hairlines) mirrors the light paper → ash →
  mist steps, the brand blue keeps its hue and is lifted only to reach contrast
  (`#7575ff`, 4.7:1 as text, dark ink on its fills), and every text token now
  sits at `text-base-content/60` or heavier (≥4.9:1) instead of the old
  `/40`–`/55` greys.
- **The mobile dock's active item is a filled chip only** — DaisyUI's
  `dock-active` underline bar is no longer applied.
- **The Advanced tab is grouped** into Services & models / Content pipeline /
  Diagnostics with a one-line description per destination.
- **The dashboard shows stage shares** — per-stage progress bars and proper
  singular/plural counts — and the **Workers page leads with a Live status
  rail** instead of five stat cards.

### Fixed
- **Every Alpine-driven modal opened from the shell was dead.** Alpine only
  initializes subtrees that contain an `x-data` root, and the shell had none,
  so `@click="$store.ui.openModal(…)` on Add website / Add topic / Delete
  project did nothing (the Connections editor worked because it carries its own
  `x-data`). `<body>` now declares the scope, and `tests/test_shell_alpine.py`
  guards it.
- **Menus no longer land behind other elements or off-screen.** Every action,
  account and data menu is now a popover in the top layer, positioned against
  its invoker by one shared helper (flip up near the bottom edge, clamp to the
  viewport, scroll when taller than the screen) instead of relying on CSS
  anchor positioning, which Firefox does not support. The rail also carries
  `md:z-30` so its menus are never painted under the sticky project tabs.
- **The account menu was never rendered.** No template context ever set `user`,
  so the shell's `{% if user %}` block — avatar, plan link, **sign out** — was
  skipped on every page. A context processor now exposes the authenticated
  user to full-page renders (htmx fragments skip it).

## [v1.24.0] — 2026-10-19

### Added
- **WordPress categories.** Publishing files each article under a category from
  the site's own taxonomy (exact match → token match; created when missing),
  chosen at assembly by an LLM pick, a pinned per-project default, or an
  industry fallback. Never fatal — taxonomy problems publish without one.
- **Duplicate a website's setup.** Creating a project can copy another site's
  settings, integrations, active prompts and schedules (never content or
  research), with write-access validation on the source.
- **Automation monitor** (`/schedules`): worker heartbeat/late warnings,
  per-website routines with enable/pause/delete, next-run countdowns and kind
  forecasts.
- **Website overview tab.** Each project opens on an overview (next action,
  content at each stage, schedule summary); the dashboard and website list show
  per-website progress and attention counts.

### Fixed
- Stuck articles and topics whose job record is gone now recover: the engine
  settles linked artifacts on permanent failure and a reaper resumes or parks
  orphans on every schedule poll.
- QA and metadata generation never fail an article — provider errors there only
  cost the enhancement.
- An empty length-truncated completion now escalates the token budget (doubled,
  8k floor, 64k ceiling) instead of failing unactionably.

### Changed
- Navigation speaks plain website language: Your work (Overview, Websites) and
  Behind the scenes (Activity, Automation); the jobs monitor is the Activity
  page with friendly labels.

## [v1.23.0] — 2026-10-19

### Added
- **Auto-publishing schedule.** A per-project `publish` schedule drains the ready
  queue one article per interval (oldest first, at or above the auto-publish
  score floor), then indexes it and builds its inbound links. Configure it beside
  Auto-indexing and Auto-writing on the project's Settings tab; it is inert
  unless **Auto-publish** is enabled.
- **Inbound internal link building.** After an article is published, the pages
  most related to it (from the retrieval store) each receive one contextual link
  back to it. The insertion is text-preserving — it only wraps an existing
  keyword or title occurrence, never nests an anchor, and does not use an LLM —
  and each edited page is re-indexed.
- A bulk **Reset to planned** action returns failed or cancelled topics to the
  write pool without queueing anything, and the Topics tab now links to the bulk
  actions page.

### Fixed
- Article assembly no longer stalls forever when a pending section's
  `generate_section` job has vanished (cancelled or lost with its worker): the
  article, its topic and the billing reservation now fail deterministically
  instead of sitting at "generating".
- A cancelled topic is no longer written: `cancelled` is out of the
  in-write-pipeline states, so a queued write stops instead of overriding the
  cancellation.
- Publishing waits while the article's image jobs are still queued, instead of
  racing ahead and shipping a post with no images.
- Self-replacing HTMX containers no longer wrap links: the refresh trigger is a
  hidden sibling, so the article back button, the dashboard's project links and
  the workers job-queue links navigate instead of blanking the page (inherited
  `hx-target`/`hx-select`).

### Changed
- Accepting a research opportunity queues a write job only when the project has
  no enabled write schedule; with one, the schedule owns the cadence.

## [v1.22.0] — 2026-10-18

### Added
- Starting, importing or resuming research now swaps the content region in place
  instead of reloading the whole page, keeping the sidebar and shell alive.
- The article detail, review and workspace pages share one header macro, so the
  title, status, counts and actions sit in the same place on all three.

### Changed
- The interface no longer carries a bespoke `.ezdistro-*` styling vocabulary:
  every surface uses DaisyUI primitives and Tailwind utilities inline, and
  `input.css` is reduced to the themes, base accessibility, the htmx indicator
  and two layer-order fixes.
- Inter is served as WOFF2 (352 KB) with the TTF as fallback.
- The dashboard drops its static flow strip and header action; the writing flow
  stays on the workspace/review progress strips.

### Performance
- All PocketBase clients share one warm, bounded connection pool instead of
  opening a fresh one per client; bulk creates and deletes go through
  `/api/batch` (50 per request) with a per-row fallback.
- Job claiming, heartbeat, release and retry paths re-read far less: the lease id
  returned by `acquire` is reused, the claim record is handed to the run, the
  cancel flag is memoized, and a retry is one write.
- The dashboard and `/workers` share one TTL-cached queue-count computation, the
  dashboard reads only the columns it renders, and the indexing tab merges its
  metric counts into the existing fanout wave.
- Templates compile once at boot, asset URLs are content-hashed from the newest
  css/js file, and `/static` responses carry `Cache-Control`.
- `qdrant_client` is imported lazily, removing its multi-second import from the
  first request that resolves any provider.

## [v1.21.0] — 2026-10-18

### Added
- **Free, keyless keyword harvest.** Paste seed keywords and expand them through
  the public autocomplete endpoints (Google, YouTube, Bing, DuckDuckGo, Amazon) —
  no account, key or quota — then cluster them and propose article
  opportunities. It reports no volume, competition or CPC by design; Keyword
  Planner is the documented way to fill them in.
- Export a run's keywords as CSV (**Keywords CSV**) for a Keyword Planner
  volume round trip, alongside the roadmap export.

### Changed
- Research clustering splits a cluster larger than 15 keywords at a tighter
  cosine, so a large file becomes many pages instead of a few.
- Opportunity generation runs two clusters per call with up to 40 keywords each,
  reads the imported monthly volume trend, and resolves sibling-cluster
  keywords instead of dropping them.
- The `meta` / `review` roles accept temperature, max tokens, timeout and
  retries like `outline` / `section`.
- The container entrypoint runs the web process plus a `WORKERS` pool, giving
  each slot a stable id (`worker-1…N`).

### Fixed
- A redeploy no longer leaves outdated workers behind: the container entrypoint
  gives every worker slot a stable id (`worker-1…N`), so the new process
  overwrites its own `worker_heartbeats` row instead of adding a second one to
  the Workers page, and it forwards `SIGTERM` to the pool so workers are asked
  to stop instead of being killed with their in-flight jobs still locked.
- A worker stopped mid-job hands that job straight back to the queue
  (`job.requeued`) instead of leaving it `running` until `LEASE_SECONDS`
  expires, so a deploy resumes work in seconds and its own version shows on
  `/workers` immediately.
- A research run's progress advances inside the long opportunity stage instead
  of freezing at 88%.
- Cross-batch merges persist: a candidate folded into an earlier batch's page
  now writes back what was merged and which keywords it carried, and stored
  keyword rows carry the id they were saved with.
- Opportunity generation no longer discards a keyword that belongs to a sibling
  cluster in the same batch; an exact collected keyword wins over a fuzzy match;
  and same-intent candidates ("gym crm", "best gym crm") merge into one page
  while a distinct format ("gym crm software pricing") stays its own.
- A pooled HTTP client is no longer closed while a job is still using it, and an
  empty length-truncated completion reports the model spent its token budget on
  reasoning instead of an unactionable "empty completion".

## [v1.20.0] — 2026-10-17

### Added
- Writing-flow guidance: a **Topics → Draft → Review → Publish** strip on the
  dashboard and a **Draft → Review → Publish** strip on the workspace and review
  pages, a **Continue writing** primary action on the project header, and a
  **Start here** label on the rail.
- Research now opens on the no-API path: upload a Keyword Planner export first,
  with Google Ads setup and the run form collapsed underneath.

### Changed
- Information architecture follows the writing loop: a project opens on its
  **Topics** tab and its tabs are grouped **Write → Research → Setup → System**;
  the global rail is **Workspace / Operations / Account**, the top-level
  **Failed jobs** shortcut moves behind **Jobs**, and the mobile dock is trimmed
  to four items.
- The component layer is DaisyUI-native: `input.css` now holds only the theme,
  base accessibility and the shell/rail/dock/subnav layout helpers — the
  hand-rolled button/card/input/table/badge/stat/alert/modal overrides and the
  dead `.ezdistro-bars`/`.ezdistro-rule`/tab-pill motifs are removed.

### Fixed
- The article workspace no longer repeats section status (the outline is the
  single source), shows Validation only when invalid, and collapses **Publish
  history** and **Version history** behind `<details>`.

### Documentation
- Updated `DESIGN.md`, `docs/USER-GUIDE.md` and the README to the new component
  layer and navigation.

## [v1.19.1] — 2026-10-16

### Fixed
- Polling is no longer destructive on tabbed pages: the polled containers lead
  with their swap root, so the tab section headers are replaced in place instead
  of duplicated on every tick; the job **Timeline** poll now swaps only the
  event fragment, keeping its panel wrapper.
- A portless `https://` Qdrant URL no longer dials the REST default port 6333:
  the client pins 443/80 by scheme, so reverse-proxied Qdrant URLs connect
  instead of timing out while the health ping reports healthy.
- The billing pages use the app's standard panel spacing.

### Changed
- `PB_URL` now defaults to `http://127.0.0.1:8090` (and the commented
  `QDRANT_URL` example to the code's local fallback) instead of hardcoding the
  maintainer's hosted hosts; deployments keep overriding them from `.env`.

### Testing
- The test suite forces billing off by default, so a local `BILLING_ENABLED=true`
  no longer changes test behaviour.

## [v1.19.0] — 2026-10-16

### Added
- **Billing & payments.** Optional per-user metering of article generation: a free
  allowance first, then purchased credits. Credit packs are paid in crypto through
  **PayRam**; billing is off by default (`BILLING_ENABLED=false`).
- Five PocketBase collections (`billing_products`, `billing_invoices`,
  `billing_payment_events`, `billing_usage`, `credit_transactions`) plus an
  append-only credit ledger, seeded with three default credit packs.
- A **Billing** page (balance, credit packs, payment history, invoice detail) and
  a public, signature-verified PayRam webhook (`POST /webhooks/payram`).
- `money_cents` / `money_usd` template filters and billing status badges.

### Changed
- The `write_article` pipeline reserves a generation when queued and releases it on
  failure/cancel; queuing a topic is blocked with a paywall message when a user has
  neither free allowance nor credits (scheduled jobs are billed to the project owner).

### Documentation
- Added [`docs/BILLING.md`](docs/BILLING.md); refreshed the schema/architecture
  collection counts to 38.

## [v1.18.0] — 2026-10-13

### Added
- Filter **Failed jobs** by project, stage and reason.
- Connections editor: choosing a category resets the provider/model/base URL to
  that category's defaults, and **Test** refreshes the row's health badge
  out-of-band.

### Changed
- Redesigned the shell and project navigation: grouped sidebar, a grouped vertical
  project rail (horizontal strip on small screens), a tighter mobile dock, compact
  tab section headers, collapsible settings groups, and a one-prompt-at-a-time
  editor.
- Projects no longer carry `language`, `timezone` or `description`: market and
  locale live in project settings (`targetLocale`/`targetCountry`, default `US` /
  `en-US`) and the writing language derives from the locale. Existing databases
  are migrated with `python -m app.scripts.drop_legacy_project_fields`.
- The **Events** feed retries a transient PocketBase read and degrades to an inline,
  retryable panel instead of a dead-end error page.
- Adopted the Apache-2.0 license and corrected package metadata.

### Fixed
- The **Jobs** monitor keeps the selected filter values when a filter is applied.
- The service worker never caches a degraded/error page; error pages send
  `Cache-Control: no-store`.
- The Events page template (`app/templates/pages/logs/feed.html`) is tracked again
  — a broad `logs/` `.gitignore` rule had excluded it from the repository.
- WordPress sync fetches pending posts in bounded parallel batches.

### Performance
- The worker's job poll loop backs off while idle (up to 5× the interval).
- Static assets are cache-busted with the app version.

## [v1.17.1] — 2026-10-05

### Fixed
- Analyse the typed landing-page URL, stop caching the status poll, and round the
  brand tile with the box radius.

## [v1.17.0] — 2026-10-04

### Added
- Analyse the landing page into a stored product profile, and register the
  corresponding job type.
- Emit Gutenberg blocks when publishing to WordPress; resume a failed article from
  its last failed step.
- Pick integration providers from the Connections tab.
- Adopt the EzDistro brand asset kit.

### Changed
- Make the content pipeline English-only.
- Overlap read-only PocketBase reads; open the worker's job loop to the new
  landing-page job.

### Fixed
- Preserve system field patterns when bootstrapping the `users` collection.
- Match duplicate topic titles case-insensitively and filter log levels by their
  event types.
- Scope tab polling, serve `docs/`, and harden actions.

### Documentation
- Brought the whole `docs/` set up to date for the SEO research engine: 33
  collections, 16 job types, 25 prompt types, the research/WordPress-sync
  pipelines, Google Ads + SERP providers, and the corrected research-cap defaults.
- Added `CONTRIBUTING.md`, `CHANGELOG.md` and `SECURITY.md`.

## [v1.16.0] — 2026-10-03

### Added
- Bulk actions on many clusters/opportunities; filters on every research tab.
- Plain-language surfacing of PocketBase validation errors.

### Changed
- Research pipeline scales, reports progress and tolerates partial failure;
  repository reads scale and bulk writes are idempotent.

## [v1.15.1] — 2026-10-03

### Fixed
- Deterministic opportunity ideas when no meta LLM is configured.
- Chunk OR-filters by character budget; read-only probes are non-fatal.

## [v1.15.0] — 2026-10-02

### Added
- Import a Google Keyword Planner CSV/XLSX file from the Research tab and run
  the pipeline from it (stdlib-only parser, no Google Ads API access required).

## [v1.14.6] — 2026-10-02

### Fixed
- Actionable Google Ads auth failures; keep customers whose metadata probe is
  denied; normalise the connection to a list for the tab; read the OAuth state
  with its real keys; land the OAuth outcome on a valid URL; serve the OAuth
  callback on the `/auth` path.

### Changed
- Connections: fetch model options from a saved connection; default the theme to
  the system preference; align `.form-control` with daisyUI 5.
- Bootstrap unions new select values into live PocketBase collections.

## [v1.13.0] — 2026-10-01

### Added
- Per-project Google Ads OAuth client editor and setup flow.

### Changed
- UI polish: 8px radius sweep, grouped project forms, formatted raw counts,
  removal of the last Persian/RTL remnants.

## [v1.12.0] — 2026-10-01

### Fixed
- PocketBase import mirror is generated from the collections; full-list query
  params pass as keyword args.

## [v1.11.0] — 2026-10-01

### Added
- SEO research engine: research collections + WordPress-mirror fields, Google Ads
  and SERP provider adapters, keyword/competitor/cluster/SERP collection,
  opportunity engine with handoff to the writer, WordPress sync, the research
  workspace, and background `research_run`/`wordpress_sync` jobs.

## [v1.10.1] — 2026-09-29

### Fixed
- Anchor the mobile header menus to the bar and clamp overflow.

## [v1.10.0] — 2026-09-29

### Added
- EzDistro brand mark; aligned dark palette.

### Fixed
- Allow-list the events level filter and guard the logs page.

## [v1.9.0] — 2026-09-29

### Changed
- **Breaking:** removed the gettext layer; the interface is English-only.
- Rewrote `.env.example` around the production deployment.
- Locked PocketBase collections with `null` rules (not empty strings).

## [v1.8.0] — 2026-09-29

### Added
- Multilingual engine: research / metadata / QA / repair writing stages, seeded
  multilingual prompt defaults, per-project locale/brand settings, and a
  one-container web+worker deployment.

## [v1.7.0] — 2026-09-29

### Added
- The Atlas theme and streamlined navigation; mobile content workflows.

### Fixed
- Bound PocketBase client calls with an explicit timeout; prevent duplicate
  send-back submissions.

## [v1.5.0] — 2026-09-27

### Added
- Signal design system; English as default interface language.

### Changed
- Rebranded Seoz → EzDistro; default PocketBase URL now `ezdistro.space`.

## [v1.4.0] — 2026-09-25

### Added
- Team-features PRD (draft, unimplemented — kept outside the repository).

### Security
- Split session validation from superuser data access; locked PocketBase API
  rules to superuser-only.

## [v1.3.0] — 2026-08-31

### Added
- Image pipeline: image-generation providers (`gemini` / `bfl` FLUX /
  `openai_compat`), image plan domain + schema, image job handlers with
  optimization and publish integration, workspace images pane, project Images
  settings tab with a one-click generation test, and automatic planning after
  article generation.

## [v1.2.0] — 2026-08-30

### Added
- i18n locale flags and popover switchers (later superseded by the English-only
  decision in v1.9.0).

### Fixed
- Service worker serves static assets network-first.

## [v1.1.1] — 2026-08-30

### Changed
- Performance: lazy-import Qdrant, cache `ProjectConfig`, carry the active prompt
  version through `resolve_all`, reuse the bleach Cleaner.

### Fixed
- Persist `autoPublish` settings; make bootstrap idempotent.

## [v1.1.0] — 2026-08-29

### Added
- Worker liveness (`worker_heartbeats`) + operational workers dashboard.
- Scheduler heartbeat and isolated schedule firing; systemd units + install
  targets; deterministic SEO enforcement and auto-publish.

## [v1.0.1] — 2026-08-28

### Added
- Bulk/CSV topic import with editorial week/url fields; instant reindex of live
  WordPress posts after publishing.

### Changed
- Migrated collection definitions to the PocketBase 0.23 field shape; docs became
  tracked (un-ignored).

## [v1.0.0] — 2026-08-22

### Added
- First tagged release: project workspace with interactive tabs, editable
  connections, job engine, writer/indexer pipelines, publishing with orphan
  recovery, and Garden light/dark themes (Persian toasts, later removed).

[v1.16.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.16.0
[v1.15.1]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.15.1
[v1.15.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.15.0
[v1.14.6]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.14.6
[v1.13.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.13.0
[v1.12.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.12.0
[v1.11.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.11.0
[v1.10.1]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.10.1
[v1.10.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.10.0
[v1.9.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.9.0
[v1.8.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.8.0
[v1.7.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.7.0
[v1.5.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.5.0
[v1.4.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.4.0
[v1.3.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.3.0
[v1.2.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.2.0
[v1.1.1]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.1.1
[v1.1.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.1.0
[v1.0.1]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.0.1
[v1.0.0]: https://github.com/Rastin-Amani/EzDistro/releases/tag/v1.0.0
