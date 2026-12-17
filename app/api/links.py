"""Internal-link audit/repair routes + the Links project tab context.

Read-only tab render, bulk audit/repair queueing, diff fragment and rollback.
Mutations follow the shared HTMX response helpers; long work lives only in
jobs (`audit_article_links`, `repair_article_links`, `publish_article`).
"""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import Any

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.api.deps import (
    is_hx_request,
    require_hx,
    require_project_access,
    require_project_role,
    safe_bool,
    safe_int,
)
from app.api.errors import hx_error
from app.domain.link_repair import apply_repairs
from app.repositories.articles import ArticleRepo
from app.repositories.jobs import JobRepo
from app.repositories.link_fixes import LinkFixRepo
from app.repositories.projects import ProjectSettingsRepo
from app.repositories.revisions import ArticleRevisionRepo
from app.templates import templates
from app.utils import error_response, fanout, success_response

router = APIRouter()

FILTERS = ("", "issues", "unverified", "stale")


def _latest_fixes(pb: Any, project_id: str) -> dict[str, dict[str, Any]]:
    fixes = LinkFixRepo(pb).list_all(
        filter=f'project="{project_id}"',
        sort="-created",
        fields="id,article,status,reason,plan",
    )
    latest: dict[str, dict[str, Any]] = {}
    for fix in fixes:
        latest.setdefault(str(fix.get("article") or ""), fix)
    return latest


def links_tab_context(pb: Any, project_id: str, *, filter: str = "") -> dict[str, Any]:
    """Summary cards + one row per published article (cheap fields only)."""
    chosen = filter if filter in FILTERS else ""
    loaded = fanout(
        {
            "latest": partial(_latest_fixes, pb, project_id),
            "articles": lambda: ArticleRepo(pb).list_all(
                filter=f'project="{project_id}" && status="published"',
                fields="id,title,slug,wordpressUrl,linkAuditedAt,linkIssueCount",
            ),
        }
    )
    latest = loaded["latest"]
    articles = loaded["articles"]
    cutoff = (datetime.now(UTC) - timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S.000Z")
    rows: list[dict[str, Any]] = []
    for article in articles:
        fix = latest.get(str(article.get("id") or ""))
        plan = (fix or {}).get("plan") or {}
        counts = plan.get("counts") or {}
        row = {
            **article,
            "latestFix": {"id": str(fix.get("id") or "")} if fix else None,
            "fixStatus": str((fix or {}).get("status") or ""),
            "inlineLinks": int(plan.get("inlineLinks") or 0),
            "relatedLinks": int(plan.get("relatedLinks") or 0),
            "deadLinks": int(counts.get("dead_internal") or 0),
            "issueCount": int(article.get("linkIssueCount") or 0),
            "coverage": bool(plan.get("coverageAfter")),
            "needsReview": bool(plan.get("needsReview")),
        }
        if chosen == "issues" and not row["issueCount"] and not row["needsReview"]:
            continue
        if chosen == "unverified" and row["fixStatus"] != "unverified":
            continue
        if chosen == "stale":
            audited_at = str(article.get("linkAuditedAt") or "")
            if audited_at and audited_at >= cutoff:
                continue
        rows.append(row)

    audited_rows = [row for row in rows if row.get("linkAuditedAt")]
    covered = [row for row in audited_rows if row.get("coverage")]
    plans = [
        (fix.get("plan") or {})
        for fix in latest.values()
        if str(fix.get("status") or "") not in ("rolled_back", "skipped")
    ]
    summary = {
        "published": len(articles),
        "audited": len([row for row in articles if row.get("linkAuditedAt")]),
        "coveragePct": round(100 * len(covered) / len(audited_rows)) if audited_rows else 0,
        "related": sum(int((plan.get("counts") or {}).get("related_block") or 0) for plan in plans),
        "dead": sum(int((plan.get("counts") or {}).get("dead_internal") or 0) for plan in plans),
        "unverified": sum(
            1 for fix in latest.values() if str(fix.get("status") or "") == "unverified"
        ),
        "issues": sum(int(row.get("issueCount") or 0) for row in articles),
    }
    return {
        "link_rows": rows,
        "link_summary": summary,
        "link_filter": chosen,
        "link_fixes": [
            {
                "id": str(fix.get("id") or ""),
                "status": str(fix.get("status") or ""),
                "reason": str(fix.get("reason") or ""),
            }
            for fix in latest.values()
            if str(fix.get("status") or "") in ("unverified", "planned")
        ][:20],
    }


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
PILOT_STEP = 50


def _pilot_rows(pb: Any, project_id: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Pilot 20 → 50 → the rest, so mass edits never hit a whole site at once.

    Explicit `article_ids` bypasses this (the bulk bar and per-row buttons).
    A second bulk run continues with the next batch; re-auditing everything on
    every click is both wasteful and the exact overload the pilot prevents.
    """
    if not rows:
        return rows
    settings = ProjectSettingsRepo(pb).get_for_project(project_id)
    config = settings.get("linkRepair") or {}
    pilot = max(1, int(config.get("pilotBatch") or 20))
    audited = [row for row in rows if row.get("linkAuditedAt")]
    if not audited:
        limit = pilot
    elif len(audited) < pilot + PILOT_STEP:
        limit = PILOT_STEP
    else:
        limit = len(rows)
    pending = [row for row in rows if not row.get("linkAuditedAt")]
    remaining = sorted(audited, key=lambda row: str(row.get("linkAuditedAt") or ""))
    return (pending + remaining)[:limit]


@router.get("/projects/{project_id}/links")
def links_page(request: Request, project_id: str):
    require_project_access(request, project_id)
    return RedirectResponse(url=f"/projects/{project_id}?tab=links", status_code=303)


@router.post("/projects/{project_id}/links/audit")
@hx_error("Could not queue the link audit.")
def links_audit(
    request: Request,
    project_id: str,
    article_ids: str = Form(""),
    http_check: str = Form("0"),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    repo = ArticleRepo(request.state.pb)
    ids = [item.strip() for item in article_ids.split(",") if item.strip()]
    if ids:
        rows = [row for row in repo.get_many(ids) if str(row.get("project")) == project_id]
    else:
        rows = repo.list_all(
            filter=f'project="{project_id}" && status="published"',
            fields="id,project,finalHtml,wordpressUrl,linkAuditedAt",
        )
        rows = _pilot_rows(request.state.pb, project_id, rows)
    jobs = JobRepo(request.state.pb)
    queued = 0
    for row in rows:
        article_id = str(row.get("id") or "")
        if not article_id:
            continue
        jobs.create(
            project=project_id,
            type="audit_article_links",
            payload={
                "articleId": article_id,
                "httpCheck": safe_bool(http_check),
            },
            idempotency_key=f"links:audit:{article_id}:{int(time.time())}",
            max_attempts=3,
            entity_type="article",
            entity_id=article_id,
        )
        queued += 1
    if not queued:
        return error_response("No published articles to audit")
    return success_response(
        f"Auditing {queued} article(s)…",
        extra_events={"refreshLinks": True},
    )


@router.post("/projects/{project_id}/links/repair")
@hx_error("Could not queue the link repair.")
def links_repair(
    request: Request,
    project_id: str,
    article_ids: str = Form(""),
    fix_ids: str = Form(""),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    fixes = LinkFixRepo(request.state.pb)
    chosen: list[dict[str, Any]] = []
    fix_id_list = [item.strip() for item in fix_ids.split(",") if item.strip()]
    article_id_list = [item.strip() for item in article_ids.split(",") if item.strip()]
    for fix_id in fix_id_list:
        fix = fixes.get(fix_id)
        if fix and str(fix.get("project")) == project_id:
            chosen.append(fix)
    if not chosen:
        for article_id in article_id_list:
            fix = fixes.first(
                filter=f'project="{project_id}" && article="{article_id}" && status="planned"',
                sort="-created",
            )
            if fix:
                chosen.append(fix)
    if not chosen and not fix_id_list and not article_id_list:
        # The toolbar button has no selection: apply every planned fix.
        chosen = fixes.list_all(
            filter=f'project="{project_id}" && status="planned"', sort="created"
        )
    if not chosen:
        return error_response("No planned fix selected — run an audit first")
    jobs = JobRepo(request.state.pb)
    queued = 0
    for fix in chosen:
        if str(fix.get("status") or "") != "planned":
            continue
        article_id = str(fix.get("article") or "")
        jobs.create(
            project=project_id,
            type="repair_article_links",
            payload={"articleId": article_id, "fixId": fix["id"]},
            idempotency_key=f"links:repair:{fix['id']}:manual:{int(time.time())}",
            max_attempts=3,
            entity_type="article",
            entity_id=article_id,
        )
        queued += 1
    if not queued:
        return error_response("The selected fixes are not in the planned state")
    return success_response(
        f"Repairing {queued} article(s)…",
        extra_events={"refreshLinks": True},
    )


@router.post("/projects/{project_id}/links/settings")
@hx_error("Could not save the link repair settings.")
def links_settings(
    request: Request,
    project_id: str,
    auto_apply: str = Form(""),
    max_per_paragraph: str = Form("1"),
    max_per_article: str = Form("4"),
    min_paragraph_chars: str = Form("80"),
    pilot_batch: str = Form("20"),
):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    ProjectSettingsRepo(request.state.pb).upsert(
        project_id,
        {
            "linkRepair": {
                "autoApply": safe_bool(auto_apply),
                "maxPerParagraph": max(1, safe_int(max_per_paragraph, 1)),
                "maxPerArticle": max(1, safe_int(max_per_article, 4)),
                "minParagraphChars": max(0, safe_int(min_paragraph_chars, 80)),
                "pilotBatch": max(1, safe_int(pilot_batch, 20)),
            }
        },
    )
    return success_response("Link repair settings saved", extra_events={"refreshLinks": True})


@router.get("/projects/{project_id}/links/fixes/{fix_id}", response_class=HTMLResponse)
def link_fix_detail(request: Request, project_id: str, fix_id: str):
    try:
        require_project_access(request, project_id)
    except PermissionError:
        if is_hx_request(request):
            return error_response("Project not found or access denied")
        raise
    fixes = LinkFixRepo(request.state.pb)
    fix = fixes.get(fix_id)
    if not fix or str(fix.get("project") or "") != project_id:
        return HTMLResponse('<p class="text-sm text-error">Link fix not found.</p>')
    article = ArticleRepo(request.state.pb).get(str(fix.get("article") or "")) or {}
    plan = fix.get("plan") or {}
    operations = plan.get("operations") or []
    before_html = ""
    if int(fix.get("beforeRevision") or 0):
        revision = ArticleRevisionRepo(request.state.pb).get_by_revision(
            str(fix.get("article") or ""), int(fix.get("beforeRevision") or 0)
        )
        before_html = str(((revision or {}).get("snapshot") or {}).get("finalHtml") or "")
    after_html = apply_repairs(before_html, operations) if before_html else ""
    diffs = []
    for op in operations:
        if op.get("op") != "wrap":
            continue
        anchor = str(op.get("anchor") or "")
        paragraph_index = int(op.get("paragraphIndex") or 0)
        diffs.append(
            {
                "anchor": anchor,
                "href": op.get("href") or "",
                "paragraphIndex": paragraph_index,
                "before": _paragraph_containing(before_html, anchor, paragraph_index),
                "after": _paragraph_containing(after_html, anchor, paragraph_index),
            }
        )
    return templates.TemplateResponse(
        request,
        "pages/projects/tabs/_link_diff.html",
        {
            "project": {"id": project_id},
            "fix": fix,
            "article": article,
            "operations": operations,
            "issues": plan.get("issues") or [],
            "missing": fix.get("missingAfterPush") or [],
            "diffs": diffs,
        },
    )


@router.post("/projects/{project_id}/links/fixes/{fix_id}/rollback")
@hx_error("Could not roll back the link repair.")
def link_fix_rollback(request: Request, project_id: str, fix_id: str):
    require_hx(request)
    require_project_access(request, project_id)
    require_project_role(request, project_id)
    fixes = LinkFixRepo(request.state.pb)
    fix = fixes.get(fix_id)
    if not fix or str(fix.get("project") or "") != project_id:
        return error_response("Link fix not found")
    if str(fix.get("status") or "") not in ("applied", "unverified", "verified"):
        return error_response("Only an applied repair can be rolled back")
    revision_number = int(fix.get("beforeRevision") or 0)
    if not revision_number:
        return error_response("This repair has no checkpoint revision")
    revision = ArticleRevisionRepo(request.state.pb).get_by_revision(
        str(fix.get("article") or ""), revision_number
    )
    snapshot = (revision or {}).get("snapshot") or {}
    html = str(snapshot.get("finalHtml") or "")
    if not html:
        return error_response("The checkpoint has no article content")
    articles = ArticleRepo(request.state.pb)
    article = articles.get(str(fix.get("article") or ""))
    if not article:
        return error_response("Article not found")

    from app.services.revisions import RevisionService

    RevisionService(request.state.pb).snapshot(
        article, "rollback", note=f"rollback of link fix {fix_id}", created_by="user"
    )
    articles.update(
        str(article["id"]),
        {"finalHtml": html, "wordCount": len(_visible(html).split())},
    )
    fixes.set_status(fix_id, "rolled_back", reason="rolled back by user")
    JobRepo(request.state.pb).create(
        project=project_id,
        type="publish_article",
        payload={"articleId": article["id"], "action": "update", "rollbackFixId": fix_id},
        idempotency_key=f"links:rollback:{fix_id}:{int(time.time())}",
        max_attempts=5,
        entity_type="article",
        entity_id=str(article["id"]),
    )
    return success_response("Repair rolled back; the previous links are being restored")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _visible(html: str) -> str:
    from app.domain.link_audit import visible_text

    return visible_text(html)


def _paragraph_containing(html: str, needle: str, index: int) -> str:
    from app.domain.link_audit import scan

    parsed = scan(html)
    if 0 <= index < len(parsed.paragraphs):
        start, end = parsed.paragraphs[index]
        text = _visible(html[start:end])
        if text:
            return text
    for start, end in parsed.paragraphs:
        text = _visible(html[start:end])
        if needle and needle in text:
            return text
    return ""
