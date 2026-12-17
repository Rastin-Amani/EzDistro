"""Distribution workspace — campaigns, opportunity queue, writing packages.

Legacy article/topic campaigns prepare platform-specific drafts and stay
manual. Scope-first Parasite campaigns reuse this queue and editor, but their
publish/schedule/connection routes live in `app/api/parasite.py` and may post
through a connected platform account.
"""

from __future__ import annotations

import time
from functools import partial
from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, Response
from structlog import get_logger

from app.api.deps import (
    current_user,
    require_hx,
    require_project_access,
    require_project_role,
    safe_bool,
    safe_float,
    safe_str,
)
from app.api.errors import hx_error, page_guard
from app.domain import distribution as dist
from app.domain import parasite as para
from app.repositories.distribution import (
    DistributionCampaignRepo,
    DistributionOpportunityRepo,
)
from app.repositories.jobs import JobRepo
from app.repositories.parasite import ParasitePageRepo
from app.services import distribution as service
from app.services import parasite as parasite_service
from app.templates import templates
from app.utils import (
    error_response,
    fanout,
    navigate_response,
    success_response,
)

router = APIRouter()

logger = get_logger(__name__)

OPEN_STATUSES = ("suggested", "preparing", "ready", "scheduled", "publishing", "failed")


# --------------------------------------------------------------------------- #
# Context helpers (also used by the project tab)
# --------------------------------------------------------------------------- #
def parasite_static_context() -> dict[str, Any]:
    """DB-free options: the start form and catalog must render even when the
    schema is behind the code (a missing collection must not blank the tab)."""
    return {
        "distribution_platforms": [platform.as_candidate() for platform in dist.PLATFORMS],
        "parasite_platforms": [platform.as_candidate() for platform in dist.PLATFORMS],
        "parasite_scope_types": [(key, para.SCOPE_LABELS[key]) for key in para.SCOPE_TYPES],
        "parasite_modes": [(key, para.MODE_LABELS[key]) for key in para.MODES],
        "parasite_auto_platforms": [
            platform.key for platform in dist.PLATFORMS if platform.auto_formats
        ],
    }


def _optional(read: Any, *, fallback: Any, section: str) -> Any:
    """Degrade one section instead of blanking the whole tab; log the cause."""
    try:
        return read()
    except Exception:
        logger.warning(f"distribution.tab.section_unavailable: {section}", exc_info=True)
        return fallback


def distribution_tab_context(pb: Any, project_id: str, *, status: str = "") -> dict[str, Any]:
    opportunities = DistributionOpportunityRepo(pb)
    campaigns = DistributionCampaignRepo(pb)
    chosen = status if status in dist.STATUSES else ""
    tasks: dict[str, Any] = {
        f"count:{name}": partial(opportunities.count_status, project_id, name)
        for name in dist.STATUSES
    }
    tasks.update(
        {
            "rows": lambda: opportunities.list_for_project(
                project_id,
                statuses=(chosen,) if chosen else OPEN_STATUSES,
                per_page=100,
                fields=(
                    "id,campaign,draftHeadline,headline,destinationName,platform,"
                    "platformAccount,pageTitle,publishState,status,dependency"
                ),
            ),
            "campaigns": lambda: campaigns.list_for_project(
                project_id,
                per_page=40,
                fields="id,title,mode,scopeType,status,lastRunAt",
            ),
            "connections": lambda: _optional(
                lambda: parasite_service.connections(pb, project_id),
                fallback=[],
                section="parasite_connections",
            ),
            "pages": lambda: _optional(
                lambda: ParasitePageRepo(pb).list_for_project(
                    project_id, fields="kind,url,title,suitable,reason"
                ),
                fallback=[],
                section="parasite_pages",
            ),
            "published": lambda: opportunities.list_for_project(
                project_id,
                statuses=("published",),
                per_page=30,
                fields=(
                    "id,campaign,draftHeadline,headline,platform,platformAccount,"
                    "verificationStatus,observedRel,publishedUrl,publicationId,publishedAt"
                ),
            ),
            "settings": lambda: service.distribution_settings(pb, project_id),
        }
    )
    loaded = fanout(tasks)
    counts = {name: loaded[f"count:{name}"] for name in dist.STATUSES}
    rows = loaded["rows"]
    campaign_rows = loaded["campaigns"]
    titles = {str(row.get("id") or ""): row.get("title") or "Distribution" for row in campaign_rows}
    for row in rows:
        row["campaignTitle"] = titles.get(str(row.get("campaign") or ""), "")
    pages = loaded["pages"]
    return {
        "distribution_counts": counts,
        "distribution_rows": rows,
        "parasite_published": loaded["published"],
        "distribution_filter": chosen,
        "distribution_campaigns": campaign_rows,
        "distribution_settings": loaded["settings"],
        "parasite_connections": [
            parasite_service.connection_public(row) for row in loaded["connections"]
        ],
        "parasite_pages": pages,
        "parasite_page_count": len(pages),
        **parasite_static_context(),
    }


def _campaign_or_none(request: Request, project_id: str, campaign_id: str) -> dict[str, Any] | None:
    campaign = DistributionCampaignRepo(request.state.pb).get(campaign_id)
    if campaign is None or str(campaign.get("project") or "") != project_id:
        return None
    return campaign


def _opportunity_or_none(
    request: Request, project_id: str, campaign_id: str, opportunity_id: str
) -> dict[str, Any] | None:
    opportunity = DistributionOpportunityRepo(request.state.pb).get(opportunity_id)
    if opportunity is None or str(opportunity.get("project") or "") != project_id:
        return None
    if str(opportunity.get("campaign") or "") != campaign_id:
        return None
    return opportunity


def _queue_job(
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


# --------------------------------------------------------------------------- #
# Start a campaign
# --------------------------------------------------------------------------- #
@router.post("/projects/{project_id}/distribution/start")
@hx_error("Could not start the distribution campaign.")
def distribution_start(
    request: Request,
    project_id: str,
    source_type: str = Form("article"),
    article_id: str = Form(""),
    topic_id: str = Form(""),
    goal: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    user = current_user(request) or {}
    campaign, created = service.start_campaign(
        request.state.pb,
        project_id=project_id,
        source_type=safe_str(source_type) or "article",
        source_article_id=safe_str(article_id),
        source_topic_id=safe_str(topic_id),
        goal=safe_str(goal)[:4000],
        user_id=str(user.get("id") or ""),
    )
    recommendation = campaign.get("recommendation") or {}
    message = (
        "Campaign started — finding a few suitable opportunities."
        if created and recommendation.get("kind", "ok") == "ok"
        else recommendation.get("message")
        or ("Campaign ready." if created else "Campaign already open.")
    )
    return navigate_response(
        str(message),
        f"/projects/{project_id}/distribution/{campaign['id']}",
    )


# --------------------------------------------------------------------------- #
# Pages
# --------------------------------------------------------------------------- #
@router.get("/projects/{project_id}/distribution/{campaign_id}", response_class=HTMLResponse)
@page_guard("Something went wrong loading this distribution campaign — please try again.")
def distribution_campaign_page(request: Request, project_id: str, campaign_id: str):
    project = require_project_access(request, project_id)
    campaign = _campaign_or_none(request, project_id, campaign_id)
    if campaign is None:
        return templates.TemplateResponse(
            request,
            "pages/projects/not_found.html",
            {"title": ("Campaign not found"), "project": project},
        )
    pb = request.state.pb
    material = service.source_material(pb, campaign)
    opportunities = DistributionOpportunityRepo(pb).list_for_campaign(campaign_id)
    pages = ParasitePageRepo(pb).list_for_project(project_id)
    links_by_piece = {
        str(row.get("id") or ""): list(row.get("links") or []) for row in opportunities
    }
    connections = parasite_service.connections(pb, project_id)

    def _count(value: str) -> int:
        return DistributionOpportunityRepo(pb).count(
            filter=f'campaign="{campaign_id}" && status="{value}"'
        )

    counts = fanout({name: partial(_count, name) for name in dist.STATUSES})
    return templates.TemplateResponse(
        request,
        "pages/distribution/campaign.html",
        {
            "title": campaign.get("title") or "Parasite",
            "project": project,
            "campaign": campaign,
            "source_article": material["article"],
            "source_topic": material["topic"],
            "source_url": material["url"],
            "source_published": material["published"],
            "opportunities": opportunities,
            "links_by_piece": links_by_piece,
            "counts": counts,
            "recommendation": campaign.get("recommendation") or {},
            "summary": campaign.get("summary") or {},
            "parasite": bool(campaign.get("scopeType")),
            "parasite_coverage": para.coverage(pages, opportunities),
            "parasite_pages": pages,
            "parasite_connections": [
                parasite_service.connection_public(row) for row in connections
            ],
            "parasite_modes": [(key, para.MODE_LABELS[key]) for key in para.MODES],
            "parasite_platforms": {p.key: p.name for p in dist.PLATFORMS},
            "links_label": para.link_labels,
        },
    )


@router.get(
    "/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}",
    response_class=HTMLResponse,
)
@page_guard("Something went wrong loading this writing package — please try again.")
def distribution_opportunity_page(
    request: Request, project_id: str, campaign_id: str, opportunity_id: str
):
    project = require_project_access(request, project_id)
    campaign = _campaign_or_none(request, project_id, campaign_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if campaign is None or opportunity is None:
        return templates.TemplateResponse(
            request,
            "pages/projects/not_found.html",
            {"title": ("Opportunity not found"), "project": project},
        )
    material = service.source_material(request.state.pb, campaign)
    links = list(opportunity.get("links") or [])
    if links:
        draft = para.render_body(opportunity.get("draftBody") or "", links)
        snippet = para.link_snippet(links)
    else:
        draft = dist.render_draft_text(
            opportunity.get("draftBody") or "", opportunity.get("link") or {}
        )
        snippet = dist.link_snippet(opportunity.get("link") or {})
    platform = dist.platform_for(str(opportunity.get("platformKey") or ""))
    connections = [
        parasite_service.connection_public(row)
        for row in parasite_service.connections(
            request.state.pb, project_id, str(opportunity.get("platformKey") or "")
        )
    ]
    return templates.TemplateResponse(
        request,
        "pages/distribution/opportunity.html",
        {
            "title": opportunity.get("headline") or opportunity.get("platform") or "Opportunity",
            "project": project,
            "campaign": campaign,
            "opportunity": opportunity,
            "source_article": material["article"],
            "source_topic": material["topic"],
            "source_url": material["url"],
            "source_published": material["published"],
            "rendered_draft": draft,
            "link_snippet": snippet,
            "links": links,
            "connection_options": connections,
            "platform": platform,
            "can_auto": any(
                row.get("capability", {}).get("automatic")
                and str(opportunity.get("format") or "")
                in row.get("capability", {}).get("autoFormats", [])
                for row in connections
            ),
            "fit_labels": dist.FIT_LABELS,
            "benefit_labels": dist.BENEFIT_LABELS,
            "statuses": dist.STATUSES,
            "dependencies": dist.DEPENDENCIES,
            "links_label": para.link_labels,
        },
    )


# --------------------------------------------------------------------------- #
# Discovery + drafts
# --------------------------------------------------------------------------- #
@router.post("/projects/{project_id}/distribution/{campaign_id}/find")
@hx_error("Could not look for distribution opportunities.")
def distribution_find(request: Request, project_id: str, campaign_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    campaign = _campaign_or_none(request, project_id, campaign_id)
    if campaign is None:
        return error_response("Campaign not found.")
    job = _queue_job(
        request.state.pb,
        project_id,
        job_type="find_distribution_opportunities",
        payload={"campaignId": campaign_id},
        key=f"distribution:find:{campaign_id}:{int(time.time())}",
        entity_type="distribution_campaign",
        entity_id=campaign_id,
        max_attempts=2,
    )
    DistributionCampaignRepo(request.state.pb).update(
        campaign_id, {"lastJob": job["id"], "status": "active"}
    )
    return navigate_response(
        "Looking for opportunities — refresh in a moment to see them.",
        f"/projects/{project_id}/distribution/{campaign_id}",
    )


@router.post(
    "/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}/generate"
)
@hx_error("Could not generate the draft.")
def distribution_generate(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    regenerate: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Opportunity not found.")

    is_regen = safe_bool(regenerate) and bool(opportunity.get("draftBody"))
    if opportunity.get("draftBody") and not is_regen:
        return navigate_response(
            "This draft is already here — edit it or choose Regenerate.",
            f"/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}",
        )
    current_version = int(opportunity.get("draftVersion") or 0)
    expected = current_version if is_regen else 0
    key = (
        f"distribution:draft:{opportunity_id}:v{current_version + 1}"
        if is_regen
        else f"distribution:draft:{opportunity_id}"
    )
    job = _queue_job(
        request.state.pb,
        project_id,
        job_type="generate_distribution_draft",
        payload={
            "opportunityId": opportunity_id,
            "regenerate": is_regen,
            "expectedVersion": expected,
        },
        key=key,
        entity_type="distribution_opportunity",
        entity_id=opportunity_id,
    )
    DistributionOpportunityRepo(request.state.pb).update(opportunity_id, {"lastJob": job["id"]})
    return navigate_response(
        "Writing the draft — refresh in a moment to read it.",
        f"/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}",
    )


@router.post(
    "/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}/save"
)
@hx_error("Could not save the draft.")
def distribution_save(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    headline: str = Form(""),
    body: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Opportunity not found.")
    if not (safe_str(body) or "").strip():
        return error_response("The draft is empty — add some text before saving.")
    service.save_draft(
        request.state.pb, opportunity, headline=safe_str(headline), body=safe_str(body)
    )
    return navigate_response(
        "Draft saved.",
        f"/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}",
    )


# --------------------------------------------------------------------------- #
# Workflow actions
# --------------------------------------------------------------------------- #
@router.post(
    "/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}/ready"
)
@hx_error("Could not mark this opportunity ready.")
def distribution_ready(request: Request, project_id: str, campaign_id: str, opportunity_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Opportunity not found.")
    service.mark_ready(request.state.pb, opportunity)
    return success_response(
        "Ready to publish by hand.",
        extra_events={"refreshDistribution": True},
    )


@router.post(
    "/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}/dismiss"
)
@hx_error("Could not dismiss this opportunity.")
def distribution_dismiss(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    reason: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Opportunity not found.")
    service.dismiss(request.state.pb, opportunity, reason=safe_str(reason))
    return navigate_response(
        "Dismissed — future runs will remember this.",
        f"/projects/{project_id}/distribution/{campaign_id}",
    )


@router.post(
    "/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}/dependency"
)
@hx_error("Could not update the dependency.")
def distribution_dependency(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    dependency: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Opportunity not found.")
    service.set_dependency(request.state.pb, opportunity, safe_str(dependency))
    return success_response("Dependency updated.", extra_events={"refreshDistribution": True})


@router.post("/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}/due")
@hx_error("Could not update the due date.")
def distribution_due(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    due_date: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Opportunity not found.")
    service.set_due_date(request.state.pb, opportunity, safe_str(due_date))
    return success_response("Due date updated.", extra_events={"refreshDistribution": True})


@router.post(
    "/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}/publish"
)
@hx_error("Could not record the publication.")
def distribution_publish(
    request: Request,
    project_id: str,
    campaign_id: str,
    opportunity_id: str,
    url: str = Form(""),
    notes: str = Form(""),
    published_at: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Opportunity not found.")
    service.record_publication(
        request.state.pb,
        opportunity,
        url=safe_str(url),
        notes=safe_str(notes),
        published_at=safe_str(published_at),
    )
    return navigate_response(
        "Publication recorded. The queue now remembers it.",
        f"/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}",
    )


@router.get(
    "/projects/{project_id}/distribution/{campaign_id}/opportunities/{opportunity_id}/export"
)
@hx_error("Could not export this draft.")
def distribution_export(request: Request, project_id: str, campaign_id: str, opportunity_id: str):
    require_project_access(request, project_id)
    opportunity = _opportunity_or_none(request, project_id, campaign_id, opportunity_id)
    if opportunity is None:
        return error_response("Opportunity not found.")
    campaign = _campaign_or_none(request, project_id, campaign_id) or {}
    material = service.source_material(request.state.pb, campaign)
    body = dist.render_draft_text(opportunity.get("draftBody") or "", opportunity.get("link") or {})
    link = dist.link_snippet(opportunity.get("link") or {})
    lines = [
        f"# {opportunity.get('draftHeadline') or opportunity.get('headline') or 'Draft'}",
        "",
        f"Destination: {opportunity.get('destinationName') or opportunity.get('platform') or ''}",
        f"Source: {material['url'] or material['title'] or ''}",
        "",
        body or "(no draft yet)",
    ]
    if link:
        lines += ["", f"Link: {link}"]
    instructions = opportunity.get("instructions") or ""
    if instructions:
        lines += ["", "## Publishing instructions", "", instructions]
    filename = f"distribution-{opportunity_id}.md"
    return Response(
        "\n".join(lines).strip() + "\n",
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --------------------------------------------------------------------------- #
# Settings
# --------------------------------------------------------------------------- #
@router.post("/projects/{project_id}/distribution/settings")
@hx_error("Could not save distribution settings.")
def distribution_save_settings(
    request: Request,
    project_id: str,
    auto_recommend: str = Form(""),
    daily_cost_cap: str = Form("0"),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    service.save_distribution_settings(
        request.state.pb,
        project_id,
        {
            "autoRecommendOnPublish": safe_bool(auto_recommend),
            "dailyCostCapUsd": max(0.0, safe_float(daily_cost_cap, 0.0)),
        },
    )
    return success_response(
        "Distribution settings saved.",
        extra_events={"refreshDistribution": True},
    )
