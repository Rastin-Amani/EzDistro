"""Payment-provider abstraction.

Billing business logic (credits, entitlements, invoices) depends ONLY on this
interface; the concrete Gumroad adapter lives in ``gumroad.py``. Adding another
provider means implementing ``PaymentProvider`` and registering it in
``get_payment_provider`` — never touching the ledger, usage metering, or UI.

Normalized payment states map onto the app's invoice statuses; provider-native
statuses are preserved for observability and debugging.

Two things are deliberately *not* part of this interface, because Gumroad does
not offer them: creating a checkout session and paying an arbitrary amount.
Checkout is a URL hand-off to a product configured in the Gumroad dashboard, so
``checkout_url`` builds a link and every price comes from the local catalog.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol


class PaymentProviderError(Exception):
    """An external payment-provider failure.

    ``retryable`` tells the caller whether repeating the same call is safe.
    """

    def __init__(
        self, message: str, *, retryable: bool = False, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.details = details or {}


class BillingConfigError(RuntimeError):
    """Billing/provider configuration is missing or invalid (operator action)."""


# Normalized payment states used across the app.
STATUS_AWAITING = "awaiting_payment"
STATUS_PAID = "paid"
STATUS_PARTIALLY_PAID = "partially_paid"
STATUS_CANCELLED = "cancelled"
STATUS_FAILED = "failed"
STATUS_REFUNDED = "refunded"
STATUS_DISPUTED = "needs_review"

TERMINAL_STATUSES = frozenset(
    {STATUS_PAID, STATUS_PARTIALLY_PAID, STATUS_CANCELLED, STATUS_FAILED, STATUS_REFUNDED}
)
PAID_STATUSES = frozenset({STATUS_PAID})

# Webhook resource names Gumroad documents for resource subscriptions.
EVENT_SALE = "sale"
EVENT_REFUND = "refund"
EVENT_DISPUTE = "dispute"
EVENT_DISPUTE_WON = "dispute_won"
EVENT_CANCELLATION = "cancellation"
EVENT_SUBSCRIPTION_ENDED = "subscription_ended"
EVENT_SUBSCRIPTION_RESTARTED = "subscription_restarted"
EVENT_SUBSCRIPTION_UPDATED = "subscription_updated"

EVENT_KINDS = frozenset(
    {
        EVENT_SALE,
        EVENT_REFUND,
        EVENT_DISPUTE,
        EVENT_DISPUTE_WON,
        EVENT_CANCELLATION,
        EVENT_SUBSCRIPTION_ENDED,
        EVENT_SUBSCRIPTION_RESTARTED,
        EVENT_SUBSCRIPTION_UPDATED,
    }
)


@dataclass
class ProviderSale:
    """One sale, normalized (from a ping or an authoritative API lookup)."""

    reference: str
    status: str
    provider_status: str
    amount_usd: float = 0.0
    currency: str = ""
    product_id: str = ""
    permalink: str = ""
    email: str = ""
    subscription_id: str = ""
    custom_fields: dict[str, str] = field(default_factory=dict)
    url_params: dict[str, str] = field(default_factory=dict)
    refunded: bool = False
    partially_refunded: bool = False
    disputed: bool = False
    dispute_won: bool = False
    recurring: bool = False
    test: bool = False
    occurred_at: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


@dataclass
class ProviderEvent:
    """A webhook notification, parsed and normalized (never trusted for money)."""

    kind: str
    reference: str
    provider_status: str
    event_key: str
    sale_id: str = ""
    subscription_id: str = ""
    product_id: str = ""
    email: str = ""
    amount_usd: float = 0.0
    currency: str = ""
    custom_fields: dict[str, str] = field(default_factory=dict)
    url_params: dict[str, str] = field(default_factory=dict)
    recurring: bool = False
    test: bool = False
    cancelled: bool = False
    ended_at: str = ""
    occurred_at: int = 0
    raw: dict[str, Any] = field(default_factory=dict)


class PaymentProvider(Protocol):
    """Everything the billing service may ask of a provider."""

    name: str

    def checkout_url(self, *, permalink: str, reference: str, email: str = "") -> str: ...

    async def get_sale(self, sale_id: str) -> ProviderSale: ...

    async def find_sales(self, *, product_id: str = "", email: str = "") -> list[ProviderSale]:
        """One page of matching sales — the recovery path for a lost ping."""
        ...

    def parse_webhook(self, raw_body: bytes) -> ProviderEvent: ...


def get_payment_provider(name: str) -> PaymentProvider:
    """Resolve a provider adapter by name. Only ``gumroad`` ships today."""
    normalized = (name or "").strip().lower()
    if normalized in ("", "gumroad"):
        from app.providers.payments.gumroad import GumroadProvider

        return GumroadProvider()
    raise BillingConfigError(f"Unknown payment provider: {name!r}")
