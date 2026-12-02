"""Gumroad adapter — checkout links, ping parsing, API mapping, signatures.

Everything here is offline: HTTP is monkeypatched and no real sale is made.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

import pytest

from app.config import settings
from app.providers.payments.base import (
    EVENT_CANCELLATION,
    EVENT_REFUND,
    EVENT_SALE,
    EVENT_SUBSCRIPTION_ENDED,
    STATUS_PAID,
    STATUS_REFUNDED,
    BillingConfigError,
    PaymentProviderError,
)
from app.providers.payments.gumroad import GumroadProvider, _form_dict
from app.services.billing import BillingService


@pytest.fixture(autouse=True)
def _gumroad(monkeypatch):
    monkeypatch.setattr(settings, "gumroad_access_token", "token")
    monkeypatch.setattr(settings, "gumroad_webhook_secret", "s3cret")
    monkeypatch.setattr(settings, "gumroad_checkout_base_url", "https://gumroad.com/l")
    monkeypatch.setattr(
        settings, "gumroad_checkout_reference_field", "Application Checkout Reference"
    )


# ---------------------------------------------------------------------------
# Checkout URL
# ---------------------------------------------------------------------------


def test_checkout_url_carries_reference_and_custom_field():
    url = GumroadProvider().checkout_url(
        permalink="ezdistro-cloud", reference="tok-123", email="a@example.com"
    )
    assert url.startswith("https://gumroad.com/l/ezdistro-cloud?")
    assert "wanted=true" in url
    assert "reference=tok-123" in url
    # Space in the field name is %20, matching the literal custom-field name.
    assert "Application%20Checkout%20Reference=tok-123" in url
    assert "email=a%40example.com" in url


def test_checkout_url_requires_a_permalink():
    with pytest.raises(BillingConfigError):
        GumroadProvider().checkout_url(permalink="  ", reference="tok")


def test_checkout_url_requires_api_token(monkeypatch):
    monkeypatch.setattr(settings, "gumroad_access_token", "")
    with pytest.raises(BillingConfigError):
        asyncio.run(GumroadProvider().get_sale("sale-1"))


# ---------------------------------------------------------------------------
# Ping parsing
# ---------------------------------------------------------------------------


def _ping(**fields) -> bytes:
    return urlencode(fields).encode()


def test_parse_sale_ping_reads_custom_fields_and_url_params():
    body = _ping(
        resource_name=EVENT_SALE,
        sale_id="sale-1",
        product_id="prod-1",
        email="buyer@example.com",
        price="9900",
        currency="usd",
        is_recurring_charge="true",
        sale_timestamp="2026-11-22T10:00:00Z",
        **{
            "custom_fields[Application Checkout Reference]": "tok-123",
            "url_params[reference]": "tok-123",
        },
    )
    event = GumroadProvider().parse_webhook(body)
    assert event.kind == EVENT_SALE
    assert event.reference == "sale-1"
    assert event.amount_usd == 99.0
    assert event.custom_fields["Application Checkout Reference"] == "tok-123"
    assert event.url_params["reference"] == "tok-123"
    assert event.recurring is True
    assert event.test is False


def test_parse_sale_ping_accepts_top_level_custom_field_mirror():
    body = _ping(
        resource_name=EVENT_SALE,
        sale_id="sale-1",
        price="4900",
        **{"Application Checkout Reference": "tok-456"},
    )
    event = GumroadProvider().parse_webhook(body)
    assert event.custom_fields["Application Checkout Reference"] == "tok-456"


def test_parse_refund_and_subscription_pings():
    refund = GumroadProvider().parse_webhook(
        _ping(resource_name=EVENT_REFUND, sale_id="sale-1", refunded="true", price="9900")
    )
    assert refund.kind == EVENT_REFUND
    assert refund.reference == "sale-1"

    ended = GumroadProvider().parse_webhook(
        _ping(resource_name=EVENT_SUBSCRIPTION_ENDED, subscription_id="sub-1", ended_at="x")
    )
    assert ended.reference == "sub-1"

    cancelled = GumroadProvider().parse_webhook(
        _ping(resource_name=EVENT_CANCELLATION, subscription_id="sub-1", cancelled="true")
    )
    assert cancelled.cancelled is True


def test_parse_accepts_json_bodies_defensively():
    body = json.dumps({"resource_name": EVENT_SALE, "sale_id": "s1", "price": 100}).encode()
    event = GumroadProvider().parse_webhook(body)
    assert event.reference == "s1"
    assert event.amount_usd == 1.0


def test_parse_rejects_unknown_resource_and_missing_reference():
    with pytest.raises(PaymentProviderError):
        GumroadProvider().parse_webhook(_ping(resource_name="nope", sale_id="s1"))
    with pytest.raises(PaymentProviderError):
        GumroadProvider().parse_webhook(_ping(resource_name=EVENT_SALE))


def test_form_dict_rejects_non_utf8():
    with pytest.raises(PaymentProviderError):
        _form_dict(b"\xff\xfe")


# ---------------------------------------------------------------------------
# API mapping
# ---------------------------------------------------------------------------


def test_get_sale_maps_v2_fields(monkeypatch):
    payload = {
        "success": True,
        "sale": {
            "id": "sale-1",
            "email": "buyer@example.com",
            "price": 9900,
            "currency": "usd",
            "product_id": "prod-1",
            "product_permalink": "ezdistro-cloud",
            "subscription_id": "sub-1",
            "refunded": False,
            "partially_refunded": True,
            "disputed": False,
            "dispute_won": False,
            "custom_fields": {"Application Checkout Reference": "tok-123"},
            "url_params": {"reference": "tok-123"},
            "created_at": "2026-11-22T10:00:00Z",
        },
    }

    async def fake_get(self, path, params=None):
        assert path == "/sales/sale-1"
        return payload

    monkeypatch.setattr(GumroadProvider, "_get", fake_get)
    sale = asyncio.run(GumroadProvider().get_sale("sale-1"))
    assert sale.reference == "sale-1"
    assert sale.status == STATUS_PAID
    assert sale.amount_usd == 99.0
    assert sale.product_id == "prod-1"
    assert sale.subscription_id == "sub-1"
    assert sale.partially_refunded is True
    assert sale.url_params["reference"] == "tok-123"
    assert sale.custom_fields["Application Checkout Reference"] == "tok-123"


def test_get_sale_maps_full_refund(monkeypatch):
    async def fake_get(self, path, params=None):
        return {"success": True, "sale": {"id": "sale-1", "price": 9900, "refunded": True}}

    monkeypatch.setattr(GumroadProvider, "_get", fake_get)
    sale = asyncio.run(GumroadProvider().get_sale("sale-1"))
    assert sale.status == STATUS_REFUNDED
    assert sale.refunded is True


def test_provider_errors_are_classified(monkeypatch):
    class Response:
        status_code = 429

        def json(self):
            return {}

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def get(self, *a, **kw):
            return Response()

    monkeypatch.setattr("app.providers.payments.gumroad.httpx.AsyncClient", lambda **kw: Client())
    with pytest.raises(PaymentProviderError) as exc:
        asyncio.run(GumroadProvider().get_sale("sale-1"))
    assert exc.value.retryable is True


# ---------------------------------------------------------------------------
# Webhook authentication
# ---------------------------------------------------------------------------


def test_url_secret_is_required_and_constant_time():
    service = BillingService(pb=object())
    assert service._webhook_authorized(b"x", {}, "s3cret") is True
    assert service._webhook_authorized(b"x", {}, "wrong") is False
    assert service._webhook_authorized(b"x", {}, "") is False


def test_missing_secret_setting_rejects_everything(monkeypatch):
    monkeypatch.setattr(settings, "gumroad_webhook_secret", "")
    service = BillingService(pb=object())
    assert service._webhook_authorized(b"x", {}, "") is False


def test_optional_gumroad_signature_is_verified():
    body = b"resource_name=sale&sale_id=s1"
    timestamp = str(int(time.time()))
    digest = hmac.new(b"s3cret", f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()
    header = f"t={timestamp},v1={digest}"
    service = BillingService(pb=object())
    assert service._webhook_authorized(body, {"X-Gumroad-Signature": header}, "") is True
    assert service._webhook_authorized(body, {"X-Gumroad-Signature": "t=1,v1=bad"}, "") is False


def test_stale_signature_is_rejected():
    body = b"a=b"
    old = str(int(time.time()) - 10_000)
    digest = hmac.new(b"s3cret", f"{old}.".encode() + body, hashlib.sha256).hexdigest()
    service = BillingService(pb=object())
    assert (
        service._webhook_authorized(body, {"X-Gumroad-Signature": f"t={old},v1={digest}"}, "")
        is False
    )
