"""Billing — plans, managed-AI metering, Gumroad checkout/webhooks and routes.

All provider calls are faked; the normal suite never touches a real Gumroad
account, opens a checkout, or moves money.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import threading
from types import SimpleNamespace

import pytest

from app.api import billing as billing_api
from app.config import Settings, settings
from app.providers.payments.base import (
    EVENT_CANCELLATION,
    EVENT_DISPUTE,
    EVENT_DISPUTE_WON,
    EVENT_REFUND,
    EVENT_SALE,
    EVENT_SUBSCRIPTION_ENDED,
    EVENT_SUBSCRIPTION_RESTARTED,
    EVENT_SUBSCRIPTION_UPDATED,
    STATUS_AWAITING,
    STATUS_CANCELLED,
    STATUS_DISPUTED,
    STATUS_PAID,
    STATUS_PARTIALLY_PAID,
    STATUS_REFUNDED,
    PaymentProviderError,
    ProviderEvent,
    ProviderSale,
)
from app.repositories.billing import BillingProductRepo, CreditRepo, InvoiceRepo
from app.services.billing import (
    BillingError,
    BillingService,
    WebhookVerificationError,
    clear_billing_locks,
)
from tests.fakes import FakePocketBase, default_unique_fields
from tests.helpers import make_integration, make_member, make_project, make_req, make_user

# ---------------------------------------------------------------------------
# Fixtures & helpers
# ---------------------------------------------------------------------------


@pytest.fixture(autouse=True)
def _billing_on(monkeypatch):
    monkeypatch.setattr(settings, "billing_enabled", True)
    monkeypatch.setattr(settings, "billing_article_cost", 1)
    monkeypatch.setattr(settings, "billing_provider", "gumroad")
    monkeypatch.setattr(settings, "billing_checkout_cooldown_seconds", 0)
    monkeypatch.setattr(settings, "gumroad_access_token", "token")
    monkeypatch.setattr(settings, "gumroad_webhook_secret", "s3cret")
    monkeypatch.setattr(settings, "gumroad_checkout_base_url", "https://gumroad.com/l")
    monkeypatch.setattr(
        settings, "gumroad_checkout_reference_field", "Application Checkout Reference"
    )
    clear_billing_locks()
    yield
    clear_billing_locks()


def _pb() -> FakePocketBase:
    return FakePocketBase(default_unique_fields())


def _product(
    pb,
    code="cloud",
    name="Cloud",
    ptype="plan",
    credits=0,
    days=30,
    cents=4900,
    active=True,
    gumroad_product_id=None,
    gumroad_permalink=None,
):
    return BillingProductRepo(pb).create(
        {
            "code": code,
            "name": name,
            "type": ptype,
            "active": active,
            "priceCents": cents,
            "currency": "USD",
            "credits": credits,
            "planDays": days,
            "features": [],
            "sortOrder": 1,
            "gumroadProductId": f"prod-{code}"
            if gumroad_product_id is None
            else gumroad_product_id,
            "gumroadPermalink": code if gumroad_permalink is None else gumroad_permalink,
        }
    )


def _project(pb, *, byo: bool, user_id: str = "u1"):
    """A project owned by ``user_id``. ``byo`` adds an enabled LLM integration."""
    project = make_project(pb, slug="proj-a", name="A")
    make_member(pb, project["id"], user_id, role="owner")
    if byo:
        make_integration(pb, project["id"])  # category=llm, enabled=true
    return project


class FakeGumroad:
    """In-process stand-in for Gumroad's API and ping payloads."""

    name = "gumroad"

    def __init__(self, *, sale=None, sales=None):
        self.sale = sale
        self.sales = sales or {}
        self.checkouts: list[dict] = []

    def checkout_url(self, *, permalink, reference, email=""):
        self.checkouts.append({"permalink": permalink, "reference": reference, "email": email})
        return f"https://gumroad.com/l/{permalink}?wanted=true&reference={reference}&email={email}"

    async def find_sales(self, *, product_id="", email=""):
        return list(self.sales.values())

    async def get_sale(self, sale_id):
        if sale_id in self.sales:
            return self.sales[sale_id]
        if self.sale and self.sale.reference == sale_id:
            return self.sale
        raise PaymentProviderError("sale not found", retryable=False)

    def parse_webhook(self, raw_body):
        data = json.loads(raw_body)
        kind = data.get("kind", EVENT_SALE)
        sale_id = data.get("sale_id", "")
        subscription_id = data.get("subscription_id", "")
        reference = (
            subscription_id
            if kind.startswith("subscription") or kind == EVENT_CANCELLATION
            else sale_id
        )
        return ProviderEvent(
            kind=kind,
            reference=reference,
            provider_status=kind,
            event_key=data.get("event_key") or f"{kind}:{reference}",
            sale_id=sale_id,
            subscription_id=subscription_id,
            product_id=data.get("product_id", ""),
            email=data.get("email", ""),
            custom_fields=data.get("custom_fields", {}),
            url_params=data.get("url_params", {}),
            recurring=data.get("recurring", False),
            test=data.get("test", False),
            cancelled=data.get("cancelled", False),
            raw=data,
        )


def _sale(
    reference="sale-1",
    *,
    status=STATUS_PAID,
    amount=99.0,
    product_id="prod-cloud_ai",
    subscription_id="",
    refunded=False,
    partially_refunded=False,
    disputed=False,
    dispute_won=False,
    test=False,
):
    return ProviderSale(
        reference=reference,
        status=status,
        provider_status="paid" if status == STATUS_PAID else status,
        amount_usd=amount,
        product_id=product_id,
        subscription_id=subscription_id,
        refunded=refunded,
        partially_refunded=partially_refunded,
        disputed=disputed,
        dispute_won=dispute_won,
        test=test,
    )


def _seed_invoice(
    pb,
    *,
    user_id="u1",
    number="INV-TEST-1",
    reference="",
    token="tok-1",
    subscription="",
    credits=30,
    days=30,
    cents=9900,
    code="cloud_ai",
    name="Cloud + Managed AI",
    status=STATUS_AWAITING,
):
    if BillingProductRepo(pb).by_code(code) is None:
        _product(pb, code=code, name=name, credits=credits, days=days, cents=cents)
    return InvoiceRepo(pb).create(
        {
            "user": user_id,
            "invoiceNumber": number,
            "productCode": code,
            "productName": name,
            "productType": "plan",
            "priceCents": cents,
            "currency": "USD",
            "credits": credits,
            "planDays": days,
            "status": status,
            "provider": "gumroad",
            "providerReference": reference,
            "correlationToken": token,
            "gumroadSubscriptionId": subscription,
            "expectedAmountUsd": cents / 100.0,
            "paidAmountUsd": 0,
        }
    )


def _webhook(body: dict):
    return json.dumps(body).encode()


def _sale_event(sale_id="sale-1", **extra):
    return _webhook({"kind": EVENT_SALE, "sale_id": sale_id, **extra})


def _process(svc, body, secret="s3cret"):
    return asyncio.run(svc.process_webhook(body, {}, secret=secret))


# ---------------------------------------------------------------------------
# Configuration defaults (self-hosted must stay off)
# ---------------------------------------------------------------------------


def test_self_hosted_defaults_keep_billing_off():
    assert Settings.model_fields["billing_enabled"].default is False
    assert Settings.model_fields["billing_provider"].default == "gumroad"
    assert Settings.model_fields["gumroad_access_token"].default == ""
    assert Settings.model_fields["gumroad_webhook_secret"].default == ""


def test_billing_enabled_without_credentials_stays_off(monkeypatch):
    monkeypatch.setattr(settings, "gumroad_access_token", "")
    monkeypatch.setattr(settings, "gumroad_webhook_secret", "")
    svc = BillingService(_pb())
    assert svc.enabled is False
    assert svc.overview("u1")["billing_requested"] is True
    assert svc.overview("u1")["configured"] is False


# ---------------------------------------------------------------------------
# Metering: BYO unmetered, managed-AI only
# ---------------------------------------------------------------------------


def test_byo_project_is_unmetered():
    pb = _pb()
    project = _project(pb, byo=True)
    svc = BillingService(pb)
    assert svc.is_byo(project["id"]) is True
    assert svc.authorize_generation("u1", project["id"], "op1") is None
    assert svc.usage.by_operation("op1") is None
    assert svc.credit_balance("u1") == 0


def test_managed_project_consumes_credits_and_blocks_at_zero():
    pb = _pb()
    project = _project(pb, byo=False)
    svc = BillingService(pb)
    assert svc.is_byo(project["id"]) is False
    with pytest.raises(BillingError):
        svc.authorize_generation("u1", project["id"], "op0")

    CreditRepo(pb).append(user="u1", kind="grant", quantity=2, idempotency_key="g1")
    usage = svc.authorize_generation("u1", project["id"], "op1")
    assert usage["source"] == "credit"
    assert svc.credit_balance("u1") == 1
    svc.authorize_generation("u1", project["id"], "op2")
    assert svc.credit_balance("u1") == 0
    with pytest.raises(BillingError):
        svc.authorize_generation("u1", project["id"], "op3")


def test_reservation_is_idempotent_by_operation_key():
    pb = _pb()
    project = _project(pb, byo=False)
    CreditRepo(pb).append(user="u1", kind="grant", quantity=5, idempotency_key="g1")
    svc = BillingService(pb)
    first = svc.authorize_generation("u1", project["id"], "op1")
    again = svc.authorize_generation("u1", project["id"], "op1")
    assert first["id"] == again["id"]
    assert svc.credit_balance("u1") == 4


def test_release_refunds_a_managed_reservation():
    pb = _pb()
    project = _project(pb, byo=False)
    CreditRepo(pb).append(user="u1", kind="grant", quantity=2, idempotency_key="g1")
    svc = BillingService(pb)
    svc.authorize_generation("u1", project["id"], "op1")
    assert svc.credit_balance("u1") == 1
    svc.release("op1", reason="failed")
    assert svc.credit_balance("u1") == 2
    svc.release("op1")  # idempotent
    assert svc.credit_balance("u1") == 2


def test_retried_operation_after_release_is_charged_again():
    """A retry reuses the operationKey; it must not ride on the refunded debit."""
    pb = _pb()
    project = _project(pb, byo=False)
    CreditRepo(pb).append(user="u1", kind="grant", quantity=1, idempotency_key="g1")
    svc = BillingService(pb)
    svc.authorize_generation("u1", project["id"], "op1")
    svc.release("op1", reason="attempt failed")
    assert svc.credit_balance("u1") == 1

    second = svc.authorize_generation("u1", project["id"], "op1")
    assert second["metadata"]["attempt"] == 2
    assert svc.credit_balance("u1") == 0
    kinds = [row["kind"] for row in pb.collection("credit_transactions").get_full_list()]
    assert kinds.count("spend") == 2
    assert kinds.count("refund") == 1


def test_cross_process_overspend_is_backed_out(monkeypatch):
    """The debited balance is re-checked after the write (the worker process)."""
    pb = _pb()
    project = _project(pb, byo=False)
    CreditRepo(pb).append(user="u1", kind="grant", quantity=1, idempotency_key="g1")
    svc = BillingService(pb)
    balances = iter([1, -1])  # pre-flight says yes; the post-debit ledger says no
    monkeypatch.setattr(svc, "credit_balance", lambda user_id: next(balances))

    with pytest.raises(BillingError):
        svc.authorize_generation("u1", project["id"], "op1")

    assert svc.usage.by_operation("op1")["status"] == "released"
    kinds = sorted(row["kind"] for row in pb.collection("credit_transactions").get_full_list())
    assert kinds == ["grant", "refund", "spend"]


def test_concurrent_reservations_cannot_overspend_last_credit():
    pb = _pb()
    project = _project(pb, byo=False)
    CreditRepo(pb).append(user="u1", kind="grant", quantity=1, idempotency_key="g1")
    svc = BillingService(pb)
    results: list[str] = []

    def attempt(i: int) -> None:
        try:
            svc.authorize_generation("u1", project["id"], f"op{i}")
            results.append("ok")
        except BillingError:
            results.append("blocked")

    threads = [threading.Thread(target=attempt, args=(i,)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["blocked", "ok"]
    assert svc.credit_balance("u1") == 0


# ---------------------------------------------------------------------------
# Checkout
# ---------------------------------------------------------------------------


def test_checkout_creates_invoice_with_plan_snapshot_and_token(monkeypatch):
    pb = _pb()
    _product(pb, code="cloud_ai", name="Cloud + Managed AI", credits=30, days=30, cents=9900)
    provider = FakeGumroad()
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    invoice = asyncio.run(svc.create_checkout(make_user("u1"), "cloud_ai"))
    assert invoice["status"] == STATUS_AWAITING
    assert invoice["checkoutUrl"].startswith("https://gumroad.com/l/cloud_ai?wanted=true")
    assert invoice["priceCents"] == 9900
    assert invoice["planDays"] == 30
    assert invoice["credits"] == 30
    assert invoice["productType"] == "plan"
    assert invoice["provider"] == "gumroad"
    assert invoice["providerReference"] == ""
    assert len(invoice["correlationToken"]) >= 32
    assert provider.checkouts[0]["reference"] == invoice["correlationToken"]


def test_checkout_refuses_when_gumroad_is_not_configured(monkeypatch):
    monkeypatch.setattr(settings, "gumroad_access_token", "")
    pb = _pb()
    _product(pb, code="cloud")
    svc = BillingService(pb)
    with pytest.raises(BillingError):
        asyncio.run(svc.create_checkout(make_user("u1"), "cloud"))


def test_checkout_refuses_a_plan_not_linked_to_gumroad():
    pb = _pb()
    _product(pb, code="cloud", gumroad_permalink="", gumroad_product_id="")
    svc = BillingService(pb)
    with pytest.raises(BillingError):
        asyncio.run(svc.create_checkout(make_user("u1"), "cloud"))


def test_checkout_rejects_inactive_or_unknown_product(monkeypatch):
    pb = _pb()
    _product(pb, code="off", active=False)
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: FakeGumroad())
    svc = BillingService(pb)
    with pytest.raises(BillingError):
        asyncio.run(svc.create_checkout(make_user("u1"), "off"))
    with pytest.raises(BillingError):
        asyncio.run(svc.create_checkout(make_user("u1"), "nope"))


def test_recent_open_checkout_is_reused(monkeypatch):
    monkeypatch.setattr(settings, "billing_checkout_cooldown_seconds", 60)
    pb = _pb()
    _product(pb, code="cloud")
    provider = FakeGumroad()
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    first = asyncio.run(svc.create_checkout(make_user("u1"), "cloud"))
    second = asyncio.run(svc.create_checkout(make_user("u1"), "cloud"))
    assert first["id"] == second["id"]
    assert first["correlationToken"] == second["correlationToken"]
    assert len(provider.checkouts) == 1


# ---------------------------------------------------------------------------
# Webhook fulfilment
# ---------------------------------------------------------------------------


def test_valid_sale_activates_plan_and_grants_credits_exactly_once(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-1")
    provider = FakeGumroad(sale=_sale("sale-1"))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    body = _sale_event(
        custom_fields={"Application Checkout Reference": "tok-1"},
        url_params={"reference": "tok-1"},
    )

    assert _process(svc, body) == "ok"
    assert CreditRepo(pb).balance("u1") == 30
    plan = svc.current_plan("u1")
    assert plan and plan["planName"] == "Cloud + Managed AI"
    stored = InvoiceRepo(pb).get(invoice["id"])
    assert stored["status"] == STATUS_PAID
    assert stored["providerReference"] == "sale-1"

    # Same event again → duplicate, no double grant.
    assert _process(svc, body) == "duplicate"
    assert CreditRepo(pb).balance("u1") == 30
    assert len(pb.collection("billing_entitlements").get_full_list()) == 1

    # A different event key for the same sale still cannot double-grant.
    again = _sale_event(
        custom_fields={"Application Checkout Reference": "tok-1"}, event_key="sale-again"
    )
    assert _process(svc, again) == "ok"
    assert CreditRepo(pb).balance("u1") == 30
    assert len(pb.collection("billing_entitlements").get_full_list()) == 1


def test_webhook_url_param_can_correlate_without_custom_field(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-url")
    provider = FakeGumroad(sale=_sale("sale-1"))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    assert _process(svc, _sale_event(url_params={"reference": "tok-url"})) == "ok"
    assert CreditRepo(pb).balance("u1") == 30


def test_webhook_requires_the_shared_secret(monkeypatch):
    pb = _pb()
    _seed_invoice(pb)
    provider = FakeGumroad(sale=_sale("sale-1"))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    with pytest.raises(WebhookVerificationError):
        _process(
            svc,
            _sale_event(custom_fields={"Application Checkout Reference": "tok-1"}),
            "wrong",
        )
    assert CreditRepo(pb).balance("u1") == 0


def test_test_ping_grants_nothing(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-1")
    provider = FakeGumroad(sale=_sale("sale-1", test=True))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    body = _sale_event(custom_fields={"Application Checkout Reference": "tok-1"}, test=True)
    assert _process(svc, body) == "test"
    assert CreditRepo(pb).balance("u1") == 0
    assert svc.current_plan("u1") is None


def test_wrong_product_does_not_fulfil(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-1")
    provider = FakeGumroad(sale=_sale("sale-1", product_id="prod-something-else"))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    body = _sale_event(custom_fields={"Application Checkout Reference": "tok-1"})
    assert _process(svc, body) == "mismatch"
    assert CreditRepo(pb).balance("u1") == 0
    assert InvoiceRepo(pb).get(invoice["id"])["status"] == STATUS_DISPUTED


def test_wrong_amount_does_not_fulfil(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-1", cents=9900)
    provider = FakeGumroad(sale=_sale("sale-1", amount=10.0))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    body = _sale_event(custom_fields={"Application Checkout Reference": "tok-1"})
    assert _process(svc, body) == "mismatch"
    assert CreditRepo(pb).balance("u1") == 0
    assert svc.current_plan("u1") is None
    assert InvoiceRepo(pb).get(invoice["id"])["status"] == STATUS_DISPUTED


def test_unknown_reference_is_acknowledged_without_grant(monkeypatch):
    pb = _pb()
    provider = FakeGumroad(sale=_sale("sale-unknown"))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    assert _process(svc, _sale_event("sale-unknown")) == "unknown"
    assert CreditRepo(pb).balance("u1") == 0


def test_api_verification_failure_asks_for_a_retry(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-1")

    class DownProvider(FakeGumroad):
        async def get_sale(self, sale_id):
            raise PaymentProviderError("gumroad down", retryable=True)

    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: DownProvider())
    svc = BillingService(pb)
    with pytest.raises(PaymentProviderError):
        _process(svc, _sale_event(custom_fields={"Application Checkout Reference": "tok-1"}))
    assert CreditRepo(pb).balance("u1") == 0


def test_reconcile_recovers_after_a_missed_webhook(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, reference="sale-1", token="")
    provider = FakeGumroad(sale=_sale("sale-1"))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    reconciled = asyncio.run(svc.reconcile_invoice(invoice))
    assert reconciled["status"] == STATUS_PAID
    assert CreditRepo(pb).balance("u1") == 30
    assert svc.current_plan("u1") is not None
    asyncio.run(svc.reconcile_invoice(reconciled))
    assert CreditRepo(pb).balance("u1") == 30
    assert len(pb.collection("billing_entitlements").get_full_list()) == 1


def test_reconcile_finds_a_lost_ping_by_correlation_token(monkeypatch):
    """No sale id yet (ping lost) → match the product's newest sales by token."""
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-lost")
    sale = _sale("sale-lost")
    sale.url_params = {"reference": "tok-lost"}
    unrelated = _sale("sale-other")
    unrelated.url_params = {"reference": "someone-else"}
    provider = FakeGumroad(sales={"sale-lost": sale, "sale-other": unrelated})
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    reconciled = asyncio.run(svc.reconcile_invoice(invoice))
    assert reconciled["status"] == STATUS_PAID
    assert reconciled["providerReference"] == "sale-lost"
    assert CreditRepo(pb).balance("u1") == 30


def test_reconcile_leaves_an_unmatched_invoice_open(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-lost")
    provider = FakeGumroad(sales={"sale-other": _sale("sale-other")})
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    reconciled = asyncio.run(svc.reconcile_invoice(invoice))
    assert reconciled["status"] == STATUS_AWAITING
    assert CreditRepo(pb).balance("u1") == 0


# ---------------------------------------------------------------------------
# Subscription lifecycle
# ---------------------------------------------------------------------------


def _fulfil(monkeypatch, pb, *, subscription="sub-1", token="tok-1", sale="sale-1"):
    provider = FakeGumroad(sale=_sale(sale, subscription_id=subscription))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    svc = BillingService(pb)
    body = _sale_event(
        sale,
        custom_fields={"Application Checkout Reference": token},
        url_params={"reference": token},
    )
    assert _process(svc, body) == "ok"
    return svc, provider


def test_refund_revokes_access_and_reverses_credits(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-1")
    svc, provider = _fulfil(monkeypatch, pb)
    provider.sale = _sale("sale-1", subscription_id="sub-1", refunded=True, status=STATUS_REFUNDED)
    body = _webhook({"kind": EVENT_REFUND, "sale_id": "sale-1"})
    assert _process(svc, body) == "refunded"
    assert InvoiceRepo(pb).get(invoice["id"])["status"] == STATUS_REFUNDED
    assert svc.current_plan("u1") is None
    assert CreditRepo(pb).balance("u1") == 0


def test_partial_refund_does_not_revoke_access(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-1")
    svc, provider = _fulfil(monkeypatch, pb)
    provider.sale = _sale("sale-1", subscription_id="sub-1", partially_refunded=True)
    body = _webhook({"kind": EVENT_REFUND, "sale_id": "sale-1"})
    assert _process(svc, body) == "partial_refund"
    assert InvoiceRepo(pb).get(invoice["id"])["status"] == STATUS_DISPUTED
    assert svc.current_plan("u1") is not None
    assert CreditRepo(pb).balance("u1") == 30


def test_dispute_suspends_and_dispute_won_restores(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-1")
    svc, provider = _fulfil(monkeypatch, pb)
    expiry = svc.current_plan("u1")["expiresAt"]

    provider.sale = _sale("sale-1", subscription_id="sub-1", disputed=True, status=STATUS_DISPUTED)
    assert _process(svc, _webhook({"kind": EVENT_DISPUTE, "sale_id": "sale-1"})) == "disputed"
    assert svc.current_plan("u1") is None

    provider.sale = _sale("sale-1", subscription_id="sub-1", disputed=True, dispute_won=True)
    assert (
        _process(svc, _webhook({"kind": EVENT_DISPUTE_WON, "sale_id": "sale-1"})) == "dispute_won"
    )
    plan = svc.current_plan("u1")
    assert plan is not None
    assert plan["expiresAt"][:19] == expiry[:19]


def test_cancellation_keeps_access_until_period_end(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-1")
    svc, _ = _fulfil(monkeypatch, pb)
    body = _webhook({"kind": EVENT_CANCELLATION, "subscription_id": "sub-1", "cancelled": True})
    assert _process(svc, body) == "cancelled"
    assert svc.current_plan("u1") is not None  # paid time is not taken away
    stored = InvoiceRepo(pb).get(invoice["id"])
    assert stored["metadata"]["cancelAtPeriodEnd"] is True


def test_subscription_ended_revokes_and_restart_restores(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-1")
    svc, _ = _fulfil(monkeypatch, pb)

    assert (
        _process(svc, _webhook({"kind": EVENT_SUBSCRIPTION_ENDED, "subscription_id": "sub-1"}))
        == "ended"
    )
    assert svc.current_plan("u1") is None

    assert (
        _process(svc, _webhook({"kind": EVENT_SUBSCRIPTION_RESTARTED, "subscription_id": "sub-1"}))
        == "restarted"
    )
    assert svc.current_plan("u1") is not None


def test_subscription_update_is_recorded_without_guessing(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, token="tok-1")
    svc, _ = _fulfil(monkeypatch, pb)
    assert (
        _process(svc, _webhook({"kind": EVENT_SUBSCRIPTION_UPDATED, "subscription_id": "sub-1"}))
        == "updated"
    )
    stored = InvoiceRepo(pb).get(invoice["id"])
    assert stored["metadata"]["subscriptionUpdatedAt"]
    assert svc.current_plan("u1") is not None


def test_renewal_creates_an_invoice_and_extends_the_plan(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-1")
    svc, provider = _fulfil(monkeypatch, pb)
    first_expiry = svc.current_plan("u1")["expiresAt"]
    assert CreditRepo(pb).balance("u1") == 30

    provider.sale = _sale("sale-2", subscription_id="sub-1")
    renewal = _sale_event(
        "sale-2",
        subscription_id="sub-1",
        recurring=True,
        custom_fields={"Application Checkout Reference": "tok-1"},
    )
    assert _process(svc, renewal) == "renewed"
    assert CreditRepo(pb).balance("u1") == 60
    assert svc.current_plan("u1")["expiresAt"] > first_expiry
    paid = [i for i in InvoiceRepo(pb).list_for_user("u1") if i["status"] == STATUS_PAID]
    assert len(paid) == 2
    assert len(pb.collection("billing_entitlements").get_full_list()) == 2

    # A retry of the same renewal must not grant a third time.
    assert _process(svc, renewal) == "duplicate"
    assert CreditRepo(pb).balance("u1") == 60


# ---------------------------------------------------------------------------
# Routes & webhook security
# ---------------------------------------------------------------------------


def test_overview_route_renders_plan_catalog():
    pb = _pb()
    _product(pb, code="cloud", name="Cloud")
    _product(pb, code="cloud_ai", name="Cloud + Managed AI", credits=30, cents=9900)
    req = make_req(pb, make_user("u1"), "p1")
    resp = billing_api.billing_overview(req)
    body = resp.body.decode()
    assert resp.status_code == 200
    assert "Cloud" in body
    assert "No active plan" in body
    assert "via Gumroad" in body


def test_overview_renders_disabled_state(monkeypatch):
    monkeypatch.setattr(settings, "billing_enabled", False)
    pb = _pb()
    req = make_req(pb, make_user("u1"), "p1")
    body = billing_api.billing_overview(req).body.decode()
    assert "Billing is turned off" in body


def test_overview_renders_setup_when_enabled_without_credentials(monkeypatch):
    monkeypatch.setattr(settings, "gumroad_access_token", "")
    pb = _pb()
    req = make_req(pb, make_user("u1"), "p1")
    body = billing_api.billing_overview(req).body.decode()
    assert "Payment provider not configured" in body
    assert "GUMROAD_ACCESS_TOKEN" in body


def test_checkout_route_redirects_to_gumroad(monkeypatch):
    pb = _pb()
    _product(pb, code="cloud")
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: FakeGumroad())
    req = make_req(pb, make_user("u1"), "p1")
    resp = asyncio.run(billing_api.billing_checkout(req, product_code="cloud"))
    assert resp.headers.get("HX-Redirect", "").startswith("https://gumroad.com/l/cloud")


def test_checkout_route_rejects_unknown_product(monkeypatch):
    pb = _pb()
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: FakeGumroad())
    req = make_req(pb, make_user("u1"), "p1")
    resp = asyncio.run(billing_api.billing_checkout(req, product_code="ghost"))
    events = json.loads(resp.headers["HX-Trigger"])
    assert events["show-toast"]["type"] == "error"


def test_invoice_detail_is_owner_scoped():
    pb = _pb()
    invoice = _seed_invoice(pb, user_id="u1")
    req = make_req(pb, make_user("u1"), "p1")
    assert billing_api.invoice_detail(req, invoice["id"]).status_code == 200
    req2 = make_req(pb, make_user("u2"), "p1")
    body = billing_api.invoice_detail(req2, invoice["id"]).body.decode()
    assert "Invoice not found" in body


class _Req:
    def __init__(self, pb, raw, headers=None, secret=""):
        self.state = SimpleNamespace(pb=pb)
        self.headers = headers or {}
        self._raw = raw
        self.query_params = {"secret": secret} if secret else {}

    async def body(self):
        return self._raw


def test_webhook_route_rejects_bad_secret():
    pb = _pb()
    raw = _sale_event("sale-1")
    assert asyncio.run(billing_api.gumroad_webhook(_Req(pb, raw), secret="bad")).status_code == 401


def test_webhook_route_accepts_secret_and_activates_plan(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-1")
    provider = FakeGumroad(sale=_sale("sale-1"))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    raw = _sale_event(custom_fields={"Application Checkout Reference": "tok-1"})
    resp = asyncio.run(billing_api.gumroad_webhook(_Req(pb, raw), secret="s3cret"))
    assert resp.status_code == 200
    assert CreditRepo(pb).balance("u1") == 30
    assert BillingService(pb).current_plan("u1") is not None


def test_webhook_route_returns_503_when_api_verification_is_down(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-1")

    class DownProvider(FakeGumroad):
        async def get_sale(self, sale_id):
            raise PaymentProviderError("down", retryable=True)

    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: DownProvider())
    raw = _sale_event(custom_fields={"Application Checkout Reference": "tok-1"})
    resp = asyncio.run(billing_api.gumroad_webhook(_Req(pb, raw), secret="s3cret"))
    assert resp.status_code == 503


def test_checkout_return_does_not_grant_from_query_params(monkeypatch):
    pb = _pb()
    invoice = _seed_invoice(pb, reference="sale-1", token="")
    provider = FakeGumroad(sale=_sale("sale-1", status=STATUS_AWAITING, amount=99.0))
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    req = make_req(pb, make_user("u1"), "p1")
    resp = asyncio.run(billing_api.billing_return(req, invoice=invoice["invoiceNumber"]))
    assert resp.status_code == 200
    assert CreditRepo(pb).balance("u1") == 0
    assert BillingService(pb).current_plan("u1") is None
    assert "Waiting for confirmation" in resp.body.decode()


def test_return_page_renders_when_invoice_unknown():
    pb = _pb()
    req = make_req(pb, make_user("u1"), "p1")
    body = asyncio.run(billing_api.billing_return(req, invoice="INV-NOPE")).body.decode()
    assert "could not find that payment" in body


def test_return_page_without_invoice_settles_the_newest_open_invoice(monkeypatch):
    """Gumroad links buyers back to a fixed URL, so the invoice number is absent."""
    pb = _pb()
    _seed_invoice(pb, token="tok-1")
    sale = _sale("sale-1", amount=99.0)
    sale.url_params = {"reference": "tok-1"}
    provider = FakeGumroad(sales={"sale-1": sale})
    monkeypatch.setattr("app.services.billing.get_payment_provider", lambda name: provider)
    req = make_req(pb, make_user("u1"), "p1")
    body = asyncio.run(billing_api.billing_return(req)).body.decode()
    assert "Payment confirmed" in body
    assert BillingService(pb).current_plan("u1") is not None


def test_return_page_without_invoice_leaves_an_unpaid_invoice_pending(monkeypatch):
    pb = _pb()
    _seed_invoice(pb, token="tok-1")
    monkeypatch.setattr(
        "app.services.billing.get_payment_provider", lambda name: FakeGumroad(sales={})
    )
    req = make_req(pb, make_user("u1"), "p1")
    body = asyncio.run(billing_api.billing_return(req)).body.decode()
    assert "Waiting for confirmation" in body
    assert BillingService(pb).current_plan("u1") is None


# ---------------------------------------------------------------------------
# Enforcement through the write routes
# ---------------------------------------------------------------------------


def test_byo_write_is_unmetered_and_has_no_billing_payload():
    from app.api import projects as P
    from tests.helpers import make_topic

    pb = _pb()
    project = _project(pb, byo=True)
    topic = make_topic(pb, project["id"])
    req = make_req(pb, make_user("u1"), project["id"])
    P.write_topic(req, project["id"], topic["id"])

    job = pb.collection("jobs").get_full_list()[0]
    assert "billingKey" not in job["payload"]
    assert BillingService(pb).usage.by_operation(f"write:article:{topic['id']}") is None


def test_managed_write_reserves_and_paywalls_at_zero():
    from app.api import projects as P
    from tests.helpers import make_topic

    pb = _pb()
    project = _project(pb, byo=False)
    topic = make_topic(pb, project["id"])
    req = make_req(pb, make_user("u1"), project["id"])

    # No managed-AI credits → paywall, no job.
    resp = P.write_topic(req, project["id"], topic["id"])
    assert json.loads(resp.headers["HX-Trigger"])["show-toast"]["type"] == "error"
    assert pb.collection("jobs").get_full_list() == []

    # Grant credit → reserved and annotated.
    CreditRepo(pb).append(user="u1", kind="grant", quantity=1, idempotency_key="g1")
    P.write_topic(req, project["id"], topic["id"])
    job = pb.collection("jobs").get_full_list()[0]
    assert job["payload"]["billingKey"] == f"write:article:{topic['id']}"
    assert BillingService(pb).credit_balance("u1") == 0


def test_cancel_topic_releases_the_reservation():
    from app.api import projects as P
    from tests.helpers import make_topic

    pb = _pb()
    project = _project(pb, byo=False)
    CreditRepo(pb).append(user="u1", kind="grant", quantity=1, idempotency_key="g1")
    topic = make_topic(pb, project["id"])
    req = make_req(pb, make_user("u1"), project["id"])
    P.write_topic(req, project["id"], topic["id"])
    assert BillingService(pb).credit_balance("u1") == 0

    P.cancel_topic(req, project["id"], topic["id"])
    assert BillingService(pb).credit_balance("u1") == 1
