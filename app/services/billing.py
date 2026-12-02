"""Billing service — plans + managed-AI metering.

Model:

* Self-hosted / BYO provider keys → **unmetered**. The user pays their provider
  directly, so article generation costs nothing here.
* Managed AI (a project with no enabled LLM integration) → metered against
  purchased **managed-AI credits**, granted by a plan's credit allowance or a
  top-up pack. Over the counter → add your own keys or buy more.
* **Plans** are prepaid hosting periods. Gumroad hosts checkout; a verified sale
  (webhook + server-to-server API lookup) is the only thing that grants access,
  and a subscription renewal extends from the current expiry.
* No feature gating: every capability is available on every plan.

Money and credits stay separate: invoices carry integer minor-unit prices;
managed-AI credits are integer units; the ledger is append-only.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import hmac
import secrets
import threading
import time
from typing import Any

from structlog import get_logger

from app.config import settings
from app.providers.payments.base import (
    EVENT_CANCELLATION,
    EVENT_DISPUTE,
    EVENT_DISPUTE_WON,
    EVENT_REFUND,
    EVENT_SALE,
    EVENT_SUBSCRIPTION_ENDED,
    EVENT_SUBSCRIPTION_RESTARTED,
    EVENT_SUBSCRIPTION_UPDATED,
    PAID_STATUSES,
    STATUS_AWAITING,
    STATUS_DISPUTED,
    STATUS_FAILED,
    STATUS_PAID,
    STATUS_PARTIALLY_PAID,
    STATUS_REFUNDED,
    BillingConfigError,
    PaymentProviderError,
    ProviderEvent,
    ProviderSale,
    get_payment_provider,
)
from app.repositories.billing import (
    BillingProductRepo,
    CreditRepo,
    EntitlementRepo,
    InvoiceRepo,
    PaymentEventRepo,
    UsageRepo,
)
from app.repositories.integrations import IntegrationRepo
from app.repositories.jobs import now_utc, pb_dt
from app.repositories.members import MemberRepo

logger = get_logger(__name__)

UNIT = "article"
_CREDIT = "credit"

# Billing is per-user. When billing is disabled there is no metering at all, and
# BYO projects are never metered even when billing is on.
LOCAL_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class BillingError(ValueError):
    """A user-facing billing problem (allowance exhausted, bad product, …)."""


class WebhookVerificationError(Exception):
    """The provider webhook could not be authenticated — reject the request."""


class CheckoutNotFound(LookupError):
    """No local invoice exists for that provider reference."""


# How long a locally created checkout link is considered open. Gumroad product
# links themselves do not expire; this only bounds our pending-invoice window.
CHECKOUT_WINDOW = dt.timedelta(hours=24)

# Gumroad's opt-in ping signature is HMAC-SHA256("<timestamp>.<body>"); reject
# anything older/newer than this to blunt replay attacks.
_SIGNATURE_TOLERANCE_SECONDS = 300


def _user_lock(user_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = LOCAL_LOCKS.get(user_id)
        if lock is None:
            lock = threading.Lock()
            LOCAL_LOCKS[user_id] = lock
        return lock


def clear_billing_locks() -> None:
    """Test/rotation helper — drop cached per-user locks."""
    with _LOCKS_GUARD:
        LOCAL_LOCKS.clear()


def _attempt(usage: dict[str, Any]) -> int:
    """Which reservation attempt this usage row is on (1 for the first).

    A retried job reuses the same ``operationKey`` after a release, so each
    attempt needs its own ledger idempotency keys — otherwise the second debit
    collapses into the first one and the retry is free.
    """
    metadata = usage.get("metadata") or {}
    try:
        return max(1, int(metadata.get("attempt") or 1))
    except (TypeError, ValueError):
        return 1


def _ledger_key(prefix: str, usage_id: str, attempt: int) -> str:
    return f"{prefix}:{usage_id}" if attempt <= 1 else f"{prefix}:{usage_id}:{attempt}"


def _parse_pb_dt(value: Any) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.strptime(str(value)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.UTC)
    except (TypeError, ValueError):
        return None


def owner_id_for_project(pb: Any, project_id: str) -> str:
    """Billing attribution for system-triggered jobs: the project owner."""
    if not project_id:
        return ""
    members = MemberRepo(pb).list_for_project(project_id)
    owners = [m for m in members if str(m.get("role")) == "owner"]
    if owners:
        return str(owners[0].get("user") or "")
    return str(members[0].get("user") or "") if members else ""


class BillingService:
    def __init__(self, pb: Any) -> None:
        self._pb = pb
        self.products = BillingProductRepo(pb)
        self.invoices = InvoiceRepo(pb)
        self.usage = UsageRepo(pb)
        self.credits = CreditRepo(pb)
        self.events = PaymentEventRepo(pb)
        self.entitlements = EntitlementRepo(pb)
        self._integrations = IntegrationRepo(pb)

    # -- configuration -----------------------------------------------------------
    @property
    def enabled(self) -> bool:
        """Billing is only live when it is switched on *and* Gumroad is connected.

        A half-configured deployment must never paywall users it cannot sell to;
        the safe failure mode is an unmetered instance.
        """
        return bool(settings.billing_enabled and settings.gumroad_configured)

    @property
    def article_cost(self) -> int:
        return max(1, int(settings.billing_article_cost))

    def is_byo(self, project_id: str) -> bool:
        """True when the project brings its own LLM keys (unmetered).

        A project with an enabled ``llm`` integration pays its provider directly,
        so generation must not consume managed-AI credits.
        """
        if not project_id:
            return False
        return self._integrations.get_active(project_id, "llm") is not None

    # -- read model --------------------------------------------------------------
    def credit_balance(self, user_id: str) -> int:
        """Managed-AI credits remaining (append-only ledger sum)."""
        return self.credits.balance(user_id)

    def current_plan(self, user_id: str) -> dict[str, Any] | None:
        return self.entitlements.current(user_id)

    def overview(self, user_id: str) -> dict[str, Any]:
        balance = self.credit_balance(user_id)
        cost = self.article_cost
        plan = self.current_plan(user_id)
        return {
            "billing_enabled": self.enabled,
            "billing_requested": bool(settings.billing_enabled),
            "configured": settings.gumroad_configured,
            "currency": settings.billing_currency,
            "article_cost": cost,
            "managed_credits": balance,
            "managed_articles_remaining": balance // cost,
            "plan": plan,
            "plan_active": plan is not None,
            "products": self.products.list_active(),
            "invoices": self.invoices.list_for_user(user_id, per_page=10),
        }

    # -- metering (managed AI only) ----------------------------------------------
    def authorize_generation(
        self,
        user_id: str,
        project_id: str,
        operation_key: str,
        *,
        job_id: str = "",
    ) -> dict[str, Any] | None:
        """Reserve one managed-AI article generation for ``operation_key``.

        Returns None (no charge, no reservation) when billing is disabled or the
        project uses its own provider keys. Raises :class:`BillingError` when the
        managed-AI counter is exhausted.
        """
        if not self.enabled:
            return None
        if self.is_byo(project_id):
            return None
        if not operation_key:
            raise BillingError("Cannot bill this operation: it has no identifier.")
        if not user_id:
            raise BillingError("Cannot bill this operation: no user is associated with it.")

        with _user_lock(user_id):
            existing = self.usage.by_operation(operation_key)
            if existing and existing.get("status") != "released":
                return existing
            if self.credit_balance(user_id) < self.article_cost:
                raise BillingError(
                    "Your managed-AI allowance is used up. Add your own provider keys on "
                    "the Connections tab, or buy more managed-AI credits on the Billing page."
                )
            attempt = _attempt(existing) + 1 if existing else 1
            data = {
                "user": user_id,
                "project": project_id or "",
                "operationKey": operation_key,
                "source": _CREDIT,
                "quantity": self.article_cost,
                "unit": UNIT,
                "status": "reserved",
                "job": job_id,
                "metadata": {"metered": "managed_ai", "attempt": attempt},
            }
            if existing:  # previously released → re-reserve in place
                record = self.usage.update(existing["id"], {**data, "releasedAt": ""})
            else:
                record = self.usage.create(data)
            self.credits.append(
                user=user_id,
                kind="spend",
                quantity=-self.article_cost,
                reason="managed-AI article",
                usage=record["id"],
                idempotency_key=_ledger_key("usage", record["id"], attempt),
            )
            # The in-process lock cannot see the worker process. Re-check the
            # ledger after the debit and back out if another process spent the
            # same last credit; over-spending is never allowed, at worst both
            # callers retry later.
            if self.credit_balance(user_id) < 0:
                self.usage.update(
                    record["id"], {"status": "released", "releasedAt": pb_dt(now_utc())}
                )
                self.credits.append(
                    user=user_id,
                    kind="refund",
                    quantity=self.article_cost,
                    reason="insufficient managed-AI balance",
                    usage=record["id"],
                    idempotency_key=_ledger_key("refund", record["id"], attempt),
                )
                logger.warning("billing.overspend_prevented", user=user_id, operation=operation_key)
                raise BillingError(
                    "Your managed-AI allowance is used up. Add your own provider keys on "
                    "the Connections tab, or buy more managed-AI credits on the Billing page."
                )
            logger.info("billing.reserved", user=user_id, operation=operation_key)
            return record

    def complete(self, operation_key: str) -> None:
        if not self.enabled or not operation_key:
            return
        usage = self.usage.by_operation(operation_key)
        if usage and usage.get("status") == "reserved":
            self.usage.update(usage["id"], {"status": "completed", "completedAt": pb_dt(now_utc())})

    def release(self, operation_key: str, reason: str = "") -> None:
        """Refund a reservation (failed/cancelled generation). Idempotent."""
        if not self.enabled or not operation_key:
            return
        usage = self.usage.by_operation(operation_key)
        if not usage or usage.get("status") == "released":
            return
        with _user_lock(str(usage.get("user") or "")):
            usage = self.usage.by_operation(operation_key)
            if not usage or usage.get("status") == "released":
                return
            self.usage.update(usage["id"], {"status": "released", "releasedAt": pb_dt(now_utc())})
            if usage.get("source") == _CREDIT:
                attempt = _attempt(usage)
                self.credits.append(
                    user=str(usage.get("user") or ""),
                    kind="refund",
                    quantity=int(usage.get("quantity") or self.article_cost),
                    reason=reason or "generation released",
                    usage=usage["id"],
                    idempotency_key=_ledger_key("refund", usage["id"], attempt),
                )
            logger.info("billing.released", operation=operation_key, reason=reason)

    # -- checkout -----------------------------------------------------------------
    async def create_checkout(self, user: dict[str, Any], product_code: str) -> dict[str, Any]:
        """Create a pending invoice and return it with a hosted Gumroad URL.

        Gumroad has no checkout-session API: the link is a product page the
        operator configured in Gumroad's dashboard, and the price comes from the
        local catalog. A client-supplied amount is impossible by design.
        """
        if not self.enabled:
            raise BillingError("Billing is disabled.")
        if not settings.gumroad_configured:
            raise BillingError(
                "Payments are not configured yet. Ask the operator to connect Gumroad."
            )
        user_id = str(user.get("id") or "")
        if not user_id:
            raise BillingError("You must be signed in to purchase.")

        product = self.products.by_code(product_code.strip())
        if not product or not product.get("active"):
            raise BillingError("That plan is not available for purchase.")
        permalink = str(product.get("gumroadPermalink") or "").strip()
        if not permalink or not str(product.get("gumroadProductId") or "").strip():
            raise BillingError("That plan is not linked to a Gumroad product yet.")

        price_cents = int(product.get("priceCents") or 0)
        if price_cents <= 0:
            raise BillingError("That plan is misconfigured (no price).")

        # Reuse a just-created open invoice instead of stacking duplicates
        # (double-click / retry).
        cooldown = max(0, int(settings.billing_checkout_cooldown_seconds))
        reuse = self._recent_open_invoice(user_id, str(product.get("code") or ""), cooldown)
        if reuse and reuse.get("correlationToken"):
            if reuse.get("checkoutUrl"):
                return reuse
            return self._attach_checkout_url(reuse, product, user)

        invoice = self.invoices.create(
            {
                "user": user_id,
                "product": product["id"],
                "invoiceNumber": self._new_invoice_number(),
                "productCode": product.get("code") or "",
                "productName": product.get("name") or "",
                "productType": product.get("type") or "",
                "priceCents": price_cents,
                "currency": str(product.get("currency") or settings.billing_currency),
                "credits": int(product.get("credits") or 0),
                "planDays": int(product.get("planDays") or 0),
                "status": "pending",
                "provider": settings.billing_provider,
                "providerReference": "",
                "correlationToken": secrets.token_urlsafe(32),
                "gumroadSubscriptionId": "",
                "checkoutUrl": "",
                "expectedAmountUsd": price_cents / 100.0,
                "paidAmountUsd": 0,
                "overpaidAmountUsd": 0,
                "expiresAt": pb_dt(now_utc() + CHECKOUT_WINDOW),
                "metadata": {},
            }
        )
        logger.info(
            "billing.checkout_initiated",
            invoice=invoice["id"],
            user=user_id,
            product=product.get("code"),
        )
        return self._attach_checkout_url(invoice, product, user)

    def _attach_checkout_url(
        self, invoice: dict[str, Any], product: dict[str, Any], user: dict[str, Any]
    ) -> dict[str, Any]:
        provider = get_payment_provider(settings.billing_provider)
        try:
            url = provider.checkout_url(
                permalink=str(product.get("gumroadPermalink") or ""),
                reference=str(invoice.get("correlationToken") or ""),
                email=str(user.get("email") or ""),
            )
        except (PaymentProviderError, BillingConfigError) as exc:
            self.invoices.update(invoice["id"], {"status": STATUS_FAILED, "error": str(exc)[:2000]})
            logger.warning("billing.checkout_failed", invoice=invoice["id"], error=str(exc))
            raise BillingError(
                "We could not start the payment. Please try again in a moment."
            ) from exc
        return self.invoices.update(
            invoice["id"],
            {
                "checkoutUrl": url,
                "status": STATUS_AWAITING,
                "expiresAt": invoice.get("expiresAt") or pb_dt(now_utc() + CHECKOUT_WINDOW),
            },
        )

    # -- reconciliation -----------------------------------------------------------
    @staticmethod
    def _expiry(invoice: dict[str, Any]) -> str:
        """Stable link expiry: the stored value, else creation + the checkout window."""
        stored = str(invoice.get("expiresAt") or "")
        if stored:
            return stored
        created = _parse_pb_dt(invoice.get("created"))
        if created is not None:
            return pb_dt(created + CHECKOUT_WINDOW)
        return pb_dt(now_utc() + CHECKOUT_WINDOW)

    @staticmethod
    def _expired(expires_at: str) -> bool:
        parsed = _parse_pb_dt(expires_at)
        return parsed is not None and parsed <= now_utc()

    @staticmethod
    def _covers(expected: float, paid: float) -> bool:
        """Did the verified sale cover the invoice total?

        A known shortfall never fulfils. A cent of tolerance absorbs float
        formatting; an unknown amount is handled before this point.
        """
        return paid <= 0 or paid + 0.005 >= expected

    def _recent_open_invoice(
        self, user_id: str, product_code: str, cooldown_seconds: int
    ) -> dict[str, Any] | None:
        if cooldown_seconds <= 0:
            return None
        since = pb_dt(now_utc() - dt.timedelta(seconds=cooldown_seconds))
        return self.invoices.first(
            filter=(
                f'user="{user_id}" && productCode="{product_code}"'
                f' && (status="pending" || status="awaiting_payment") && created >= "{since}"'
            ),
            sort="-created",
        )

    @staticmethod
    def _new_invoice_number() -> str:
        return f"INV-{int(now_utc().timestamp())}-{secrets.token_hex(3).upper()}"

    # -- webhooks ----------------------------------------------------------------
    async def process_webhook(
        self, raw_body: bytes, headers: dict[str, str], secret: str = ""
    ) -> str:
        """Authenticate, dedupe and apply a Gumroad notification.

        Returns a short outcome string. Raises :class:`WebhookVerificationError`
        when the request is not authentic and :class:`PaymentProviderError` when
        authoritative verification is temporarily unavailable (caller retries).
        """
        provider = get_payment_provider(settings.billing_provider)
        if not self._webhook_authorized(raw_body, headers, secret):
            raise WebhookVerificationError("invalid webhook secret")

        event = provider.parse_webhook(raw_body)
        record = self.events.by_key(event.event_key)
        if record and record.get("processed"):
            return "duplicate"
        if record is None:
            record = self.events.create(
                {
                    "provider": provider.name,
                    "eventKey": event.event_key,
                    "eventType": event.kind,
                    "providerStatus": event.provider_status,
                    "processed": False,
                    "receivedAt": pb_dt(now_utc()),
                    "payload": event.raw,
                }
            )

        # A test ping proves the endpoint is reachable, nothing else.
        if event.test:
            self._mark_processed(record, error="test event ignored")
            return "test"

        invoice = self._invoice_for_event(event)
        if invoice is None:
            self._mark_processed(record, error="unknown provider reference")
            logger.warning("billing.webhook_unknown_reference", reference=event.reference)
            return "unknown"

        self.events.update(record["id"], {"invoice": invoice["id"]})
        outcome = await self._apply_event(provider, event, invoice)
        self._mark_processed(record)
        return outcome

    def _webhook_authorized(self, raw_body: bytes, headers: dict[str, str], secret: str) -> bool:
        """Authenticate a ping.

        Gumroad's API resource subscriptions are unsigned, so the registered
        post_url carries a local secret (constant-time compared). If the seller
        instead configured Settings → Advanced → Ping with signing enabled, the
        stronger ``X-Gumroad-Signature`` HMAC is verified when present.
        """
        expected = (settings.gumroad_webhook_secret or "").strip()
        if not expected:
            return False
        normalized = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        signature = normalized.get("x-gumroad-signature") or ""
        if signature:
            return self._valid_signature(signature, raw_body, expected)
        supplied = (secret or "").strip()
        return bool(supplied) and hmac.compare_digest(supplied, expected)

    @staticmethod
    def _valid_signature(header: str, raw_body: bytes, secret: str) -> bool:
        parts: dict[str, str] = {}
        for chunk in header.split(","):
            key, _, value = chunk.partition("=")
            parts[key.strip()] = value.strip()
        timestamp = parts.get("t", "")
        digest = parts.get("v1", "")
        if not timestamp.isdigit() or not digest:
            return False
        if abs(time.time() - int(timestamp)) > _SIGNATURE_TOLERANCE_SECONDS:
            return False
        expected = hmac.new(
            secret.encode(), f"{timestamp}.".encode() + raw_body, hashlib.sha256
        ).hexdigest()
        return hmac.compare_digest(digest, expected)

    def _invoice_for_event(self, event: ProviderEvent) -> dict[str, Any] | None:
        """Find the local invoice a verified event belongs to.

        Renewal charges reuse the original subscription's custom fields, so a
        recurring sale is matched by subscription id first — otherwise it would
        resolve to the already-paid first invoice and be lost.
        """
        if event.recurring and event.subscription_id:
            invoice = self.invoices.by_subscription_id(event.subscription_id)
            if invoice is not None:
                return invoice
        if event.sale_id:
            invoice = self.invoices.by_provider_reference(event.sale_id)
            if invoice is not None:
                return invoice
        if event.subscription_id:
            invoice = self.invoices.by_subscription_id(event.subscription_id)
            if invoice is not None:
                return invoice
        token = self._event_token(event)
        if token:
            return self.invoices.by_correlation_token(token)
        return None

    @staticmethod
    def _event_token(event: ProviderEvent) -> str:
        field = (settings.gumroad_checkout_reference_field or "").strip()
        token = (event.custom_fields or {}).get(field, "") if field else ""
        return token or (event.url_params or {}).get("reference", "")

    async def _apply_event(
        self, provider: Any, event: ProviderEvent, invoice: dict[str, Any]
    ) -> str:
        if event.kind in (EVENT_SALE, EVENT_REFUND, EVENT_DISPUTE, EVENT_DISPUTE_WON):
            # The ping is a claim; the API is the authority on money.
            sale = await provider.get_sale(event.sale_id)  # may raise → retry
            if event.kind == EVENT_SALE:
                return self._apply_sale(invoice, sale, recurring=event.recurring)
            if event.kind == EVENT_REFUND:
                return self._apply_refund(invoice, sale)
            if event.kind == EVENT_DISPUTE:
                return self._apply_dispute(invoice, sale)
            return self._apply_dispute_won(invoice, sale)
        if event.kind == EVENT_CANCELLATION:
            return self._apply_cancellation(invoice)
        if event.kind == EVENT_SUBSCRIPTION_ENDED:
            return self._apply_ended(invoice)
        if event.kind == EVENT_SUBSCRIPTION_RESTARTED:
            return self._apply_restarted(invoice)
        if event.kind == EVENT_SUBSCRIPTION_UPDATED:
            return self._apply_updated(invoice)
        return "ignored"

    def _sale_matches(self, invoice: dict[str, Any], sale: ProviderSale) -> bool:
        """Does the verified sale correspond to this invoice's product and price?"""
        product = self.products.by_code(str(invoice.get("productCode") or ""))
        expected_product = str((product or {}).get("gumroadProductId") or "")
        if expected_product and sale.product_id and sale.product_id != expected_product:
            logger.warning(
                "billing.sale_product_mismatch",
                invoice=invoice["id"],
                expected=expected_product,
                actual=sale.product_id,
            )
            return False
        expected = float(invoice.get("expectedAmountUsd") or 0)
        if expected > 0:
            if sale.amount_usd <= 0:
                return False
            if not self._covers(expected, sale.amount_usd):
                logger.warning(
                    "billing.sale_amount_mismatch",
                    invoice=invoice["id"],
                    expected=expected,
                    actual=sale.amount_usd,
                )
                return False
        return True

    def _apply_sale(
        self, invoice: dict[str, Any], sale: ProviderSale, *, recurring: bool = False
    ) -> str:
        if not self._sale_matches(invoice, sale):
            self.invoices.update(
                invoice["id"],
                {
                    "status": STATUS_DISPUTED,
                    "error": "Gumroad sale does not match this invoice (product or amount)",
                },
            )
            return "mismatch"
        if sale.refunded:
            return self._apply_refund(invoice, sale)
        if sale.disputed and not sale.dispute_won:
            return self._apply_dispute(invoice, sale)
        if sale.dispute_won:
            return self._apply_dispute_won(invoice, sale)
        if sale.status not in PAID_STATUSES:
            self._apply_status(invoice, sale.status, sale)
            return "pending"

        already_paid = invoice.get("status") == STATUS_PAID
        if recurring or (already_paid and invoice.get("providerReference") != sale.reference):
            return self._renew(invoice, sale)

        self.invoices.update(
            invoice["id"],
            {
                "providerReference": sale.reference,
                "gumroadSubscriptionId": sale.subscription_id
                or invoice.get("gumroadSubscriptionId")
                or "",
                "paidAmountUsd": sale.amount_usd,
            },
        )
        fulfilled = self._fulfill(invoice, paid_usd=sale.amount_usd)
        return "ok" if fulfilled.get("status") == STATUS_PAID else "pending"

    def _renew(self, invoice: dict[str, Any], sale: ProviderSale) -> str:
        """Record a subscription renewal as its own invoice and extend the plan."""
        if self.invoices.by_provider_reference(sale.reference) is not None:
            return "ok"  # retry of a renewal already recorded
        renewal = self.invoices.create(
            {
                "user": invoice.get("user") or "",
                "product": invoice.get("product") or "",
                "invoiceNumber": self._new_invoice_number(),
                "productCode": invoice.get("productCode") or "",
                "productName": invoice.get("productName") or "",
                "productType": invoice.get("productType") or "",
                "priceCents": int(invoice.get("priceCents") or 0),
                "currency": invoice.get("currency") or settings.billing_currency,
                "credits": int(invoice.get("credits") or 0),
                "planDays": int(invoice.get("planDays") or 0),
                "status": STATUS_AWAITING,
                "provider": settings.billing_provider,
                "providerReference": sale.reference,
                "correlationToken": "",
                "gumroadSubscriptionId": sale.subscription_id
                or invoice.get("gumroadSubscriptionId")
                or "",
                "checkoutUrl": "",
                "expectedAmountUsd": float(invoice.get("expectedAmountUsd") or 0),
                "paidAmountUsd": 0,
                "overpaidAmountUsd": 0,
                "expiresAt": pb_dt(now_utc() + CHECKOUT_WINDOW),
                "metadata": {"renewal": True, "subscription": sale.subscription_id},
            }
        )
        fulfilled = self._fulfill(renewal, paid_usd=sale.amount_usd)
        logger.info("billing.renewed", invoice=renewal["id"], user=renewal.get("user"))
        return "renewed" if fulfilled.get("status") == STATUS_PAID else "pending"

    def _apply_refund(self, invoice: dict[str, Any], sale: ProviderSale) -> str:
        if sale.partially_refunded and not sale.refunded:
            self.invoices.update(
                invoice["id"],
                {"status": STATUS_DISPUTED, "error": "partially refunded — review required"},
            )
            return "partial_refund"
        if invoice.get("status") == STATUS_REFUNDED:
            return "ok"
        self.invoices.update(
            invoice["id"], {"status": STATUS_REFUNDED, "error": "refunded by Gumroad"}
        )
        self._revoke_entitlement(invoice, "refund")
        self._reverse_credits(invoice)
        logger.info("billing.refunded", invoice=invoice["id"])
        return "refunded"

    def _apply_dispute(self, invoice: dict[str, Any], sale: ProviderSale) -> str:
        if sale.dispute_won:
            return self._apply_dispute_won(invoice, sale)
        self.invoices.update(
            invoice["id"],
            {"status": STATUS_DISPUTED, "error": "payment disputed — access suspended"},
        )
        self._revoke_entitlement(invoice, "dispute")
        logger.warning("billing.disputed", invoice=invoice["id"])
        return "disputed"

    def _apply_dispute_won(self, invoice: dict[str, Any], sale: ProviderSale) -> str:
        self.invoices.update(
            invoice["id"],
            {
                "status": STATUS_PAID,
                "error": "",
                "paidAmountUsd": sale.amount_usd or float(invoice.get("paidAmountUsd") or 0),
            },
        )
        self._restore_entitlement(invoice)
        logger.info("billing.dispute_won", invoice=invoice["id"])
        return "dispute_won"

    def _apply_cancellation(self, invoice: dict[str, Any]) -> str:
        """Buyer cancelled: keep access until the paid period actually ends."""
        now = pb_dt(now_utc())
        metadata = dict(invoice.get("metadata") or {})
        metadata.update({"cancelAtPeriodEnd": True, "cancelledAt": now})
        self.invoices.update(invoice["id"], {"metadata": metadata})
        entitlement = self.entitlements.by_invoice(invoice["id"])
        if entitlement:
            ent_meta = dict(entitlement.get("metadata") or {})
            ent_meta.update({"cancelAtPeriodEnd": True, "cancelledAt": now})
            self.entitlements.update(entitlement["id"], {"metadata": ent_meta})
        logger.info("billing.subscription_cancelled", invoice=invoice["id"])
        return "cancelled"

    def _apply_ended(self, invoice: dict[str, Any]) -> str:
        metadata = dict(invoice.get("metadata") or {})
        metadata["endedAt"] = pb_dt(now_utc())
        self.invoices.update(invoice["id"], {"metadata": metadata})
        self._revoke_entitlement(invoice, "subscription ended")
        logger.info("billing.subscription_ended", invoice=invoice["id"])
        return "ended"

    def _apply_restarted(self, invoice: dict[str, Any]) -> str:
        entitlement = self.entitlements.by_invoice(invoice["id"])
        if not entitlement:
            return "ignored"
        now = now_utc()
        ent_meta = dict(entitlement.get("metadata") or {})
        previous = _parse_pb_dt(ent_meta.pop("previousExpiresAt", ""))
        expires = previous if previous and previous > now else now + dt.timedelta(hours=1)
        ent_meta["restartedAt"] = pb_dt(now)
        ent_meta.pop("cancelAtPeriodEnd", None)
        self.entitlements.update(
            entitlement["id"],
            {"status": "active", "expiresAt": pb_dt(expires), "metadata": ent_meta},
        )
        logger.info("billing.subscription_restarted", invoice=invoice["id"])
        return "restarted"

    def _apply_updated(self, invoice: dict[str, Any]) -> str:
        metadata = dict(invoice.get("metadata") or {})
        metadata["subscriptionUpdatedAt"] = pb_dt(now_utc())
        self.invoices.update(invoice["id"], {"metadata": metadata})
        return "updated"

    def _mark_processed(self, record: dict[str, Any], error: str = "") -> None:
        patch: dict[str, Any] = {"processed": True, "processedAt": pb_dt(now_utc())}
        if error:
            patch["error"] = error[:2000]
        self.events.update(record["id"], patch)

    def _apply_status(self, invoice: dict[str, Any], status: str, source: Any) -> None:
        """Monotonic status update — never downgrade a paid invoice."""
        if invoice.get("status") == STATUS_PAID:
            return
        amount = getattr(source, "amount_usd", 0) or 0
        patch: dict[str, Any] = {"status": status}
        if amount:
            patch["paidAmountUsd"] = amount
        self.invoices.update(invoice["id"], patch)

    def _fulfill(self, invoice: dict[str, Any], *, paid_usd: float) -> dict[str, Any]:
        """Grant the purchased credits/plan exactly once and mark the invoice paid."""
        user_id = str(invoice.get("user") or "")
        credits = int(invoice.get("credits") or 0)
        expected = float(invoice.get("expectedAmountUsd") or 0)
        if not self._covers(expected, float(paid_usd or 0)):
            # The provider says "paid" but the money does not cover the order.
            # Grant nothing; a later full payment can still fulfil.
            logger.warning(
                "billing.underpaid",
                invoice=invoice["id"],
                expected_usd=expected,
                filled_usd=paid_usd,
            )
            return self.invoices.update(
                invoice["id"],
                {
                    "status": STATUS_PARTIALLY_PAID,
                    "paidAmountUsd": float(paid_usd or 0),
                    "error": "underpaid — the paid amount is below the invoice total",
                },
            )
        overpaid = max(0.0, float(paid_usd or 0) - expected)

        if credits > 0:
            idem = f"invoice:{invoice['id']}:credits"
            if self.credits.by_idempotency(idem) is None:
                self.credits.append(
                    user=user_id,
                    kind="grant",
                    quantity=credits,
                    reason=f"managed AI · {invoice.get('productCode') or ''}".strip(),
                    invoice=invoice["id"],
                    idempotency_key=idem,
                    metadata={"paid_usd": paid_usd, "overpaid_usd": overpaid},
                )
                logger.info(
                    "billing.credits_granted",
                    invoice=invoice["id"],
                    user=user_id,
                    credits=credits,
                )

        self._grant_entitlement(invoice)

        updated = self.invoices.update(
            invoice["id"],
            {
                "status": STATUS_PAID,
                "paidAmountUsd": float(paid_usd or 0),
                "overpaidAmountUsd": overpaid,
                "paidAt": invoice.get("paidAt") or pb_dt(now_utc()),
                "fulfilledAt": invoice.get("fulfilledAt") or pb_dt(now_utc()),
                "error": "",
            },
        )
        return updated

    def _grant_entitlement(self, invoice: dict[str, Any]) -> dict[str, Any] | None:
        """Create the prepaid plan period exactly once; renewals stack."""
        plan_days = int(invoice.get("planDays") or 0)
        if plan_days <= 0:
            return None
        user_id = str(invoice.get("user") or "")
        existing = self.entitlements.by_invoice(invoice["id"])
        if existing:
            return existing

        now = now_utc()
        start = now
        current = self.entitlements.current(user_id)
        current_expires = _parse_pb_dt((current or {}).get("expiresAt"))
        if current_expires and current_expires > now:
            start = current_expires  # prepaid renewal extends the current period
        expires = start + dt.timedelta(days=plan_days)

        entitlement = self.entitlements.create(
            {
                "user": user_id,
                "product": invoice.get("product") or "",
                "planCode": invoice.get("productCode") or "",
                "planName": invoice.get("productName") or "",
                "status": "active",
                "startsAt": pb_dt(start),
                "expiresAt": pb_dt(expires),
                "invoice": invoice["id"],
                "metadata": {"plan_days": plan_days},
            }
        )
        logger.info(
            "billing.entitlement_granted",
            invoice=invoice["id"],
            user=user_id,
            expires_at=pb_dt(expires),
        )
        return entitlement

    def _revoke_entitlement(self, invoice: dict[str, Any], reason: str) -> None:
        """End access for this invoice's period (refund, dispute, termination)."""
        entitlement = self.entitlements.by_invoice(invoice["id"])
        if not entitlement or entitlement.get("status") != "active":
            return
        metadata = dict(entitlement.get("metadata") or {})
        metadata["revokedReason"] = reason
        metadata["previousExpiresAt"] = entitlement.get("expiresAt") or ""
        self.entitlements.update(
            entitlement["id"],
            {"status": "cancelled", "expiresAt": pb_dt(now_utc()), "metadata": metadata},
        )

    def _restore_entitlement(self, invoice: dict[str, Any]) -> None:
        entitlement = self.entitlements.by_invoice(invoice["id"])
        if not entitlement:
            return
        now = now_utc()
        metadata = dict(entitlement.get("metadata") or {})
        previous = _parse_pb_dt(metadata.pop("previousExpiresAt", ""))
        plan_days = int(invoice.get("planDays") or 0)
        expires = (
            previous if previous and previous > now else now + dt.timedelta(days=max(1, plan_days))
        )
        metadata.pop("revokedReason", None)
        self.entitlements.update(
            entitlement["id"],
            {"status": "active", "expiresAt": pb_dt(expires), "metadata": metadata},
        )

    def _reverse_credits(self, invoice: dict[str, Any]) -> None:
        """Claw back credits granted by a refunded invoice (append-only)."""
        credits = int(invoice.get("credits") or 0)
        if credits <= 0:
            return
        if self.credits.by_idempotency(f"invoice:{invoice['id']}:credits") is None:
            return  # nothing was granted
        self.credits.append(
            user=str(invoice.get("user") or ""),
            kind="adjustment",
            quantity=-credits,
            reason="refund reversal",
            invoice=invoice["id"],
            idempotency_key=f"invoice:{invoice['id']}:refund",
        )

    async def _recover_sale(self, invoice: dict[str, Any]) -> dict[str, Any] | None:
        """Match a sale whose ping never arrived, by correlation token.

        Only the newest page of the product's sales is searched: a lost ping is
        almost always the most recent sale, and this keeps reconciliation to one
        API call. Anything older needs a manual fix.
        """
        token = str(invoice.get("correlationToken") or "")
        if not token:
            return None
        product = self.products.by_code(str(invoice.get("productCode") or ""))
        product_id = str((product or {}).get("gumroadProductId") or "")
        if not product_id:
            return None
        provider = get_payment_provider(settings.billing_provider)
        try:
            sales = await provider.find_sales(product_id=product_id)
        except PaymentProviderError as exc:
            logger.info("billing.recover_unavailable", invoice=invoice["id"], error=str(exc))
            return None
        field = (settings.gumroad_checkout_reference_field or "").strip()
        for sale in sales:
            if sale.test:
                continue
            candidates = {sale.url_params.get("reference", "")}
            if field:
                candidates.add(sale.custom_fields.get(field, ""))
            if token not in candidates:
                continue
            logger.info("billing.recovered_sale", invoice=invoice["id"], sale=sale.reference)
            self._apply_sale(invoice, sale)
            return self.invoices.get(invoice["id"]) or invoice
        return None

    async def reconcile_invoice(self, invoice: dict[str, Any]) -> dict[str, Any]:
        """Fetch authoritative Gumroad state for an unsettled invoice."""
        reference = str(invoice.get("providerReference") or "")
        if not reference:
            if invoice.get("status") not in ("pending", "awaiting_payment"):
                return invoice
            recovered = await self._recover_sale(invoice)
            if recovered is not None:
                return recovered
            if self._expired(self._expiry(invoice)):
                return self.invoices.update(invoice["id"], {"status": "expired"})
            return invoice
        if invoice.get("status") in (
            "paid",
            "refunded",
            "cancelled",
            "failed",
            "expired",
        ):
            return invoice
        provider = get_payment_provider(settings.billing_provider)
        try:
            sale = await provider.get_sale(reference)
        except PaymentProviderError as exc:
            logger.info("billing.reconcile_unavailable", invoice=invoice["id"], error=str(exc))
            return invoice
        if not self._sale_matches(invoice, sale):
            self.invoices.update(
                invoice["id"],
                {
                    "status": STATUS_DISPUTED,
                    "error": "Gumroad sale does not match this invoice (product or amount)",
                },
            )
        elif sale.refunded:
            self._apply_refund(invoice, sale)
        elif sale.disputed and not sale.dispute_won:
            self._apply_dispute(invoice, sale)
        elif sale.dispute_won:
            self._apply_dispute_won(invoice, sale)
        elif sale.status in PAID_STATUSES:
            self._apply_sale(invoice, sale)
        else:
            self._apply_status(invoice, sale.status, sale)
        return self.invoices.get(invoice["id"]) or invoice
