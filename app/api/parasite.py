"""Parasite routes — scope-first promotion, connections, scheduling, publishing.

A browser navigation (OAuth connect/callback) returns a redirect with a flag;
HTMX mutations answer with the shared response helpers. Publication records
real platform ids and URLs; nothing here equates publishing with ranking.
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.api.deps import (
    current_user,
    require_hx,
    require_project_access,
    require_project_role,
    safe_bool,
    safe_str,
)
from app.api.errors import hx_error
from app.domain import distribution as dist
from app.domain import parasite as para
from app.repositories.distribution import (
    DistributionCampaignRepo,
    DistributionOpportunityRepo,
)
from app.repositories.integrations import IntegrationRepo
from app.repositories.jobs import JobRepo, now_utc, pb_dt
from app.services import parasite as service
from app.utils import error_response, navigate_response, success_response

router = APIRouter()


def _campaign(request: Request, project_id: str, campaign_id: str) -> dict[str, Any] | None:
    row = DistributionCampaignRepo(request.state.pb).get(campaign_id)
    if not row or str(row.get("project") or "") != project_id:
        return None
    return row


def _opportunity(
    request: Request, project_id: str, campaign_id: str, opportunity_id: str
) -> dict[str, Any] | None:
    row = DistributionOpportunityRepo(request.state.pb).get(opportunity_id)
    if not row or str(row.get("project") or "") != project_id:
        return None
    if str(row.get("campaign") or "") != campaign_id:
        return None
    return row


def _queue(
    pb: Any,
    project_id: str,
    *,
    job_type: str,
    payload: dict[str, Any],
    key: str,
    entity_type: str,
    entity_id: str,
    max_attempts: int = 3,
) -> dict[str, Any]:
    return JobRepo(pb).create(
        project=project_id,
        type=job_type,
        payload=payload,
        idempotency_key=key,
        entity_type=entity_type,
        entity_id=entity_id,
        max_attempts=max_attempts,
    )


@router.post("/projects/{project_id}/parasite/pages/refresh")
@hx_error("Could not refresh the page inventory.")
def parasite_refresh_pages(request: Request, project_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    job = _queue(
        request.state.pb,
        project_id,
        job_type="parasite_refresh_pages",
        payload={},
        key=f"parasite:pages:{project_id}:{int(time.time())}",
        entity_type="project",
        entity_id=project_id,
    )
    return success_response(
        "Reading the sitemap and the website's real pages…",
        extra_events={"refreshDistribution": True, "jobQueued": job["id"]},
    )


@router.post("/projects/{project_id}/parasite/start")
@hx_error("Could not start the Parasite campaign.")
def parasite_start(
    request: Request,
    project_id: str,
    scope_type: str = Form("website"),
    scope_value: str = Form(""),
    scope_url: str = Form(""),
    mode: str = Form("review_first"),
    goal: str = Form(""),
    cadence_days: str = Form("2"),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    user = current_user(request) or {}
    try:
        cadence = int(cadence_days or 2)
    except ValueError:
        cadence = 2
    campaign, created = service.start_campaign(
        request.state.pb,
        project_id=project_id,
        scope_type=safe_str(scope_type) or "website",
        scope_value=safe_str(scope_value),
        scope_url=safe_str(scope_url),
        mode=safe_str(mode) or "review_first",
        goal=safe_str(goal)[:4000],
        cadence_days=cadence,
        user_id=str(user.get("id") or ""),
    )
    message = (
        "Campaign started — building the page map and planning the first pieces."
        if created
        else "Campaign already open — planning the next pieces."
    )
    return navigate_response(str(message), f"/projects/{project_id}/distribution/{campaign['id']}")


@router.post("/projects/{project_id}/parasite/{campaign_id}/plan")
@hx_error("Could not plan the next pieces.")
def parasite_plan(request: Request, project_id: str, campaign_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    campaign = _campaign(request, project_id, campaign_id)
    if campaign is None:
        return error_response("Campaign not found.")
    job = _queue(
        request.state.pb,
        project_id,
        job_type="parasite_plan",
        payload={"campaignId": campaign_id, "force": True},
        key=f"parasite:plan:{campaign_id}:{int(time.time())}",
        entity_type="distribution_campaign",
        entity_id=campaign_id,
    )
    DistributionCampaignRepo(request.state.pb).update(
        campaign_id, {"lastJob": job["id"], "status": "active"}
    )
    return navigate_response(
        "Planning the next pieces — refresh in a moment.",
        f"/projects/{project_id}/distribution/{campaign_id}",
    )


@router.post("/projects/{project_id}/parasite/{campaign_id}/mode")
@hx_error("Could not change the campaign mode.")
def parasite_mode(
    request: Request, project_id: str, campaign_id: str, mode: str = Form("review_first")
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    campaign = _campaign(request, project_id, campaign_id)
    if campaign is None:
        return error_response("Campaign not found.")
    chosen = safe_str(mode) if safe_str(mode) in para.MODES else "review_first"
    DistributionCampaignRepo(request.state.pb).update(campaign_id, {"mode": chosen})
    return success_response(
        f"Campaign is now {para.MODE_LABELS[chosen].lower()}.",
        extra_events={"refreshDistribution": True},
    )


@router.post(
    "/projects/{project_id}/parasite/{campaign_id}/opportunities/{opportunity_id}/schedule"
)
@hx_error("Could not schedule this piece.")
def parasite_schedule(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    when: str = Form(""),
    account_id: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Piece not found.")
    if not safe_str(when):
        return error_response("Choose a date and time.")
    try:
        service.schedule_piece(
            request.state.pb,
            opportunity,
            when=safe_str(when),
            account_id=safe_str(account_id),
        )
    except ValueError as exc:
        return error_response(str(exc))
    return success_response("Scheduled.", extra_events={"refreshDistribution": True})


@router.post("/projects/{project_id}/parasite/{campaign_id}/opportunities/{opportunity_id}/publish")
@hx_error("Could not publish this piece.")
def parasite_publish(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    account_id: str = Form(""),
    confirm_uncertain: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Piece not found.")
    if safe_str(account_id):
        try:
            opportunity = service.schedule_piece(
                request.state.pb,
                opportunity,
                when=pb_dt(now_utc()),
                account_id=safe_str(account_id),
                confirm_account=False,
            )
        except ValueError as exc:
            return error_response(str(exc))
    job = _queue(
        request.state.pb,
        project_id,
        job_type="parasite_publish",
        payload={
            "opportunityId": opportunity_id,
            "confirmUncertain": bool(safe_str(confirm_uncertain)),
        },
        key=f"parasite:publish:{opportunity_id}:{int(time.time())}",
        entity_type="distribution_opportunity",
        entity_id=opportunity_id,
    )
    DistributionOpportunityRepo(request.state.pb).update(opportunity_id, {"lastJob": job["id"]})
    return navigate_response(
        "Publishing now — the result appears here.",
        f"/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}",
    )


@router.post(
    "/projects/{project_id}/parasite/{campaign_id}/opportunities/{opportunity_id}/uncertain"
)
@hx_error("Could not record the outcome.")
def parasite_uncertain(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    url: str = Form(""),
    published: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Piece not found.")
    try:
        service.confirm_uncertain(
            request.state.pb,
            opportunity,
            url=safe_str(url),
            published=bool(safe_str(published)),
        )
    except ValueError as exc:
        return error_response(str(exc))
    return navigate_response(
        "Recorded.",
        f"/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}",
    )


@router.post("/projects/{project_id}/parasite/{campaign_id}/coverage")
@hx_error("Could not refresh coverage.")
def parasite_coverage(request: Request, project_id: str, campaign_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    campaign = _campaign(request, project_id, campaign_id)
    if campaign is None:
        return error_response("Campaign not found.")
    service.coverage_for(request.state.pb, campaign)
    return success_response("Coverage refreshed.", extra_events={"refreshDistribution": True})


# --------------------------------------------------------------------------- #
# Connections
# --------------------------------------------------------------------------- #
@router.post("/projects/{project_id}/parasite/connections")
@hx_error("Could not save the connection.")
def parasite_connection_save(
    request: Request,
    project_id: str,
    record_id: str = Form(""),
    platform: str = Form(""),
    display_name: str = Form(""),
    account_name: str = Form(""),
    account_urn: str = Form(""),
    publication_id: str = Form(""),
    subreddit: str = Form(""),
    username: str = Form(""),
    client_id: str = Form(""),
    client_secret: str = Form(""),
    redirect_uri: str = Form(""),
    api_key: str = Form(""),
    access_token: str = Form(""),
    password: str = Form(""),
    allow_link_posts: str = Form(""),
    allow_auto_publish: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    user = current_user(request) or {}
    configuration: dict[str, Any] = {
        "account_name": safe_str(account_name),
        "account_urn": safe_str(account_urn),
        "publication_id": safe_str(publication_id),
        "subreddit": safe_str(subreddit),
        "username": safe_str(username),
        "client_id": safe_str(client_id),
        "redirect_uri": safe_str(redirect_uri),
        "connected_by": str(user.get("id") or ""),
    }
    platform_obj = dist.platform_for(safe_str(platform))
    if platform_obj and platform_obj.link_opt_in:
        # Stored as a real bool: "0" must not read as truthy later.
        configuration["allow_link_posts"] = safe_bool(allow_link_posts)
    if platform_obj and platform_obj.auto_opt_in:
        configuration["allow_auto_publish"] = safe_bool(allow_auto_publish)
    secrets = {
        "client_secret": safe_str(client_secret),
        "api_key": safe_str(api_key),
        "access_token": safe_str(access_token),
        "password": safe_str(password),
    }
    try:
        service.save_connection(
            request.state.pb,
            project_id=project_id,
            platform_key=safe_str(platform),
            display_name=safe_str(display_name),
            configuration=configuration,
            secrets=secrets,
            record_id=safe_str(record_id),
            user_id=str(user.get("id") or ""),
        )
    except ValueError as exc:
        return error_response(str(exc))
    service.queue_preflight(request.state.pb, project_id, key=f"connect:{int(time.time())}")
    return success_response(
        "Connection saved; a preflight check is queued.",
        extra_events={"refreshDistribution": True, "refreshJobs": True},
    )


@router.post("/projects/{project_id}/parasite/connections/{record_id}/test")
@hx_error("Could not test the connection.")
async def parasite_connection_test(request: Request, project_id: str, record_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    integration = service.connection_by_id(request.state.pb, project_id, record_id)
    if integration is None:
        return error_response("Connection not found.")
    result = await service.test_connection(request.state.pb, integration)
    return success_response(
        str(result.get("message") or "Tested."),
        extra_events={"refreshDistribution": True},
    )


@router.post("/projects/{project_id}/parasite/connections/{record_id}/toggle")
@hx_error("Could not change the connection.")
def parasite_connection_toggle(request: Request, project_id: str, record_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    integration = service.connection_by_id(request.state.pb, project_id, record_id)
    if integration is None:
        return error_response("Connection not found.")
    IntegrationRepo(request.state.pb).set_enabled(record_id, not integration.get("enabled", False))
    return success_response(
        "Connection status changed.", extra_events={"refreshDistribution": True}
    )


@router.post("/projects/{project_id}/parasite/connections/{record_id}/delete")
@hx_error("Could not remove the connection.")
def parasite_connection_delete(request: Request, project_id: str, record_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    integration = service.connection_by_id(request.state.pb, project_id, record_id)
    if integration is None:
        return error_response("Connection not found.")
    IntegrationRepo(request.state.pb).delete(record_id)
    return success_response("Connection removed.", extra_events={"refreshDistribution": True})


@router.get("/projects/{project_id}/parasite/connections/{record_id}/connect")
def parasite_connection_connect(request: Request, project_id: str, record_id: str):
    """Browser navigation: start the LinkedIn consent flow."""
    require_project_access(request, project_id)
    integration = service.connection_by_id(request.state.pb, project_id, record_id)
    if integration is None or integration.get("provider") != "linkedin":
        return RedirectResponse(
            f"/projects/{project_id}?tab=distribution&pa=error", status_code=303
        )
    try:
        url = service.linkedin_authorize_url(
            request.state.pb, integration, request_base=str(request.base_url)
        )
    except Exception:
        return RedirectResponse(
            f"/projects/{project_id}?tab=distribution&pa=error", status_code=303
        )
    return RedirectResponse(url, status_code=303)


@router.get("/auth/parasite/callback", response_class=HTMLResponse)
async def parasite_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
):
    """OAuth redirect target. Always a navigation → redirect with a flag."""
    payload: dict[str, str] = {}
    try:
        payload = service.read_state(state)
    except Exception:
        payload = {}
    project_id = payload.get("p", "")
    target = f"/projects/{project_id}?tab=distribution" if project_id else "/"
    if error or not code or not payload:
        return RedirectResponse(f"{target}&pa=error", status_code=303)
    try:
        await service.complete_linkedin(
            request.state.pb,
            record_id=payload.get("r", ""),
            code=code,
            request_base=str(request.base_url),
        )
    except Exception:
        return RedirectResponse(f"{target}&pa=error", status_code=303)
    if project_id:
        service.queue_preflight(request.state.pb, project_id, key=f"connect:{int(time.time())}")
    return RedirectResponse(f"{target}&pa=connected", status_code=303)
