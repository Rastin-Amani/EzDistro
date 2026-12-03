"""Billing — overview, hosted checkout, invoices, and the Gumroad webhook.

Mutations are HTMX POSTs (see app/utils.py helpers). The webhook is a plain
public POST (no HX-Request), authenticated by the local URL secret or Gumroad's
opt-in ping signature.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, Response
from structlog import get_logger

from app.api.deps import require_hx, require_user
from app.api.errors import hx_error, page_guard
from app.providers.payments.base import BillingConfigError, PaymentProviderError
from app.services.billing import BillingError, BillingService, WebhookVerificationError
from app.templates import templates
from app.utils import error_response

router = APIRouter()
logger = get_logger("app.api.billing")

# Pings are small urlencoded forms; anything larger is rejected.
_MAX_WEBHOOK_BYTES = 64 * 1024


def _billing(request: Request) -> BillingService:
    return BillingService(request.state.pb)


def _invoice_for(request: Request, invoice_id: str) -> dict[str, Any] | None:
    """Invoice the current user owns (admins may view any)."""
    user = require_user(request)
    invoice = _billing(request).invoices.get(invoice_id)
    if not invoice:
        return None
    if str(invoice.get("user") or "") != str(user.get("id") or "") and user.get("role") != "admin":
        return None
    return invoice


# ---------------------------------------------------------------------------
# Overview
# ---------------------------------------------------------------------------
@router.get("/billing", response_class=HTMLResponse)
@page_guard("Something went wrong loading billing — please try again.")
def billing_overview(request: Request):
    user = require_user(request)
    service = _billing(request)
    overview = service.overview(str(user.get("id") or ""))
    return templates.TemplateResponse(
        request,
        "pages/billing/overview.html",
        {
            "title": ("Billing"),
            "overview": overview,
            "products": overview["products"],
            "invoices": overview["invoices"],
            "configured": overview["configured"],
        },
    )


# ---------------------------------------------------------------------------
# Checkout
# ---------------------------------------------------------------------------
@router.post("/billing/checkout")
@hx_error("Could not start the payment")
async def billing_checkout(request: Request, product_code: str = Form("")):
    require_hx(request)
    user = require_user(request)
    service = _billing(request)
    try:
        invoice = await service.create_checkout(user, product_code)
    except BillingError as exc:
        # Expected, user-facing — 200 + toast so HTMX renders it cleanly.
        return error_response(str(exc))

    url = str(invoice.get("checkoutUrl") or "")
    if not url:
        return error_response("The payment page could not be opened. Please try again.")
    logger.info("billing.redirecting", invoice=invoice.get("id"))
    # Gumroad hosts checkout; the browser leaves our app for its product page.
    return Response(status_code=200, headers={"HX-Redirect": url})


# ---------------------------------------------------------------------------
# Checkout return + invoice status
# ---------------------------------------------------------------------------
async def _reconcile_newest_open(service: BillingService, user_id: str) -> dict[str, Any] | None:
    """Settle the newest open invoice of a user who came back from Gumroad.

    Gumroad links buyers back to a fixed per-product URL, so that link cannot
    carry the invoice number: the invoice just paid is the newest open one.
    """
    newest: dict[str, Any] | None = None
    for candidate in service.invoices.list_open_for_user(user_id)[:5]:
        settled = await service.reconcile_invoice(candidate)
        if settled.get("status") not in ("pending", "awaiting_payment"):
            return settled
        newest = newest or settled
    return newest


@router.get("/billing/checkout/return", response_class=HTMLResponse)
@page_guard("Something went wrong confirming your payment — please try again.")
async def billing_return(request: Request, invoice: str = ""):
    """Landing page after checkout. Never trusts query params for entitlement —
    the invoice is reconciled against Gumroad and its stored state shown."""
    user = require_user(request)
    service = _billing(request)
    user_id = str(user.get("id") or "")
    record = service.invoices.by_number(invoice) if invoice else None
    if record and (str(record.get("user") or "") == user_id or user.get("role") == "admin"):
        if record.get("status") in ("pending", "awaiting_payment", "partially_paid"):
            record = await service.reconcile_invoice(record)
    else:
        record = None
    if record is None:
        record = await _reconcile_newest_open(service, user_id)
    return templates.TemplateResponse(
        request,
        "pages/billing/return.html",
        {"title": ("Payment status"), "invoice": record},
    )


@router.get("/billing/invoices/{invoice_id}", response_class=HTMLResponse)
@page_guard("Something went wrong loading the invoice — please try again.")
def invoice_detail(request: Request, invoice_id: str):
    invoice = _invoice_for(request, invoice_id)
    return templates.TemplateResponse(
        request,
        "pages/billing/invoice.html",
        {"title": ("Invoice"), "invoice": invoice},
    )


@router.post("/billing/invoices/{invoice_id}/check")
@hx_error("Could not check the payment status")
async def invoice_check(request: Request, invoice_id: str):
    require_hx(request)
    invoice = _invoice_for(request, invoice_id)
    if not invoice:
        from app.utils import error_response

        return error_response("Invoice not found")
    service = _billing(request)
    if invoice.get("status") in ("pending", "awaiting_payment", "partially_paid"):
        invoice = await service.reconcile_invoice(invoice)
    return templates.TemplateResponse(
        request, "pages/billing/_invoice_card.html", {"invoice": invoice}
    )


# ---------------------------------------------------------------------------
# Webhook (public — added to PUBLIC_PATHS in app/middleware.py)
# ---------------------------------------------------------------------------
@router.post("/api/webhooks/gumroad")
@router.post("/api/gumroad/webhook")
async def gumroad_webhook(request: Request, secret: str = ""):
    raw = await request.body()
    if len(raw) > _MAX_WEBHOOK_BYTES:
        return JSONResponse({"status": "error", "detail": "payload too large"}, status_code=413)

    headers = {k: v for k, v in request.headers.items()}
    service = BillingService(request.state.pb)
    try:
        outcome = await service.process_webhook(raw, headers, secret=secret)
    except WebhookVerificationError:
        logger.warning("billing.webhook_secret_failed")
        return JSONResponse({"status": "error", "detail": "invalid secret"}, status_code=401)
    except PaymentProviderError as exc:
        if exc.retryable:
            # Authoritative verification unavailable → ask Gumroad to retry.
            logger.warning("billing.webhook_retry", error=str(exc))
            return JSONResponse({"status": "retry"}, status_code=503)
        # Malformed/unknown-reference payload: retrying cannot fix it.
        logger.warning("billing.webhook_rejected", error=str(exc))
        return JSONResponse({"status": "error", "detail": "invalid payload"}, status_code=400)
    except BillingConfigError:
        logger.error("billing.webhook_unconfigured")
        return JSONResponse({"status": "error", "detail": "unconfigured"}, status_code=500)
    return JSONResponse({"status": "ok", "outcome": outcome}, status_code=200)


__all__ = ["router"]
