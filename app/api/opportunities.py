"""Opportunities tab: Search Console connection, ingestion and refresh review.

All mutations are HTMX POSTs. The tab render is read-only and must never take
the project page down; a broken connection shows a banner instead.
"""

from __future__ import annotations

import datetime as dt
import time
from functools import partial
from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.api.deps import (
    require_hx,
    require_project_access,
    require_project_role,
    safe_int,
)
from app.api.errors import hx_error
from app.repositories.articles import ArticleRepo
from app.repositories.integrations import IntegrationRepo
from app.repositories.projects import ProjectSettingsRepo
from app.repositories.schedules import ScheduleRepo
from app.repositories.search_console import OpportunityRepo
from app.templates import templates
from app.utils import error_response, fanout, success_response

router = APIRouter()

KIND_LABELS = {
    "ctr_gap": "CTR gap",
    "striking_distance": "Striking distance",
    "query_mismatch": "Query mismatch",
    "decay": "Traffic decay",
    "cannibalization": "Cannibalisation",
}
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _flagged(target: str, flag: str) -> str:
    joiner = "&" if "?" in target else "?"
    return f"{target}{joiner}gsc={flag}"


def _summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_kind: dict[str, int] = {}
    by_severity: dict[str, int] = {}
    for row in rows:
        kind = str(row.get("kind") or "")
        severity = str(row.get("severity") or "medium")
        by_kind[kind] = by_kind.get(kind, 0) + 1
        by_severity[severity] = by_severity.get(severity, 0) + 1
    return {"open": len(rows), "byKind": by_kind, "bySeverity": by_severity}


def opportunities_tab_context(pb: Any, project_id: str) -> dict[str, Any]:
    from app.services import search_console as sc

    loaded = fanout(
        {
            "settings": lambda: ProjectSettingsRepo(pb).get_for_project(project_id),
            "opportunities": lambda: OpportunityRepo(pb).list_records(
                filter=f'project="{project_id}" && status!="done"',
                sort="-created",
                per_page=100,
            ),
            "integration": partial(
                IntegrationRepo(pb).get_active, project_id, sc.SEARCH_CONSOLE_CATEGORY
            ),
            "schedule": lambda: ScheduleRepo(pb).first(
                filter=f'project="{project_id}" && kind="search_console"'
            ),
        }
    )
    settings = loaded["settings"]
    sync_state = settings.get("searchConsole") or {}
    opportunities = loaded["opportunities"]
    article_ids = list(
        dict.fromkeys(str(row.get("article") or "") for row in opportunities if row.get("article"))
    )
    articles: dict[str, dict[str, Any]] = {}
    if article_ids:
        repo = ArticleRepo(pb)
        terms = [f'id="{aid}"' for aid in article_ids]
        for start in range(0, len(terms), 40):
            chunk = terms[start : start + 40]
            for row in repo.list_records(
                filter=f'project="{project_id}" && status="published" && ('
                + " || ".join(chunk)
                + ")",
                sort="id",
                per_page=len(chunk),
                fields="id,title,wordpressUrl",
            ):
                articles[str(row.get("id") or "")] = row
    opportunities.sort(
        key=lambda row: (
            SEVERITY_ORDER.get(str(row.get("severity") or "medium"), 1),
            str(row.get("created") or ""),
        )
    )
    rows: list[dict[str, Any]] = []
    for opportunity in opportunities:
        article = articles.get(str(opportunity.get("article") or "")) or {}
        change = opportunity.get("proposedChange") or {}
        proposal = change.get("proposal") or {}
        rows.append(
            {
                "id": opportunity.get("id"),
                "article": opportunity.get("article"),
                "kind": opportunity.get("kind"),
                "severity": opportunity.get("severity"),
                "status": opportunity.get("status"),
                "evidence": opportunity.get("evidence") or {},
                "articleTitle": article.get("title") or "",
                "articleUrl": article.get("wordpressUrl") or "",
                "kindLabel": KIND_LABELS.get(str(opportunity.get("kind") or ""), "Opportunity"),
                "proposalReady": bool(proposal),
                "proposalApplied": bool(proposal.get("appliedAt")),
                "proposalNoChange": bool(change.get("noChange")),
                "proposal": {
                    "notes": str(proposal.get("notes") or ""),
                    "appliedAt": proposal.get("appliedAt"),
                }
                if proposal
                else {},
                "verification": (proposal.get("verification") or change.get("verification") or {}),
            }
        )
    integration = loaded["integration"]
    config = (integration or {}).get("configuration") or {}
    gsc_connected, gsc_configured = sc.connection_state(integration)
    return {
        "opportunity_rows": rows,
        "opportunity_summary": _summary(rows),
        "opportunity_kind_labels": KIND_LABELS,
        "gsc_connected": gsc_connected,
        "gsc_configured": gsc_configured,
        "gsc_property": str(config.get("property") or sync_state.get("property") or ""),
        "gsc_sites": sc.sites_from_integration(integration),
        "gsc_state": sync_state,
        "gsc_schedule": loaded["schedule"],
        "gsc_health": (integration or {}).get("healthStatus") or "unknown",
    }


# ---------------------------------------------------------------------------
# Search Console connection
# ---------------------------------------------------------------------------
@router.get("/projects/{project_id}/search-console/connect", response_class=HTMLResponse)
def search_console_connect(request: Request, project_id: str):
    from app.services import search_console as sc

    user = require_project_access(request, project_id)
    target = f"/projects/{project_id}?tab=opportunities"
    if not sc.client_configured(request.state.pb, project_id):
        return RedirectResponse(_flagged(target, "unconfigured"), status_code=303)
    state = sc.make_state(user_id=str(user.get("id") or ""), project_id=project_id)
    try:
        url = sc.authorize_url(
            state, request_base=str(request.base_url), pb=request.state.pb, project_id=project_id
        )
    except Exception:
        return RedirectResponse(_flagged(target, "unconfigured"), status_code=303)
    return RedirectResponse(url, status_code=303)


@router.get("/integrations/search-console/callback", response_class=HTMLResponse)
@router.get("/auth/search-console/callback", response_class=HTMLResponse)
async def search_console_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
):
    from app.providers.base import PermanentError
    from app.services import search_console as sc

    try:
        payload = sc.read_state(state)
    except PermanentError:
        payload = {}
    project_id = str(payload.get("p") or "")
    target = f"/projects/{project_id}?tab=opportunities" if project_id else "/projects"
    if error or not code:
        return RedirectResponse(
            _flagged(target, "denied" if error == "access_denied" else "error"), status_code=303
        )
    if not payload:
        return RedirectResponse(_flagged("/projects", "error"), status_code=303)
    try:
        require_project_access(request, project_id)
        await sc.connect(
            request.state.pb,
            project_id=project_id,
            code=code,
            request_base=str(request.base_url),
        )
    except Exception:
        return RedirectResponse(_flagged(target, "error"), status_code=303)
    return RedirectResponse(_flagged(target, "connected"), status_code=303)


@router.post("/projects/{project_id}/search-console/sites")
@hx_error("Could not read the Search Console properties.")
async def refresh_search_console_sites(request: Request, project_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    from app.services import search_console as sc

    try:
        sites = await sc.refresh_sites(request.state.pb, project_id)
    except Exception as exc:  # noqa: BLE001 - provider message is actionable
        return error_response(str(exc)[:300])
    return success_response(
        f"Found {len(sites)} Search Console propert{'y' if len(sites) == 1 else 'ies'}.",
        extra_events={"refreshOpportunities": True},
    )


@router.post("/projects/{project_id}/search-console/property")
@hx_error("Could not save the Search Console property.")
def save_search_console_property(request: Request, project_id: str, property: str = Form("")):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    from app.services import search_console as sc

    value = property.strip()
    if not value:
        return error_response("Pick a Search Console property first.")
    try:
        sc.set_property(request.state.pb, project_id, value)
    except Exception as exc:  # noqa: BLE001
        return error_response(str(exc)[:300])
    return success_response("Property saved.", extra_events={"refreshOpportunities": True})


@router.post("/projects/{project_id}/search-console/disconnect")
@hx_error("Could not disconnect Search Console.")
def search_console_disconnect(request: Request, project_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    from app.services import search_console as sc

    sc.disconnect(request.state.pb, project_id)
    return success_response(
        "Search Console disconnected.", extra_events={"refreshOpportunities": True}
    )


@router.post("/projects/{project_id}/search-console/sync")
@hx_error("Could not start the Search Console sync.")
def search_console_sync(request: Request, project_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    from app.services import search_console as sc

    if not sc.connected(request.state.pb, project_id):
        return error_response("Connect Search Console first.")
    if not sc.property_for(request.state.pb, project_id):
        return error_response("Pick a Search Console property first.")
    end = dt.date.today() - dt.timedelta(days=3)
    from app.repositories.jobs import JobRepo

    JobRepo(request.state.pb).create(
        project=project_id,
        type="ingest_search_console",
        payload={"trigger": "manual"},
        idempotency_key=f"gsc:ingest:{project_id}:{end.isoformat()}:manual:{int(time.time())}",
        max_attempts=3,
        entity_type="project",
        entity_id=project_id,
    )
    return success_response(
        "Search Console sync queued.",
        extra_events={"refreshOpportunities": True, "refreshJobs": True},
    )


@router.post("/projects/{project_id}/search-console/schedule")
@hx_error("Could not save the Search Console schedule.")
def save_search_console_schedule(
    request: Request,
    project_id: str,
    enabled: str = Form(""),
    interval_minutes: str = Form("1440"),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    from app.api.deps import safe_bool

    repo = ScheduleRepo(request.state.pb)
    existing = repo.first(filter=f'project="{project_id}" && kind="search_console"')
    payload = {
        "enabled": safe_bool(enabled),
        "intervalMinutes": max(60, safe_int(interval_minutes, 1440)),
    }
    if existing:
        repo.update(existing["id"], payload)
    else:
        repo.create(
            project=project_id,
            name="Search Console",
            kind="search_console",
            interval_minutes=int(payload["intervalMinutes"]),
            payload={},
            enabled=bool(payload["enabled"]),
        )
    return success_response("Daily sync saved.", extra_events={"refreshOpportunities": True})


# ---------------------------------------------------------------------------
# Opportunities
# ---------------------------------------------------------------------------
def _load_opportunity(pb: Any, project_id: str, opportunity_id: str) -> dict[str, Any]:
    opportunity = OpportunityRepo(pb).get(opportunity_id)
    if not opportunity or str(opportunity.get("project") or "") != project_id:
        raise ValueError("Opportunity not found")
    return opportunity


@router.post("/projects/{project_id}/opportunities/{opportunity_id}/refresh")
@hx_error("Could not create the refresh proposal.")
def create_refresh(request: Request, project_id: str, opportunity_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    from app.services.content_refresh import queue_refresh

    opportunity = _load_opportunity(request.state.pb, project_id, opportunity_id)
    OpportunityRepo(request.state.pb).set_status(opportunity_id, "approved")
    queue_refresh(
        request.state.pb,
        project_id=project_id,
        article_id=str(opportunity["article"]),
        opportunity_id=opportunity_id,
    )
    return success_response(
        "Refresh proposal queued — review the diff before pushing.",
        extra_events={"refreshOpportunities": True, "refreshJobs": True},
    )


@router.post("/projects/{project_id}/opportunities/{opportunity_id}/apply")
@hx_error("Could not apply the refresh.")
def apply_refresh(request: Request, project_id: str, opportunity_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    from app.services.content_refresh import queue_refresh

    opportunity = _load_opportunity(request.state.pb, project_id, opportunity_id)
    queue_refresh(
        request.state.pb,
        project_id=project_id,
        article_id=str(opportunity["article"]),
        opportunity_id=opportunity_id,
        apply=True,
    )
    return success_response(
        "Refresh queued; WordPress will be read back before it counts as done.",
        extra_events={"refreshOpportunities": True, "refreshJobs": True},
    )


@router.post("/projects/{project_id}/opportunities/{opportunity_id}/dismiss")
@hx_error("Could not dismiss the opportunity.")
def dismiss_opportunity(request: Request, project_id: str, opportunity_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    _load_opportunity(request.state.pb, project_id, opportunity_id)
    OpportunityRepo(request.state.pb).set_status(opportunity_id, "dismissed")
    return success_response("Opportunity dismissed.", extra_events={"refreshOpportunities": True})


@router.post("/projects/{project_id}/opportunities/bulk")
@hx_error("Could not update the selected opportunities.")
def bulk_opportunities(
    request: Request,
    project_id: str,
    action: str = Form(""),
    opportunity_ids: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    ids = [item.strip() for item in opportunity_ids.split(",") if item.strip()]
    if not ids:
        return error_response("Select at least one opportunity.")
    if action not in ("refresh", "apply", "dismiss"):
        return error_response("Unknown bulk action")
    from app.services.content_refresh import queue_refresh

    repo = OpportunityRepo(request.state.pb)
    queued = 0
    for opportunity_id in ids:
        opportunity = repo.get(opportunity_id)
        if not opportunity or str(opportunity.get("project") or "") != project_id:
            continue
        if action == "dismiss":
            repo.set_status(opportunity_id, "dismissed")
            continue
        queue_refresh(
            request.state.pb,
            project_id=project_id,
            article_id=str(opportunity["article"]),
            opportunity_id=opportunity_id,
            apply=action == "apply",
        )
        queued += 1
    return success_response(
        f"{queued or len(ids)} opportunit{'y' if (queued or len(ids)) == 1 else 'ies'} queued.",
        extra_events={"refreshOpportunities": True, "refreshJobs": True},
    )


@router.get(
    "/projects/{project_id}/opportunities/{opportunity_id}/diff", response_class=HTMLResponse
)
def opportunity_diff(request: Request, project_id: str, opportunity_id: str):
    require_project_access(request, project_id)
    try:
        opportunity = _load_opportunity(request.state.pb, project_id, opportunity_id)
    except ValueError:
        return error_response("Opportunity not found")
    article = ArticleRepo(request.state.pb).get(str(opportunity.get("article") or ""))
    if not article:
        return error_response("Article not found")
    from app.domain.content_refresh import section_blocks
    from app.domain.link_audit import visible_text

    proposal = (opportunity.get("proposedChange") or {}).get("proposal") or {}
    blocks = {
        block.heading.casefold(): block
        for block in section_blocks(str(article.get("finalHtml") or ""))
    }
    changes = []
    for section in proposal.get("sections") or []:
        heading = str(section.get("heading") or "")
        key = str(section.get("key") or "")
        before = ""
        for candidate in (heading, key):
            block = blocks.get(candidate.casefold())
            if block:
                before = visible_text(
                    str(article.get("finalHtml") or "")[block.body_start : block.end]
                )
                break
        changes.append(
            {
                "key": key,
                "heading": heading,
                "before": before,
                "after": visible_text(str(section.get("html") or "")),
                "isNew": not before,
            }
        )
    return templates.TemplateResponse(
        request,
        "pages/projects/tabs/_refresh_diff.html",
        {
            "project": {"id": project_id},
            "opportunity": opportunity,
            "article": article,
            "changes": changes,
            "proposal": proposal,
            "metaBefore": article.get("metaDescription") or "",
            "metaAfter": proposal.get("metaDescription") or "",
            "titleBefore": article.get("title") or "",
            "titleAfter": proposal.get("title") or "",
        },
    )
