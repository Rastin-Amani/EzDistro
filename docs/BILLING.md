# Billing, plans & managed AI (optional)

```text
Documentation status:  Verified against app/services/billing.py, app/api/billing.py,
                       app/providers/payments/gumroad.py, bootstrap schema (v1.31.3)
Last verified:         2026-11-22
```

Billing is **optional and off by default** (`BILLING_ENABLED=false`): a
self-hosted deployment runs with every feature and no paywall, and a project with
its own provider keys is never metered. Billing only turns on when **both**
`BILLING_ENABLED=true` and Gumroad are configured (`GUMROAD_ACCESS_TOKEN` +
`GUMROAD_WEBHOOK_SECRET`). A half-configured deployment stays unmetered instead of
paywalling users it cannot sell to.

When enabled, the app sells prepaid plan periods and managed-AI credits through
**Gumroad**. `make bootstrap` seeds an example catalog into `billing_products`;
those rows are yours to re-price, rename or deactivate in the PocketBase admin, and
a re-bootstrap never overwrites existing rows. The seeded example prices are
**$49/30 days** (`cloud`), **$99/30 days + 30 credits** (`cloud_ai`) and
**$299 one-time** (`setup`); they are defaults, not a published price list.

Gumroad hosts checkout and collects the money. This app never sees card data, never
creates a payment session, and never accepts a client-supplied amount.

## What is metered (and what is not)

| Project setup | Article generation |
|---|---|
| Has an enabled **LLM integration** (BYO keys) | **Unmetered** — the user pays their provider directly. No usage row, no paywall. |
| No LLM integration (**managed AI**) | A managed-AI credit is reserved per article (1 by default). |

The only paid counter is managed AI. There is **no feature gating**: plans change
nothing in the app except the recorded entitlement. Projects are unlimited on every
plan, and no code checks `plan_active` for authorization.

### Known limitation: managed-AI execution is not wired

The provider registry builds an LLM **only from a project's `llm` integration**;
there is no platform-level LLM key. So a project with no LLM connection:

- is classified as managed-AI and consumes credits, and
- **cannot generate an article** — the registry raises "no active llm integration".

The two paths are mutually exclusive today. Treat credits and the `cloud_ai` catalog
row as recorded entitlements until an operator-facing platform model exists. In
practice every project should have its own LLM connection (unmetered), and
`BILLING_ENABLED` should stay `false` unless you are selling hosting/setup rather
than metered AI.

## Plans, renewals and subscriptions

A plan grants a **prepaid period** (`planDays`, e.g. 30 days). Two shapes work:

- **One-time Gumroad product** — the user buys again to renew. A new period extends
  the expiry while the current entitlement is unexpired; after expiry it starts at
  `now`.
- **Gumroad membership (recurring)** — Gumroad charges on its schedule and sends a
  `sale` ping for each renewal (`is_recurring_charge=true`). The app records each
  renewal as its own paid invoice, grants that invoice's credits, and extends the
  entitlement. Renewals are idempotent by Gumroad sale id.

Nothing flips an entitlement to `expired` on a timer: `EntitlementRepo.current()`
filters on `expiresAt`, so expiry is effective without a status write.

Cancellation is **not** revocation. A `cancellation` ping records
`metadata.cancelAtPeriodEnd=true` on the invoice and entitlement and leaves access
active until the paid period ends. `subscription_ended` ends it immediately.
`subscription_restarted` restores access (and the previous expiry when it is still in
the future). `subscription_updated` is recorded for audit but does not re-price the
plan.

Products are rows in `billing_products` with `type` `plan`, `credit_pack` or
`service`, `priceCents`, `planDays`, `credits`, plus the Gumroad mapping
`gumroadProductId` and `gumroadPermalink`. The seeded `cloud_ai` copy says "~30
managed-AI articles per month"; on a membership, each renewal grants 30 again, on a
one-time product it is a single grant. No `credit_pack` row is seeded — add one in
the admin if you sell top-ups. Legacy `starter`/`growth`/`scale` credit packs are
retired (set inactive) by the bootstrap, never deleted, so old invoices still
resolve.

## Checkout

The only checkout entry point is the authenticated HTMX route:

| Route | Purpose |
| --- | --- |
| `POST /billing/checkout` | Validates the product in the local catalog, creates a `pending` invoice, stores a high-entropy `correlationToken`, and returns `HX-Redirect` to the Gumroad product URL. |
| `GET /billing/checkout/return?invoice=…` | Landing page after checkout. Reconciles the invoice against Gumroad; never grants from the query string. Without `invoice=` (Gumroad's own return link cannot carry it) it settles the newest open invoice of the signed-in user. |
| `POST /billing/invoices/{id}/check` | **Check status** button. Re-reads the sale from Gumroad and fulfils if paid (idempotent). |
| `POST /api/webhooks/gumroad?secret=…` (alias `/api/gumroad/webhook`) | Gumroad ping endpoint. Authenticated, deduped, and verified against the API before granting. |

The redirect URL is built as:

```text
https://gumroad.com/l/{gumroadPermalink}?wanted=true
  &reference={correlationToken}
  &{GUMROAD_CHECKOUT_REFERENCE_FIELD}={correlationToken}
  &email={user email}
```

`wanted=true` opens Gumroad's checkout directly. The reference travels two ways:

1. as a URL parameter (`reference=…`), which Gumroad echoes back in the sale's
   `url_params`, and
2. as the product's custom checkout field named
   `GUMROAD_CHECKOUT_REFERENCE_FIELD` (default `Application Checkout Reference`).

Either one is enough to attribute the sale. Configure the custom field as **optional**
(not required) so a prefill failure cannot block the purchase; the URL parameter is
the fallback. The app never trusts the amount from the browser — `create_checkout`
only accepts a `product_code`, and the price/credits/plan days come from
`billing_products`.

A 24-hour `expiresAt` bounds the local pending window. It does **not** invalidate the
Gumroad link: a verified sale that arrives later still fulfils.

## Webhook and fulfilment

Gumroad posts `application/x-www-form-urlencoded` pings with bracketed keys
(`custom_fields[Name]`, `url_params[key]`). The app accepts JSON too, defensively.

### Authentication

Gumroad's **API resource subscriptions are unsigned**. The registered `post_url`
therefore carries a local secret:

```text
https://<your-host>/api/webhooks/gumroad?secret=<GUMROAD_WEBHOOK_SECRET>
```

It is compared in constant time. If you instead configure Gumroad's *Settings →
Advanced → Ping* endpoint with **Sign pings** enabled, Gumroad sends
`X-Gumroad-Signature: t=<unix>,v1=<HMAC-SHA256(secret, "<t>.<body>")>`; the app
verifies that header (including a 5-minute freshness window) and does not need the
query secret. The same `GUMROAD_WEBHOOK_SECRET` is used for both modes. An unset
secret rejects every ping.

### Verification before money

A ping is a claim, never proof. For `sale`, `refund`, `dispute` and `dispute_won`
the service re-reads the sale with `GET /v2/sales/{sale_id}` and checks:

- the sale exists and belongs to this Gumroad account;
- `product_id` matches the invoice product's `gumroadProductId` (when set);
- the paid amount covers the invoice total (a known shortfall never fulfils);
- the sale is not a test ping (`test=true` is acknowledged and ignored).

Only then does the ledger run. Credits are idempotent per invoice
(`invoice:<id>:credits`), entitlements are unique per invoice, and the event key is
unique in `billing_payment_events`. Replays are no-ops.

If Gumroad's API is unavailable, the webhook returns **503** so Gumroad retries.
Malformed or unknown payloads return **400**. An unknown reference is stored with
`processed=true` and `error="unknown provider reference"` and returns **200** (Gumroad
cannot fix it by retrying).

### Event kinds

| `resource_name` | Handler |
| --- | --- |
| `sale` | Verify the sale; fulfil the invoice or record a renewal. |
| `refund` | Re-read the sale. Full refund → invoice `refunded`, entitlement revoked, credits reversed. Partial refund → `needs_review`, access kept. |
| `dispute` | Invoice `needs_review`, entitlement suspended. |
| `dispute_won` | Invoice back to `paid`, entitlement restored to its previous expiry (or `now + planDays`). |
| `cancellation` | `cancelAtPeriodEnd=true`; access kept until the period ends. |
| `subscription_ended` | Entitlement revoked immediately. |
| `subscription_restarted` | Entitlement reactivated; previous expiry restored when still future. |
| `subscription_updated` | Recorded in invoice metadata; no re-pricing. |

A dispute suspends access; a won dispute restores it. A refund revokes access and
appends a negative `adjustment` for the invoice's credits. If those credits were
already spent, the balance can go negative and blocks further managed-AI use until
the account is topped up — this is deliberate debt accounting, not data loss.

## PocketBase schema

Six collections are added by `make bootstrap` (source of truth:
`app/scripts/bootstrap_pb.py`):

| Collection | Purpose |
| --- | --- |
| `billing_products` | Plans, managed-AI top-ups and one-time services, plus the Gumroad product id/permalink. |
| `billing_entitlements` | Prepaid plan periods per user (one per paid invoice). |
| `billing_invoices` | One per checkout or renewal; snapshots the purchased terms and stores `correlationToken`, `providerReference` (sale id) and `gumroadSubscriptionId`. |
| `billing_payment_events` | Verified webhook notifications (dedup key unique). |
| `billing_usage` | Managed-AI generation attempts only. |
| `credit_transactions` | **Append-only** managed-AI credit ledger. |

All are bootstrapped **locked** (superuser-only API rules), like the rest of the
schema: the app reads/writes through the superuser client and authorization lives in
`app/api/` + `app/services/billing.py`.

### Existing users

No historical usage is fabricated. Every user starts with no plan and no managed-AI
credits; BYO projects keep working unmetered immediately. Legacy `billing_usage` rows
with `source=free` remain as history — an existing non-released usage row for the same
`operationKey` is returned as the reservation, so a legacy row can still let that one
operation through without a balance check.

## Configuration

Set these in the environment (see `.env.example`); never commit secrets.

| Variable | Required | Meaning |
| --- | --- | --- |
| `BILLING_ENABLED` | to turn on | `true`/`false` (default `false`). Gates metering and checkout. |
| `GUMROAD_ACCESS_TOKEN` | for checkout | Seller API token (Gumroad → Settings → Advanced → Applications). Server-side only. |
| `GUMROAD_WEBHOOK_SECRET` | for checkout | Shared secret in the webhook URL (and the ping-signing secret if enabled). Generate with `openssl rand -hex 32`. |
| `BILLING_PROVIDER` | no | `gumroad` (default). |
| `BILLING_CURRENCY` | no | Fallback label when a product row has no `currency` (default `USD`). |
| `BILLING_ARTICLE_COST` | no | Managed-AI credits per article (default 1). |
| `BILLING_CHECKOUT_COOLDOWN_SECONDS` | no | Reuse a just-created open invoice instead of stacking duplicates (default 5). |
| `GUMROAD_CHECKOUT_BASE_URL` | no | Product page base (default `https://gumroad.com/l`). |
| `GUMROAD_CHECKOUT_REFERENCE_FIELD` | no | Custom checkout field name (default `Application Checkout Reference`). |
| `GUMROAD_TIMEOUT_SECONDS` | no | Gumroad API timeout (default 20). |

Overpayment has one policy: record the excess on the invoice and grant **only** the
invoice's snapshot terms — the surplus is never converted into extra credits.

## Gumroad dashboard setup (manual)

Do these once per environment. Steps marked **required** block checkout.

1. **Create the products in Gumroad** (required). One per `billing_products` row you
   sell. Set the price to match `priceCents`; use a membership for recurring plans
   and a one-time product for `service`/`credit_pack`.
2. **Copy each product's id and permalink** (required). The id is the obfuscated
   `product_id` Gumroad sends in pings and returns from the API; the permalink is the
   slug after `https://gumroad.com/l/`. Put them in the PocketBase admin on
   `billing_products.gumroadProductId` / `gumroadPermalink`. A row without both is
   disabled in the UI.
3. **Create an API application** (required). *Settings → Advanced → Applications*,
   create an application with the `view_sales` scope, and copy the access token into
   `GUMROAD_ACCESS_TOKEN`. Treat it as a password: it can read every sale.
4. **Generate the webhook secret** (required):
   `openssl rand -hex 32` → `GUMROAD_WEBHOOK_SECRET`.
5. **Register resource subscriptions** (required). Repeat for each resource:
   `sale`, `refund`, `dispute`, `dispute_won`, `cancellation`,
   `subscription_ended`, `subscription_restarted`, `subscription_updated`:

   ```bash
   curl -X PUT https://api.gumroad.com/v2/resource_subscriptions \
     -H "Authorization: Bearer $GUMROAD_ACCESS_TOKEN" \
     --data-urlencode "resource_name=sale" \
     --data-urlencode "post_url=https://<your-host>/api/webhooks/gumroad?secret=$GUMROAD_WEBHOOK_SECRET"
   ```

   The host must be publicly reachable over HTTPS; Gumroad validates the URL, so
   `localhost` will not work (use a tunnel for development).
6. **Add the checkout custom field** (recommended). On each product, add a custom
   field named exactly `Application Checkout Reference` (or whatever you put in
   `GUMROAD_CHECKOUT_REFERENCE_FIELD`). Leave it **optional**. This is a second
   correlation path; `reference` in the URL is the first.
7. **Link buyers back** (Gumroad has no automatic post-purchase redirect: the
   historical `custom_delivery_url` is deprecated upstream and always `nil`). Put a
   link to `https://<your-host>/billing/checkout/return` in each product's **Content**
   tab and set the receipt **Button text** (API: `custom_view_content_button_text`) to
   e.g. `Open EzDistro`; the receipt page then hands the buyer back in one click. The
   ping still activates the plan without the buyer doing anything.
8. **Send a test ping** (recommended). Gumroad's test event has `test=true`; the app
   acknowledges it and grants nothing. Then make one real low-price purchase and
   confirm the invoice becomes `paid`.
9. **Optional: sign pings.** If you use the *Settings → Advanced → Ping* endpoint
   instead of API resource subscriptions, enable **Sign pings** and set
   `GUMROAD_WEBHOOK_SECRET` to the displayed signing secret. The app then verifies
   `X-Gumroad-Signature` and does not need `?secret=`.

## Local development

```bash
make bootstrap          # creates billing collections + plan catalog
BILLING_ENABLED=true GUMROAD_ACCESS_TOKEN=... GUMROAD_WEBHOOK_SECRET=... make web
```

Tests use in-memory fakes and never touch Gumroad:

```bash
.venv/bin/pytest tests/test_billing.py tests/test_gumroad.py -q
```

## Operations

- **Investigate a pending payment** — open the user's `/billing` page → the invoice
  card, or the PocketBase `billing_invoices` / `billing_payment_events` rows. The
  invoice's `status` and `error` fields show what happened.
- **Retry reconciliation** — the invoice card's **Check status** button calls
  `POST /billing/invoices/{id}/check`, which re-reads the sale from Gumroad and
  fulfils if paid. Safe to repeat (idempotent).
- **Recover a delayed webhook** — use **Check status**. With a sale id it re-reads
  that sale; without one it searches the newest page of the product's sales for the
  invoice's `correlationToken` (in `url_params.reference` or the custom field) and
  fulfils on a match. Nothing requires the browser to stay open.
- **Confirm fulfilment** — a plan invoice has `status=paid`, `fulfilledAt` set, a
  `billing_entitlements` row, and (for Cloud + Managed AI) a `credit_transactions`
  row with `idempotencyKey = invoice:<id>:credits`.
- **Extend a plan manually** — create the entitlement row, or let the user buy
  another period; renewals stack from the current expiry while it is unexpired.
- **Grant managed-AI credits** — append a `grant` row to `credit_transactions` with a
  unique `idempotencyKey` (never edit history).
- **Refunds** — issue the refund in Gumroad. The `refund` ping revokes access and
  reverses credits automatically; a partial refund is flagged `needs_review` for a
  human decision.
- **Rotate the API token** — create a new Gumroad application token, update
  `GUMROAD_ACCESS_TOKEN`, restart the web process, then send a test ping. Existing
  invoices are unaffected.
- **After an outage** — invoices left `pending`/`awaiting_payment` can be reconciled
  from the UI; no data is lost.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| "Payment provider not configured" | `GUMROAD_ACCESS_TOKEN` or `GUMROAD_WEBHOOK_SECRET` unset; restart the web process after setting them. |
| "That plan is not linked to a Gumroad product yet" | Fill `gumroadProductId` and `gumroadPermalink` on the product row. |
| No plan buttons at all | No active `billing_products` (the page shows the empty state). |
| "Billing is disabled." after clicking | `BILLING_ENABLED=false` while Gumroad is configured — the buttons render but the service refuses. |
| Webhook returns 401 | Missing/wrong `?secret=` (or a bad/stale `X-Gumroad-Signature`); compare `GUMROAD_WEBHOOK_SECRET` with the registered URL. |
| Webhook returns 400 | Malformed body / unknown `resource_name` / missing `sale_id`/`subscription_id` — inspect the delivery. |
| Webhook returns 503 | Gumroad API unreachable during the authoritative re-read; Gumroad retries. |
| Webhook for an unknown reference | Stored with `processed=true` and `error="unknown provider reference"`, returns 200 — usually a sale made outside our checkout. |
| Paid but no plan | Check the invoice; press **Check status**. Look for a `billing_payment_events` row with an `error`, or an invoice in `needs_review` (wrong product/amount, partial refund). |
| Paid but *nothing* exists on Gumroad | The seller bought their own product: Gumroad says "This will be a test purchase as you are the creator…", charges nothing, creates no sale and sends no ping — so the invoice stays `awaiting_payment` forever. Test from a second Gumroad account. |
| Discounted purchase stuck | The paid amount no longer covers the catalog price; the invoice is `needs_review`. Do not use discount codes on these products, or adjust the catalog price. |
| "managed-AI allowance is used up" | Expected: that project has no LLM integration. Buy credits **and** add keys on Connections — credits alone cannot generate. |
| BYO project still charged | It has no enabled `llm` integration — add one; BYO is detected from an enabled `integrations` row in category `llm`. |
| PocketBase permission errors | Re-run `make bootstrap` (collections must be locked/superuser-only). |

## Limitations and unverified behaviour

- **No live payment was made while implementing this.** The adapter was verified
  against Gumroad's public v2 API reference and its open-source server; every test
  uses fakes. Run one real low-price purchase per product before launch.
- **API resource subscriptions are unsigned.** The URL secret is the credential;
  rotate it and re-register the subscriptions if it leaks. Enabling Gumroad ping
  signing (Settings → Advanced → Ping) is stronger but applies to that endpoint, not
  to API resource subscriptions.
- **No arbitrary amounts.** Gumroad has no create-charge/session API and no API price
  creation. Only catalog products can be sold; `POST /api/checkout` and the old
  self-hosted checkout page were removed.
- **Direct product-page purchases are not auto-attributed.** A buyer who finds the
  Gumroad product page without our `reference` parameter pays, but the app records
  the event as unknown. Use the checkout button, or reconcile manually.
- **Prices must match exactly.** A discount code or a changed Gumroad price makes the
  verified amount differ from the catalog and parks the invoice in `needs_review`.
- **Partial refunds are not prorated.** They are flagged for review; only a full
  refund automatically revokes access and reverses credits.
- **Plan changes are not re-priced.** `subscription_updated` is recorded; changing
  the entitlement's terms is an operator decision.
- **A dispute suspends access** until `dispute_won`; that policy is a product choice,
  not a Gumroad requirement.
- **Renewals need a Gumroad membership product.** A one-time product requires the
  buyer to check out again.
