"""Content refresh job (`content_refresh`).

The deterministic opportunity engine decides *whether* a page deserves work;
the review model proposes *what* changes. The model never rewrites the whole
article: its strict JSON output names sections by outline key, and the splicer
replaces only those blocks. Guards reject a proposal that drifts too far:

- word count ±15%
- no new external links
- the topic keyword stays in the title
- slug and URL never change
- a checkpoint revision is saved before the article changes
- approval is required unless `contentRefresh.autoApply` is on
- link repair is re-run after the splice
- the WordPress copy is read back and the new title/meta/section text verified
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from structlog import get_logger

from app.domain.content_refresh import apply_refresh, external_hrefs, word_count
from app.domain.parsing import extract_json
from app.jobs.context import JobContext
from app.jobs.handlers import register_job
from app.providers.base import GenerationParams, PermanentError
from app.repositories.articles import ArticleRepo
from app.repositories.jobs import JobRepo, now_utc, pb_dt
from app.repositories.projects import ProjectSettingsRepo
from app.repositories.search_console import (
    OpportunityRepo,
    SearchPerformanceRepo,
    SearchQueryRepo,
)
from app.repositories.topics import TopicRepo
from app.services.revisions import RevisionService

logger = get_logger(__name__)

WORD_TOLERANCE = 0.15
SNIPPET_CHARS = 120

_OUTPUT_RULES = """
Return ONLY JSON in this exact shape:
{"title": "optional title, or empty to keep",
 "metaDescription": "optional meta description, or empty to keep",
 "sections": [{"key": "exact outline section key", "heading": "heading", "html": "section HTML"}],
 "notes": "short explanation of the evidence used"}
Only include sections that must change. Use the article outline keys supplied
in the article metadata; a key not in the outline adds a genuinely new section.
Do not rewrite untouched sections. No markdown fences, no commentary.
"""


def _generation_params(ctx: JobContext) -> GenerationParams:
    cfg = ctx.config.role_llm("review")
    return GenerationParams(
        temperature=float(cfg.get("temperature") or 0.4),
        max_tokens=int(cfg.get("max_tokens") or 4096),
        timeout=float(cfg.get("timeout") or 120.0),
    )


def _hash(html: str) -> str:
    return hashlib.sha256((html or "").encode("utf-8")).hexdigest()


def _outline_keys(article: dict[str, Any]) -> dict[str, str]:
    outline = article.get("outline") or {}
    sections = outline.get("sections") if isinstance(outline, dict) else None
    keys: dict[str, str] = {}
    for section in sections or []:
        if not isinstance(section, dict):
            continue
        key = str(section.get("key") or "").strip()
        heading = str(section.get("heading") or "").strip()
        if key and heading:
            keys[key] = heading
    return keys


def _query_rows(
    ctx: JobContext, article: dict[str, Any], opportunity: dict[str, Any]
) -> list[dict]:
    page = str(article.get("wordpressUrl") or "")
    rows = SearchQueryRepo(ctx.pb).list_for_page(ctx.project_id, page, per_page=20) if page else []
    if rows:
        return rows
    evidence = opportunity.get("evidence") or {}
    if evidence.get("query"):
        return [
            {
                "query": evidence.get("query"),
                "clicks": evidence.get("queryClicks") or 0,
                "impressions": evidence.get("queryImpressions") or 0,
                "position": evidence.get("queryPosition") or 0,
            }
        ]
    return []


def _performance_rows(ctx: JobContext, article: dict[str, Any]) -> list[dict]:
    page = str(article.get("wordpressUrl") or "")
    if not page:
        return []
    return SearchPerformanceRepo(ctx.pb).list_for_page(ctx.project_id, page)


def _article_payload(article: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": article.get("title") or "",
        "slug": article.get("slug") or "",
        "metaDescription": article.get("metaDescription") or "",
        "content": article.get("finalHtml") or "",
        "outline": article.get("outline") or {},
    }


async def _generate_proposal(
    ctx: JobContext, article: dict[str, Any], opportunity: dict[str, Any]
) -> dict[str, Any]:
    from app.services.prompt_service import PromptService

    queries = _query_rows(ctx, article, opportunity)
    performance = _performance_rows(ctx, article)
    service = PromptService(ctx.pb, ctx.registry)
    article_payload = _article_payload(article)
    context = service.build_context(
        ctx.config,
        article=article_payload,
        research=json.dumps(article_payload.get("outline") or {}, ensure_ascii=False)[:12000],
        extra={
            "search_console_queries": json.dumps(queries, ensure_ascii=False)[:16000],
            "search_performance": json.dumps(performance, ensure_ascii=False)[:16000],
            "rankings": json.dumps(
                [
                    {
                        "query": row.get("query"),
                        "position": row.get("position"),
                        "clicks": row.get("clicks"),
                        "impressions": row.get("impressions"),
                    }
                    for row in queries
                ],
                ensure_ascii=False,
            )[:12000],
            "related_queries": json.dumps(queries[:10], ensure_ascii=False)[:12000],
        },
    )
    system_raw = ctx.config.prompt("content_refresh_system")
    system = service.render(system_raw, context) if system_raw else ""
    system = f"{system}\n\n{_OUTPUT_RULES}".strip()
    focus = {
        "kind": opportunity.get("kind"),
        "severity": opportunity.get("severity"),
        "evidence": opportunity.get("evidence") or {},
        "proposedChange": opportunity.get("proposedChange") or {},
    }
    user = (
        "Apply this approved refresh opportunity. Base every change on the supplied "
        "Search Console evidence; do not invent demand, rankings or claims.\n\n"
        + json.dumps(focus, ensure_ascii=False)[:8000]
    )
    raw = await ctx.providers.llm_for("review").generate(
        system=system, user=user, params=_generation_params(ctx)
    )
    data = extract_json(raw.text)
    from app.schemas.llm import RefreshProposal

    proposal = RefreshProposal.parse_llm(data)
    if not (proposal.title or proposal.metaDescription or proposal.sections):
        return {"noChange": True, "notes": proposal.notes, "generatedAt": pb_dt(now_utc())}
    return {
        "title": proposal.title,
        "metaDescription": proposal.metaDescription,
        "sections": [section.model_dump() for section in proposal.sections],
        "notes": proposal.notes,
        "generatedAt": pb_dt(now_utc()),
    }


def _apply_guards(
    article: dict[str, Any],
    proposal: dict[str, Any],
    *,
    keyword: str,
) -> tuple[str, str, str, list[str]]:
    """Return (html, title, meta, warnings) or raise when a guard fails."""
    before = str(article.get("finalHtml") or "")
    keys = _outline_keys(article)
    applied = apply_refresh(before, list(proposal.get("sections") or []), key_to_heading=keys)
    after = applied.html
    before_words = word_count(before)
    after_words = word_count(after)
    if before_words and abs(after_words - before_words) / before_words > WORD_TOLERANCE:
        raise ValueError(
            f"refresh rejected: word count moved from {before_words} to {after_words} "
            f"(limit ±{int(WORD_TOLERANCE * 100)}%)"
        )
    added_external = external_hrefs(after) - external_hrefs(before)
    if added_external:
        raise ValueError(
            "refresh rejected: it adds external links ("
            + ", ".join(sorted(added_external)[:3])
            + ")"
        )
    warnings: list[str] = []
    title = str(proposal.get("title") or "").strip()
    if title and keyword and keyword.casefold() not in title.casefold():
        warnings.append("proposed title dropped the topic keyword — title kept")
        title = ""
    meta = str(proposal.get("metaDescription") or "").strip()
    return (
        after,
        title or str(article.get("title") or ""),
        meta or str(article.get("metaDescription") or ""),
        warnings,
    )


def _store_proposal(
    repo: OpportunityRepo, opportunity: dict[str, Any], proposal: dict[str, Any]
) -> dict[str, Any]:
    current = dict(opportunity.get("proposedChange") or {})
    current["proposal"] = proposal
    return repo.update(str(opportunity["id"]), {"proposedChange": current})


def _queue_publish(ctx: JobContext, article: dict[str, Any], opportunity: dict[str, Any]) -> str:
    job = JobRepo(ctx.pb).create(
        project=ctx.project_id,
        type="publish_article",
        payload={
            "articleId": article["id"],
            "action": "update",
            "opportunityId": opportunity["id"],
        },
        idempotency_key=f"refresh:publish:{article['id']}:{opportunity['id']}",
        max_attempts=5,
        entity_type="article",
        entity_id=str(article["id"]),
    )
    return str(job.get("id") or "")


def _queue_link_audit(ctx: JobContext, article_id: str) -> None:
    JobRepo(ctx.pb).create(
        project=ctx.project_id,
        type="audit_article_links",
        payload={"articleId": article_id, "httpCheck": False},
        idempotency_key=f"refresh:links:{article_id}:{int(now_utc().timestamp())}",
        max_attempts=3,
        entity_type="article",
        entity_id=article_id,
    )


@register_job("content_refresh")
async def handle_content_refresh(ctx: JobContext) -> dict[str, Any]:
    article_id = str(ctx.payload().get("articleId") or "")
    opportunity_id = str(ctx.payload().get("opportunityId") or "")
    if not article_id or not opportunity_id:
        raise ValueError("content_refresh payload needs articleId and opportunityId")

    articles = ArticleRepo(ctx.pb)
    opportunities = OpportunityRepo(ctx.pb)
    article = articles.get(article_id)
    opportunity = opportunities.get(opportunity_id)
    if not article:
        raise ValueError(f"article not found: {article_id}")
    if not opportunity or str(opportunity.get("article") or "") != article_id:
        raise ValueError(f"opportunity not found for this article: {opportunity_id}")

    proposal = dict((opportunity.get("proposedChange") or {}).get("proposal") or {})
    html = str(article.get("finalHtml") or "")
    apply_now = bool(ctx.payload().get("apply"))
    auto = bool((ctx.config.settings.get("contentRefresh") or {}).get("autoApply"))

    if not apply_now:
        if not proposal or proposal.get("beforeHash") != _hash(html):
            generated = await _generate_proposal(ctx, article, opportunity)
            if generated.get("noChange"):
                _store_proposal(opportunities, opportunity, generated)
                ctx.info("content refresh found no evidence-backed change", {"article": article_id})
                return {"articleId": article_id, "noChange": True}
            generated["beforeHash"] = _hash(html)
            proposal = generated
            _store_proposal(opportunities, opportunity, proposal)
            ctx.info(
                "content refresh proposal ready",
                {
                    "article": article_id,
                    "sections": len(proposal.get("sections") or []),
                    "title": bool(proposal.get("title")),
                    "meta": bool(proposal.get("metaDescription")),
                },
            )
        if not auto:
            ctx.progress(100, stage="done", message="Refresh proposal ready for review")
            return {"articleId": article_id, "proposalReady": True}
        apply_now = True

    status = str(opportunity.get("status") or "")
    if status not in ("approved", "open"):
        raise PermanentError(
            f"content refresh requires approval (opportunity status is {status or 'unknown'})"
        )
    if not proposal or proposal.get("beforeHash") != _hash(html):
        proposal = await _generate_proposal(ctx, article, opportunity)
        if proposal.get("noChange"):
            _store_proposal(opportunities, opportunity, proposal)
            return {"articleId": article_id, "noChange": True}
        proposal["beforeHash"] = _hash(html)
        _store_proposal(opportunities, opportunity, proposal)

    topic = TopicRepo(ctx.pb).get(str(article.get("topicId") or ""))
    keyword = str((topic or {}).get("keyword") or "").strip()
    after, title, meta, warnings = _apply_guards(article, proposal, keyword=keyword)
    if (
        after == html
        and title == article.get("title")
        and meta == (article.get("metaDescription") or "")
    ):
        ctx.info("content refresh made no byte change", {"article": article_id})
        return {"articleId": article_id, "changed": False}

    revision = RevisionService(ctx.pb).snapshot(
        article,
        "checkpoint",
        note=f"content refresh {opportunity_id} (before push)",
    )
    updates: dict[str, Any] = {
        "finalHtml": after,
        "wordCount": word_count(after),
    }
    if title and title != article.get("title"):
        updates["title"] = title
    if meta and meta != (article.get("metaDescription") or ""):
        updates["metaDescription"] = meta
    articles.update(article_id, updates)

    stored = dict(proposal)
    stored.update(
        {
            "appliedAt": pb_dt(now_utc()),
            "appliedHash": _hash(after),
            "beforeWordCount": word_count(html),
            "afterWordCount": word_count(after),
            "titleChanged": bool(updates.get("title")),
            "metaChanged": bool(updates.get("metaDescription")),
            "warnings": warnings,
            "revision": revision.get("revision"),
        }
    )
    _store_proposal(opportunities, opportunity, stored)

    publish_job = _queue_publish(ctx, article, opportunity)
    _queue_link_audit(ctx, article_id)
    ctx.progress(100, stage="done", message="Refresh applied; publish queued")
    ctx.info(
        "content refresh applied",
        {
            "article": article_id,
            "revision": revision.get("revision"),
            "publishJob": publish_job,
            "changedSections": len(proposal.get("sections") or []),
        },
    )
    return {
        "articleId": article_id,
        "publishJob": publish_job,
        "revision": revision.get("revision"),
        "applied": True,
    }


# ---------------------------------------------------------------------------
# Read-back verification (called from publishing_service after a successful push)
# ---------------------------------------------------------------------------
async def verify_refresh_after_push(
    ctx: JobContext,
    *,
    opportunity_id: str,
    article: dict[str, Any],
    post_id: int,
    publisher: Any,
) -> dict[str, Any]:
    opportunities = OpportunityRepo(ctx.pb)
    opportunity = opportunities.get(opportunity_id)
    if not opportunity:
        return {"verified": False, "reason": "opportunity missing"}
    change = dict(opportunity.get("proposedChange") or {})
    proposal = dict(change.get("proposal") or {})
    try:
        readback = await publisher.get_post(post_id)
    except Exception as exc:  # noqa: BLE001 - verification must not fail a publish
        ctx.warning(
            "content refresh read-back failed",
            {"opportunity": opportunity_id, "error": str(exc)[:300]},
        )
        return {"verified": False, "reason": "read-back failed"}
    if readback is None:
        return {"verified": False, "reason": "read-back empty"}

    from app.domain.link_audit import visible_text

    missing: list[str] = []
    remote_title = str(getattr(readback, "title", "") or "").strip()
    expected_title = str(article.get("title") or "").strip()
    if expected_title and remote_title and expected_title != remote_title:
        missing.append("title")

    expected_meta = str(article.get("metaDescription") or "").strip()
    if expected_meta:
        remote_meta = visible_text(str(getattr(readback, "excerpt", "") or ""))
        if expected_meta.casefold() not in remote_meta.casefold():
            missing.append("meta description")

    remote_text = visible_text(str(getattr(readback, "content_html", "") or ""))
    for section in proposal.get("sections") or []:
        snippet = visible_text(str(section.get("html") or ""))[:SNIPPET_CHARS]
        if snippet and snippet.casefold() not in remote_text.casefold():
            missing.append(f"section text: {section.get('heading') or section.get('key') or '?'}")

    change["verification"] = {
        "checkedAt": pb_dt(now_utc()),
        "verified": not missing,
        "missing": missing,
    }
    opportunities.update(opportunity_id, {"proposedChange": change})
    if missing:
        ctx.warning(
            "WordPress did not keep the whole content refresh",
            {"opportunity": opportunity_id, "missing": missing},
        )
        return {"verified": False, "missing": missing}

    opportunities.set_status(opportunity_id, "done")
    ctx.info("content refresh verified by read-back", {"opportunity": opportunity_id})
    return {"verified": True, "missing": []}


def queue_refresh(
    pb: Any,
    *,
    project_id: str,
    article_id: str,
    opportunity_id: str,
    apply: bool = False,
) -> dict[str, Any]:
    """Enqueue a proposal/apply run. Approval is the caller's decision."""
    if apply:
        OpportunityRepo(pb).set_status(opportunity_id, "approved")
    return JobRepo(pb).create(
        project=project_id,
        type="content_refresh",
        payload={
            "articleId": article_id,
            "opportunityId": opportunity_id,
            "apply": bool(apply),
        },
        idempotency_key=f"refresh:{article_id}:{opportunity_id}:{int(now_utc().timestamp())}",
        max_attempts=3,
        entity_type="article",
        entity_id=article_id,
    )


def approval_required(settings: dict[str, Any]) -> bool:
    return not bool((settings.get("contentRefresh") or {}).get("autoApply"))


def _load_settings(pb: Any, project_id: str) -> dict[str, Any]:
    return ProjectSettingsRepo(pb).get_for_project(project_id)
