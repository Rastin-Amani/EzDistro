"""Gumroad payment adapter (REST over httpx — no new dependency).

Verified against Gumroad's v2 API reference and its open-source server
(``antiwork/gumroad``, 2026-11):

* auth:      ``Authorization: Bearer <access_token>``
* sale:      ``GET /v2/sales/:sale_id``           → ``{"success", "sale"}``
* sales:     ``GET /v2/sales?product_id&email&after`` → ``{"success", "sales"}``
* member:    ``GET /v2/subscribers/:subscriber_id``   → ``{"success", "subscriber"}``
* webhooks:  ``PUT /v2/resource_subscriptions`` (registered once by the operator)

Gumroad has **no checkout-session API**: the buyer is redirected to a product
page configured in the Gumroad dashboard. Amounts are integer USD cents in every
payload (``price``), and the Ping body is ``application/x-www-form-urlencoded``
with bracketed keys (``custom_fields[Name]``).

Pings are **not signed by default**; Gumroad offers an opt-in HMAC header, but
the adapter does not rely on it. The webhook URL carries a local secret instead
(see ``app/api/billing.py``), and every sale is re-read from the API before
anything is granted.
"""

from __future__ import annotations

import datetime as dt
import json
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode

import httpx

from app.config import settings
from app.providers.payments.base import (
    EVENT_CANCELLATION,
    EVENT_KINDS,
    EVENT_SALE,
    STATUS_DISPUTED,
    STATUS_FAILED,
    STATUS_PAID,
    STATUS_REFUNDED,
    BillingConfigError,
    PaymentProviderError,
    ProviderEvent,
    ProviderSale,
)

_API_BASE = "https://api.gumroad.com/v2"

# Gumroad-native → normalized. Sales are paid unless the sale record says the
# money came back (refunded) or is contested (dispute).
_SALE_STATUS_MAP = {
    "paid": STATUS_PAID,
    "refunded": STATUS_REFUNDED,
    "partially_refunded": STATUS_PAID,
    "disputed": STATUS_DISPUTED,
    "failed": STATUS_FAILED,
}

_RESERVED_PING_KEYS = frozenset(
    {
        "seller_id",
        "product_id",
        "product_name",
        "permalink",
        "product_permalink",
        "short_product_id",
        "email",
        "user_email",
        "price",
        "gumroad_fee",
        "currency",
        "quantity",
        "sale_id",
        "sale_timestamp",
        "order_number",
        "full_name",
        "purchaser_id",
        "subscription_id",
        "recurrence",
        "is_recurring_charge",
        "resource_name",
        "refunded",
        "disputed",
        "dispute_won",
        "test",
        "custom_fields",
        "variants",
        "offer_code",
        "license_key",
        "url_params",
        "cancelled",
        "cancelled_at",
        "ended_at",
        "ended_reason",
        "failed_at",
        "charge_occurrence_count",
        "purchase_ids",
        "retry_count",
    }
)


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _truthy(value: Any) -> bool:
    """Gumroad mixes booleans, 0/1 integers and strings for the same flag."""
    if isinstance(value, bool):
        return value
    if value is None:
        return False
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _epoch(value: Any) -> int:
    """Parse an ISO-8601 Gumroad timestamp into epoch seconds (0 when absent)."""
    if not value:
        return 0
    text = str(value).strip().replace("Z", "+00:00")
    try:
        return int(dt.datetime.fromisoformat(text).timestamp())
    except ValueError:
        return 0


def _form_dict(raw_body: bytes) -> dict[str, str]:
    """Decode a Ping body. Gumroad sends urlencoded, but accept JSON too."""
    try:
        text = raw_body.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise PaymentProviderError("webhook body is not valid UTF-8") from exc
    stripped = text.lstrip()
    if stripped.startswith("{"):
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise PaymentProviderError("malformed webhook payload") from exc
        if not isinstance(data, dict):
            raise PaymentProviderError("webhook payload is not an object")
        return {str(k): "" if v is None else str(v) for k, v in data.items()}
    pairs = parse_qsl(text, keep_blank_values=True)
    # Later duplicates win; Gumroad never sends the same key twice meaningfully.
    return dict(pairs)


def _bracketed(flat: dict[str, str], prefix: str) -> dict[str, str]:
    """Collect ``prefix[key]=value`` pairs into a dict."""
    head = f"{prefix}["
    out: dict[str, str] = {}
    for key, value in flat.items():
        if key.startswith(head) and key.endswith("]"):
            out[key[len(head) : -1]] = value
    return out


def _custom_fields(flat: dict[str, str]) -> dict[str, str]:
    """Custom checkout answers, from the nested map and the top-level mirror.

    Gumroad puts every custom field in ``custom_fields[Name]`` *and* repeats it
    as a top-level ``Name=value`` pair. Reserved payload keys always win over the
    mirror so a field can never masquerade as ``price`` or ``sale_id``.
    """
    fields = _bracketed(flat, "custom_fields")
    for key, value in flat.items():
        if key in _RESERVED_PING_KEYS or "[" in key:
            continue
        fields.setdefault(key, value)
    return fields


def _url_params(flat: dict[str, str]) -> dict[str, str]:
    """Query parameters the buyer arrived with (Gumroad echoes them on the sale).

    Gumroad serializes the dictionary either as bracketed form keys or as one
    JSON string, depending on the endpoint, so accept both.
    """
    params = _bracketed(flat, "url_params")
    if params:
        return params
    raw = flat.get("url_params") or ""
    if raw.lstrip().startswith("{"):
        try:
            data = json.loads(raw)
        except ValueError:
            return {}
        if isinstance(data, dict):
            return {str(k): str(v) for k, v in data.items() if v is not None}
    return {}


class GumroadProvider:
    name = "gumroad"

    def __init__(self) -> None:
        self._token = settings.gumroad_access_token or ""
        self._timeout = float(settings.gumroad_timeout_seconds or 20.0)

    # -- configuration -----------------------------------------------------------
    def _require_config(self) -> None:
        if not self._token:
            raise BillingConfigError("Gumroad is not configured. Set GUMROAD_ACCESS_TOKEN.")

    # -- checkout link ------------------------------------------------------------
    def checkout_url(self, *, permalink: str, reference: str, email: str = "") -> str:
        """Build the hosted product URL, prefilling the correlation reference.

        ``wanted=true`` is Gumroad's documented parameter that skips the product
        page and opens the checkout form directly. The reference travels as the
        product's custom checkout field, whose name must match
        ``GUMROAD_CHECKOUT_REFERENCE_FIELD``.
        """
        base = (settings.gumroad_checkout_base_url or "https://gumroad.com/l").rstrip("/")
        slug = quote(str(permalink or "").strip().strip("/"), safe="")
        if not slug:
            raise BillingConfigError("This plan has no Gumroad permalink configured.")
        params: list[tuple[str, str]] = [("wanted", "true")]
        # `reference` is echoed back in the sale's url_params, so fulfilment still
        # works when the product's custom field is not configured.
        if reference:
            params.append(("reference", reference))
        field = (settings.gumroad_checkout_reference_field or "").strip()
        if field and reference:
            params.append((field, reference))
        if email:
            params.append(("email", email))
        # quote_via=quote keeps a space in the field name as %20, matching the
        # literal custom-field name instead of a '+' that some clients mangle.
        return f"{base}/{slug}?{urlencode(params, quote_via=quote)}"

    # -- API ----------------------------------------------------------------------
    async def _get(self, path: str, params: dict[str, str] | None = None) -> dict[str, Any]:
        self._require_config()
        try:
            async with httpx.AsyncClient(timeout=self._timeout) as client:
                response = await client.get(
                    f"{_API_BASE}{path}",
                    headers={"Authorization": f"Bearer {self._token}"},
                    params=params or {},
                )
        except httpx.HTTPError as exc:
            raise PaymentProviderError(f"could not reach Gumroad: {exc}", retryable=True) from exc
        if response.status_code == 404:
            raise PaymentProviderError(
                "Gumroad resource not found", retryable=False, details={"status": 404}
            )
        if response.status_code in (401, 403):
            raise PaymentProviderError(
                "Gumroad rejected the access token (check GUMROAD_ACCESS_TOKEN scopes)",
                retryable=False,
                details={"status": response.status_code},
            )
        if response.status_code >= 400:
            raise PaymentProviderError(
                f"Gumroad request failed (HTTP {response.status_code})",
                retryable=response.status_code >= 500 or response.status_code == 429,
                details={"status": response.status_code},
            )
        try:
            data = response.json()
        except ValueError as exc:
            raise PaymentProviderError("Gumroad returned a non-JSON response") from exc
        if not isinstance(data, dict):
            raise PaymentProviderError("Gumroad returned an unexpected payload")
        if data.get("success") is False:
            raise PaymentProviderError(
                "Gumroad reported an unsuccessful request",
                retryable=False,
                details={"message": str(data.get("message") or "")[:200]},
            )
        return data

    async def get_sale(self, sale_id: str) -> ProviderSale:
        if not sale_id:
            raise PaymentProviderError("missing Gumroad sale id", retryable=False)
        data = await self._get(f"/sales/{quote(str(sale_id), safe='')}")
        sale = data.get("sale")
        if not isinstance(sale, dict):
            raise PaymentProviderError("Gumroad returned no sale")
        return self._sale_from_json(sale)

    async def find_sales(self, *, product_id: str = "", email: str = "") -> list[ProviderSale]:
        """Sales for one product/buyer — the recovery path for a lost ping.

        One page only (Gumroad paginates); a just-lost sale is the newest row, so
        the first page is enough for the checkout-return reconciliation.
        """
        params: dict[str, str] = {}
        if product_id:
            params["product_id"] = product_id
        if email:
            params["email"] = email
        data = await self._get("/sales", params)
        rows = data.get("sales")
        if not isinstance(rows, list):
            return []
        return [self._sale_from_json(row) for row in rows if isinstance(row, dict)]

    # -- webhook ------------------------------------------------------------------
    def parse_webhook(self, raw_body: bytes) -> ProviderEvent:
        """Parse a Ping / resource-subscription notification.

        The payload is a claim, not proof: callers must re-read the sale through
        :meth:`get_sale` before granting anything.
        """
        flat = _form_dict(raw_body)
        kind = (flat.get("resource_name") or EVENT_SALE).strip().lower()
        if kind not in EVENT_KINDS:
            raise PaymentProviderError(f"unsupported Gumroad resource {kind!r}")

        sale_id = flat.get("sale_id") or ""
        subscription_id = flat.get("subscription_id") or ""
        reference = (
            subscription_id
            if kind.startswith("subscription") or kind == EVENT_CANCELLATION
            else sale_id
        )
        if not reference:
            raise PaymentProviderError("webhook is missing sale_id/subscription_id")

        occurred_at = _epoch(
            flat.get("sale_timestamp")
            or flat.get("cancelled_at")
            or flat.get("ended_at")
            or flat.get("created_at")
        )
        # Stable across Gumroad's retries (which only bump retry_count), yet
        # distinct for a partial then a full refund of the same sale.
        suffix = flat.get("refunded") or ""
        occurrence = flat.get("charge_occurrence_count") or ""
        event_key = f"{kind}:{reference}:{occurred_at}:{suffix}:{occurrence}"

        return ProviderEvent(
            kind=kind,
            reference=reference,
            provider_status=kind,
            event_key=event_key,
            sale_id=sale_id,
            subscription_id=subscription_id,
            product_id=flat.get("product_id") or "",
            email=flat.get("email") or flat.get("user_email") or "",
            amount_usd=_as_float(flat.get("price")) / 100.0,
            currency=flat.get("currency") or "",
            custom_fields=_custom_fields(flat),
            url_params=_url_params(flat),
            recurring=_truthy(flat.get("is_recurring_charge")),
            test=_truthy(flat.get("test")),
            cancelled=_truthy(flat.get("cancelled")),
            ended_at=flat.get("ended_at") or "",
            occurred_at=occurred_at,
            raw={
                "resource_name": kind,
                "sale_id": sale_id,
                "subscription_id": subscription_id,
                "product_id": flat.get("product_id") or "",
                "email": flat.get("email") or flat.get("user_email") or "",
                "price": flat.get("price") or "",
                "currency": flat.get("currency") or "",
                "refunded": flat.get("refunded") or "",
                "disputed": flat.get("disputed") or "",
                "dispute_won": flat.get("dispute_won") or "",
                "cancelled": flat.get("cancelled") or "",
                "ended_at": flat.get("ended_at") or "",
                "occurred_at": occurred_at,
            },
        )

    def normalize_status(self, provider_status: str) -> str:
        key = str(provider_status or "").strip().lower()
        return _SALE_STATUS_MAP.get(key, STATUS_FAILED)

    # -- mapping ------------------------------------------------------------------
    def _sale_from_json(self, row: dict[str, Any]) -> ProviderSale:
        refunded = _truthy(row.get("refunded"))
        partially_refunded = _truthy(row.get("partially_refunded"))
        disputed = _truthy(row.get("disputed")) or _truthy(row.get("chargedback"))
        dispute_won = _truthy(row.get("dispute_won"))
        if refunded:
            provider_status = "refunded"
        elif disputed and not dispute_won:
            provider_status = "disputed"
        else:
            provider_status = "paid"
        return ProviderSale(
            reference=str(row.get("id") or row.get("sale_id") or ""),
            status=self.normalize_status(provider_status),
            provider_status=provider_status,
            amount_usd=_as_float(row.get("price")) / 100.0,
            currency=str(row.get("currency") or ""),
            product_id=str(row.get("product_id") or ""),
            permalink=str(row.get("product_permalink") or ""),
            email=str(row.get("email") or row.get("purchase_email") or ""),
            subscription_id=str(row.get("subscription_id") or ""),
            custom_fields={
                str(k): str(v) for k, v in (row.get("custom_fields") or {}).items() if v is not None
            },
            url_params={
                str(k): str(v) for k, v in (row.get("url_params") or {}).items() if v is not None
            },
            refunded=refunded,
            partially_refunded=partially_refunded,
            disputed=disputed,
            dispute_won=dispute_won,
            recurring=_truthy(row.get("recurring_charge"))
            or _truthy(row.get("is_recurring_billing")),
            test=_truthy(row.get("test")),
            occurred_at=_epoch(row.get("created_at")),
            raw={
                "refunded": refunded,
                "partially_refunded": partially_refunded,
                "disputed": disputed,
                "dispute_won": dispute_won,
                "quantity": row.get("quantity"),
            },
        )


# Kept for callers that want to build a checkout link without an instance.
def checkout_url(*, permalink: str, reference: str, email: str = "") -> str:
    return GumroadProvider().checkout_url(permalink=permalink, reference=reference, email=email)


__all__ = ["GumroadProvider", "checkout_url"]
