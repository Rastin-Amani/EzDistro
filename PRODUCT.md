# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primary: indie hacker / solo developer running SEO + AIO + GEO for their own sites with AI automation; secondary: small SEO team (manager + human operators) running many sites/projects in parallel. English-only interface. Operators live in the pipeline daily: topics → outline → sections → images → publish → index health.

## Product Purpose

EzDistro automates SEO content operations end-to-end: Research (free autocomplete harvest, Google Ads Keyword Planner data or keyword-file import → WordPress mirror → competitor crawl → clusters → gaps → scored opportunities), Indexer (fetch WordPress posts → chunk → embed → Qdrant), Writer (topics → retrieved context → validated LLM outline → per-section generation → sanitized HTML → publish back to WordPress, draft or live, idempotent) and Link building (older published pages get one contextual inbound link to each new article). Landing-page analysis turns the brand's own page into the product context every prompt reads. Facts first, AI second: the research engine never invents volume, CPC, competition or rankings. Success = a solo operator ships publish-ready, indexed articles across many projects with minimal clicks, and sees pipeline + provider health at a glance.

## Positioning

Modular monolith with no Redis/Celery/n8n: FastAPI backend, a Svelte 5 runes SPA in `frontend/` built to `app/static/ui/` and served by `app/spa.py` over a JSON bridge (`/api/ui/page`, `/api/ui/action`), with the legacy Jinja2/HTMX templates retained for partial routes, fallbacks and tests. UI primitives are shadcn-svelte on bits-ui with Tailwind v4, Lucide icons, and self-hosted Geist Variable + Geist Mono. PocketBase is the source of truth (46 collections: 21 core, 13 SEO-research, 3 Search Console, 6 optional billing, 2 distribution, 1 Parasite page inventory); Qdrant holds vectors; LLM/embedding/rerank/image/SERP/keyword-source providers are table-driven; a standalone asyncio worker claims leases atomically. Everything (WP config, prompts, SEO rules, schedules, concurrency, research targeting) is per-project and UI-editable. The Google Ads OAuth client is configured per project on the Connections tab (env is a fallback). Billing is optional and off by default; self-hosted deployments with their own provider keys are unmetered. Sign-in is OAuth-only (Google + GitHub via PocketBase).

## Operating Context

Daily loop: add a website → **Website setup** / **Connections** (WP, LLM, embedding, Qdrant, reranker credentials, Fernet-encrypted) / **Writing rules** → **Content plan** (bulk manage, **Write**) → article workspace (3-pane at ≥1280px: sticky outline / writing desk with readable prose and edit toggle / context rail with title & meta, checks, facts, internal links, publish history) → review gate (**Checks** + **Editorial QA** → **Publish to WordPress**) → **Activity** monitoring → **Automation** routines + **Site health** re-index. Long-running work lives in job handlers; the web process only creates/monitors jobs. Svelte SPA routes fetch envelopes from `/api/ui/page` and post mutations to `/api/ui/action`; Jinja/HTMX mutations remain gated by `require_hx`. Dates format through `$lib/format` / `loc_*`. The UI is English-only with light, dark and system themes.

## Capabilities and Constraints

Must preserve: every SPA route and legacy HTMX partial/action, the English-only UI, light/dark themes, PWA shell, desktop sidebar + mobile sheet + 4-item mobile dock (Overview, Websites, Activity, Automation), project tabs (underline strip; hidden specialist tabs stay reachable by URL), article workspace 3-pane, review gate, toasts/confirm dialogs, OAuth-only auth. No new dependencies without need. DESIGN.md is the binding visual direction: flat paper-and-ink editorial operations ledger, rationed electric blue, mono uppercase pins, 8px radii, flat hairline sheets (no gradients, glows, card shadows, decorative pulses), and all functional text ≥12px with AA contrast. Mobile layouts stack cleanly at 390px with no horizontal overflow.

## Brand Commitments

Name: EzDistro Platform. Incumbent logo mark: flat electric-blue block with the white symbol. Pinned system: white paper canvas, carbon ink (#111113), electric blue #0000ff rationed to brand mark, primary action, links, focus and live data nodes; wireframe green #047857 (AA on tinted fills) with status color living in 6px dots; mono uppercase labels ≥12px with wide tracking; 8px radii; flat hairline sheets with no shadows/gradients/glows; only floating layers (dock, menus, modals, sheets, toasts) lift with `--shadow-pop`; dark theme mirrors the rationing on ink ground.

## Evidence on Hand

Live codebase (FastAPI + Svelte 5/shadcn-svelte on bits-ui/Tailwind v4/Geist/Lucide, Jinja2/HTMX partials retained), docs/ARCHITECTURE.md + docs/SCHEMA.md, DESIGN.md tokens, real pipeline data via PocketBase (no synthetic marketing claims, traffic or ranking claims allowed in UI).

## Product Principles

1. Pipeline legibility beats decoration: state, progress, and next action always visible in seconds.
2. One operator, many projects: every surface scales from 1 to N projects without new chrome.
3. Trust through honesty: encrypted secrets masked, idempotent publishes, cancellable jobs, real timestamps.
4. Mobile-first: thumb-zone actions, safe-area aware, tabular numerals, Gregorian dates.
5. Flat paper craft: hierarchy from type scale + hairlines + spacing; one elevation (the mobile dock), no gradients.

## Accessibility & Inclusion

Keyboard focus visible, English-only interface (LTR; content language is per project), reduced-motion respected (single orchestrated entrance), touch targets ≥32px buttons / 44px fields, contrast ≥4.5:1 body.
