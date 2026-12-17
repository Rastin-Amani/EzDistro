"""Link audit + repair job handlers, inventory loading and write-back verification.

The pure planners live in ``app/domain/link_audit.py`` and
``app/domain/link_repair.py``. This module is the only place that touches
PocketBase, WordPress read-back and the job queue for that feature.

One job per article, never one giant loop: the queue isolates failures, retries
and leases. A bulk audit is 500 cheap per-article jobs.
"""

from __future__ import annotations

import asyncio
import hashlib
import html as _html
from collections.abc import Iterable
from typing import Any

from app.domain.link_audit import (
    Anchor,
    LinkTarget,
    normalize_href,
    scan,
    visible_text,
)
from app.domain.link_repair import (
    RepairOptions,
    apply_repairs,
    plan_repairs,
)
from app.jobs.context import JobContext
from app.jobs.handlers import register_job
from app.providers.base import PermanentError
from app.repositories.articles import ArticleRepo
from app.repositories.jobs import JobRepo
from app.repositories.link_fixes import LinkFixRepo
from app.repositories.topics import TopicRepo

MAX_HTTP_CHECKS = 50
HTTP_TIMEOUT_SECONDS = 8.0
HTTP_CONCURRENCY = 5
WORD_COUNT_TOLERANCE = 0.02


def content_hash(html: str) -> str:
    return hashlib.sha256((html or "").encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Inventory / targets / options (shared with the API + new-article assembler)
# ---------------------------------------------------------------------------
def link_inventory(pb: Any, project_id: str, *, exclude_article: str = "") -> list[LinkTarget]:
    """Every published page with a real URL — including WordPress mirrors."""
    rows = ArticleRepo(pb).list_all(
        filter=f'project="{project_id}" && status="published"',
        fields="id,title,topicId,wordpressUrl,wordpressPostId",
    )
    keyword_by_topic = {
        str(topic["id"]): str(topic.get("keyword") or "")
        for topic in TopicRepo(pb).list_all(filter=f'project="{project_id}"', fields="id,keyword")
    }
    seen: set[str] = set()
    targets: list[LinkTarget] = []
    for row in rows:
        if str(row.get("id") or "") == exclude_article:
            continue
        url = str(row.get("wordpressUrl") or "").strip()
        key = normalize_href(url)
        if not url or key in seen:
            continue
        seen.add(key)
        target = LinkTarget(
            url=url,
            title=str(row.get("title") or ""),
            keyword=keyword_by_topic.get(str(row.get("topicId") or ""), ""),
            post_id=int(row.get("wordpressPostId") or 0),
        )
        targets.append(target)
    return targets


def outline_targets(article: dict[str, Any]) -> list[LinkTarget]:
    """Links the outline promised to the article (deduplicated by URL)."""
    seen: set[str] = set()
    targets: list[LinkTarget] = []
    for section in (article.get("outline") or {}).get("sections") or []:
        for link in section.get("internal_links") or []:
            url = str(link.get("url") or "").strip()
            key = normalize_href(url)
            if not url or key in seen:
                continue
            seen.add(key)
            title = str(link.get("title") or "")
            anchor = str(link.get("anchor_text") or "")
            targets.append(LinkTarget(url=url, title=title, keyword=anchor or title))
    return targets


def candidate_targets(pb: Any, project_id: str, article: dict[str, Any]) -> list[LinkTarget]:
    """Lexically related published pages — inbound links for an article with no outline."""
    from app.services.internal_linking import DEFAULT_MAX_LINKS, published_link_candidates

    rows = published_link_candidates(
        pb,
        project_id,
        query=str(article.get("title") or ""),
        exclude_ids={str(article.get("id") or "")},
        exclude_url=str(article.get("wordpressUrl") or ""),
        max_links=DEFAULT_MAX_LINKS,
    )
    return [
        LinkTarget(
            url=str(row.get("url") or ""),
            title=str(row.get("title") or ""),
            keyword=str(row.get("keyword") or row.get("anchor_text") or ""),
            post_id=int(row.get("postId") or 0),
        )
        for row in rows
        if row.get("url")
    ]


def repair_options(settings: dict[str, Any]) -> RepairOptions:
    config = settings.get("linkRepair") or {}
    if not isinstance(config, dict):
        config = {}
    return RepairOptions(
        max_per_paragraph=max(1, int(config.get("maxPerParagraph") or 1)),
        max_per_article=max(1, int(config.get("maxPerArticle") or 4)),
        min_paragraph_chars=max(0, int(config.get("minParagraphChars") or 80)),
        keep_related_max=3,
    )


def auto_apply(settings: dict[str, Any]) -> bool:
    config = settings.get("linkRepair") or {}
    if not isinstance(config, dict):
        return True
    return bool(config.get("autoApply", True))


# ---------------------------------------------------------------------------
# Job: audit_article_links
# ---------------------------------------------------------------------------
@register_job("audit_article_links")
async def handle_audit_article_links(ctx: JobContext) -> dict[str, Any]:
    article_id = str(ctx.payload().get("articleId") or "")
    if not article_id:
        raise ValueError("audit_article_links payload is missing articleId")

    repo = ArticleRepo(ctx.pb)
    article = repo.get(article_id)
    if not article:
        raise ValueError(f"article not found: {article_id}")
    html = str(article.get("finalHtml") or "")
    if not html.strip():
        ctx.info("link audit skipped: empty article", {"article": article_id})
        return {"articleId": article_id, "skipped": "empty"}

    article_url = str(article.get("wordpressUrl") or "")
    inventory = link_inventory(ctx.pb, ctx.project_id, exclude_article=article_id)
    targets = outline_targets(article)
    candidates = candidate_targets(ctx.pb, ctx.project_id, article)
    dead: set[str] = set()
    if str(ctx.payload().get("httpCheck") or "").lower() in ("1", "true", "on", "yes"):
        dead = await _confirmed_dead_urls(html, article_url, ctx)

    options = repair_options(ctx.config.settings)
    plan = plan_repairs(
        html,
        inventory,
        targets,
        soft_targets=candidates,
        article_url=article_url,
        dead_urls=dead,
        options=options,
    )
    fixes = LinkFixRepo(ctx.pb)
    fix = fixes.create(
        project=ctx.project_id,
        article=article_id,
        status="planned",
        reason=plan.reason,
        plan=plan.to_dict(),
        before_hash=content_hash(html),
        checked_links=plan.checked_links,
        placed_links=plan.placed_links,
    )
    repo.set_link_audit(article_id, len(plan.issues))

    queued = ""
    if plan.operations and auto_apply(ctx.config.settings):
        queued = _queue_repair(ctx, article_id=article_id, fix_id=fix["id"], reason="auto-apply")
    ctx.info(
        "link audit finished",
        {
            "article": article_id,
            "issues": len(plan.issues),
            "operations": len(plan.operations),
            "fix": fix["id"],
        },
    )
    ctx.progress(100, stage="done", message="Link audit finished")
    return {
        "articleId": article_id,
        "fixId": fix["id"],
        "issues": len(plan.issues),
        "operations": len(plan.operations),
        "coverage": plan.coverage_after,
        "repairJob": queued,
    }


# ---------------------------------------------------------------------------
# Job: repair_article_links
# ---------------------------------------------------------------------------
@register_job("repair_article_links")
async def handle_repair_article_links(ctx: JobContext) -> dict[str, Any]:
    article_id = str(ctx.payload().get("articleId") or "")
    fix_id = str(ctx.payload().get("fixId") or "")
    if not article_id or not fix_id:
        raise ValueError("repair_article_links payload needs articleId and fixId")

    repo = ArticleRepo(ctx.pb)
    fixes = LinkFixRepo(ctx.pb)
    article = repo.get(article_id)
    fix = fixes.get(fix_id)
    if not article:
        raise ValueError(f"article not found: {article_id}")
    if not fix or str(fix.get("article") or "") != article_id:
        raise ValueError(f"link fix not found: {fix_id}")

    sync_status = str(article.get("syncStatus") or "")
    if sync_status == "update_available":
        raise PermanentError(
            "WordPress changed since the mirror; reconcile it before repairing links",
            details={"article": article_id, "syncStatus": sync_status},
        )
    if str(article.get("status") or "") != "published":
        raise PermanentError(
            "link repair only applies to published articles",
            details={"article": article_id, "status": article.get("status")},
        )
    wp_id = int(article.get("wordpressPostId") or 0)
    if not wp_id:
        raise PermanentError(
            "article has no WordPress post id; repair only applies to live posts",
            details={"article": article_id},
        )
    duplicate = repo.first(
        filter=(f'project="{ctx.project_id}" && wordpressPostId={wp_id} && id!="{article_id}"')
    )
    if duplicate:
        # Two rows pointing at one post means a push would overwrite the other
        # article's live content. Reconcile the mirror before repairing either.
        raise PermanentError(
            "another article already targets this WordPress post; reconcile before repairing links",
            details={
                "article": article_id,
                "wordpressPostId": wp_id,
                "otherArticle": str(duplicate.get("id") or ""),
            },
        )

    html = str(article.get("finalHtml") or "")
    if not html.strip():
        fixes.set_status(fix_id, "skipped", reason="article has no content")
        return {"articleId": article_id, "fixId": fix_id, "skipped": "empty"}

    # The article may have changed since the audit. Re-validating the offsets
    # against the current HTML is mandatory; a stale plan could wrap the wrong
    # characters. A fresh plan is cheap and deterministic.
    plan_data = fix.get("plan") or {}
    if str(fix.get("beforeHash") or "") != content_hash(html):
        inventory = link_inventory(ctx.pb, ctx.project_id, exclude_article=article_id)
        # Preserve the repair's intent: a stale plan still says which pages the
        # article should link to. Without this a rewritten body loses every
        # target because the Related anchors it was derived from are gone.
        intended = outline_targets(article) + _plan_targets(plan_data)
        plan = plan_repairs(
            html,
            inventory,
            intended,
            soft_targets=candidate_targets(ctx.pb, ctx.project_id, article),
            article_url=str(article.get("wordpressUrl") or ""),
            options=repair_options(ctx.config.settings),
        )
        plan_data = plan.to_dict()
        fixes.update(fix_id, {"plan": plan_data, "beforeHash": content_hash(html)})

    operations = plan_data.get("operations") or []
    repaired = apply_repairs(html, operations)
    if not operations or repaired == html:
        fixes.set_status(fix_id, "skipped", reason="no safe operations on the current content")
        return {"articleId": article_id, "fixId": fix_id, "skipped": "no-operations"}

    # Snapshot before mutating: a repair is reversible before it is applied.
    from app.services.revisions import RevisionService

    revision = RevisionService(ctx.pb).snapshot(
        article,
        "checkpoint",
        note=f"before link repair {fix_id}",
        created_by="worker",
    )
    repo.update(
        article_id,
        {
            "finalHtml": repaired,
            "wordCount": len(visible_text(repaired).split()),
        },
    )
    fixes.set_status(
        fix_id,
        "applied",
        beforeRevision=int(revision.get("revision") or 0),
        afterHash=content_hash(repaired),
    )

    # No new publish path: the existing update job pushes the repaired body,
    # then performs the read-back because the payload carries fixId.
    job = JobRepo(ctx.pb).create(
        project=ctx.project_id,
        type="publish_article",
        payload={"articleId": article_id, "action": "update", "fixId": fix_id},
        idempotency_key=f"links:publish:{fix_id}",
        max_attempts=5,
        entity_type="article",
        entity_id=article_id,
    )
    ctx.info(
        "link repair applied",
        {"article": article_id, "fix": fix_id, "operations": len(operations)},
    )
    ctx.progress(100, stage="done", message="Link repair applied")
    return {
        "articleId": article_id,
        "fixId": fix_id,
        "operations": len(operations),
        "publishJob": job["id"],
        "revision": revision.get("revision"),
    }


def _plan_targets(plan: dict[str, Any]) -> list[LinkTarget]:
    """The pages a previous plan intended to link inline (wrap operations)."""
    targets: list[LinkTarget] = []
    for operation in plan.get("operations") or []:
        if operation.get("op") != "wrap":
            continue
        href = _html.unescape(str(operation.get("href") or ""))
        anchor = _html.unescape(str(operation.get("anchor") or ""))
        if href:
            targets.append(LinkTarget(url=href, title=anchor, keyword=anchor))
    return targets


def _queue_repair(ctx: JobContext, *, article_id: str, fix_id: str, reason: str) -> str:
    job = JobRepo(ctx.pb).create(
        project=ctx.project_id,
        type="repair_article_links",
        payload={"articleId": article_id, "fixId": fix_id},
        idempotency_key=f"links:repair:{fix_id}:{reason}",
        max_attempts=3,
        entity_type="article",
        entity_id=article_id,
    )
    return str(job["id"])


# ---------------------------------------------------------------------------
# Optional HTTP confirmation of dead internal URLs
# ---------------------------------------------------------------------------
async def _confirmed_dead_urls(html: str, article_url: str, ctx: JobContext) -> set[str]:
    """GET the internal URLs the inventory does not know; only 404/410 is dead."""
    host = ""
    try:
        from urllib.parse import urlsplit

        host = urlsplit(article_url or "").netloc.lower()
    except ValueError:
        host = ""
    unknown: list[str] = []
    seen: set[str] = set()
    for anchor in scan(html).anchors:
        href = anchor.href.strip()
        if not href or href.startswith(("#", "mailto:", "tel:")):
            continue
        if href.startswith("/"):
            url = f"{article_url.rstrip('/')}{href}" if article_url else ""
        elif host and href.lower().startswith(("http://", "https://")):
            from urllib.parse import urlsplit

            if urlsplit(href).netloc.lower() != host:
                continue
            url = href
        else:
            continue
        key = normalize_href(url)
        if not url or key in seen:
            continue
        seen.add(key)
        unknown.append(url)
    if not unknown:
        return set()

    from app.domain.validation import UnsafeUrlError, validate_url

    dead: set[str] = set()
    semaphore = asyncio.Semaphore(HTTP_CONCURRENCY)

    async def check(url: str) -> None:
        async with semaphore:
            try:
                validate_url(url)
            except UnsafeUrlError:
                return
            try:
                import httpx

                async with httpx.AsyncClient(
                    timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=True
                ) as client:
                    response = await client.head(url)
                    if response.status_code in (403, 405, 501):
                        response = await client.get(url)
                    if response.status_code in (404, 410):
                        dead.add(normalize_href(url))
            except Exception as exc:  # a network error is not a confirmed 404
                ctx.warning(
                    "link audit HTTP check failed",
                    {"url": url, "error": f"{type(exc).__name__}: {exc}"[:200]},
                )

    await asyncio.gather(*(check(url) for url in unknown[:MAX_HTTP_CHECKS]))
    return dead


# ---------------------------------------------------------------------------
# Read-back verification (called by publish_article when payload.fixId exists)
# ---------------------------------------------------------------------------
async def verify_fix_after_push(
    ctx: JobContext,
    *,
    article: dict[str, Any],
    fix_id: str,
    post_id: int,
    local_html: str,
    publisher: Any,
) -> dict[str, Any]:
    """GET the live post, compare it with the plan, and record the verdict.

    A mismatch is a warning/`unverified` row, never a job failure: retrying the
    publish would push identical content again.
    """
    fixes = LinkFixRepo(ctx.pb)
    fix = fixes.get(fix_id)
    if not fix:
        ctx.warning("link fix disappeared before verification", {"fix": fix_id})
        return {"verified": False, "reason": "fix missing"}
    plan = fix.get("plan") or {}
    operations = plan.get("operations") or []
    expected = [
        (
            normalize_href(_html.unescape(str(op.get("href") or "")), ""),
            visible_text(str(op.get("anchor") or "")),
        )
        for op in operations
        if op.get("op") == "wrap"
    ]
    removed_related = any(op.get("op") == "remove_related_block" for op in operations)

    try:
        readback = await publisher.get_post(post_id)
    except Exception as exc:
        ctx.warning(
            "link read-back failed; leaving the repair applied",
            {"fix": fix_id, "error": f"{type(exc).__name__}: {exc}"[:300]},
        )
        return {"verified": False, "reason": "read-back failed"}

    if readback is None:
        ctx.warning("link read-back returned no post", {"fix": fix_id, "post": post_id})
        return {"verified": False, "reason": "read-back empty"}

    read_anchors = scan(readback.content_html or "").anchors
    missing: list[dict[str, str]] = []
    for href, anchor_text in expected:
        if not _anchor_present(read_anchors, href, anchor_text):
            missing.append({"href": href, "anchor": anchor_text})

    local_words = len(visible_text(local_html).split())
    remote_words = len(visible_text(readback.content_html or "").split())
    word_drift = abs(remote_words - local_words) / local_words if local_words else 0.0
    truncated = bool(local_words and word_drift > WORD_COUNT_TOLERANCE)
    duplicates = _duplicate_hrefs(read_anchors, {href for href, _ in expected})
    related_left = bool(removed_related and _has_related_heading(readback.content_html or ""))

    if missing or truncated or duplicates or related_left:
        reason = _describe_mismatch(missing, truncated, duplicates, related_left)
        fixes.set_status(
            fix_id,
            "unverified",
            missingAfterPush=missing,
            reason=reason[:500],
        )
        ctx.warning(
            "WordPress kept only part of the link repair",
            {
                "fix": fix_id,
                "missing": len(missing),
                "duplicates": len(duplicates),
                "wordDrift": round(word_drift, 4),
            },
        )
        return {
            "verified": False,
            "missing": missing,
            "duplicates": len(duplicates),
            "wordDrift": round(word_drift, 4),
        }

    from app.repositories.jobs import now_utc, pb_dt
    from app.services.wordpress_sync import text_hash

    digest = text_hash(readback.title, readback.content_html or "")
    fixes.set_status(
        fix_id,
        "verified",
        verifiedAt=pb_dt(now_utc()),
        missingAfterPush=[],
        reason="",
    )
    ArticleRepo(ctx.pb).update(
        str(article["id"]),
        {
            "linkIssueCount": 0,
            "remoteContentHash": digest,
            "contentHash": digest,
            # Same trap as wordpress_sync: a push that leaves contentHash stale
            # flags the article `update_available` forever.
            "remoteModified": readback.modified or None,
            "syncStatus": "synced",
        },
    )
    ctx.info("link repair verified by read-back", {"fix": fix_id, "post": post_id})
    return {"verified": True, "missing": [], "duplicates": 0}


async def verify_rollback_after_push(
    ctx: JobContext,
    *,
    fix_id: str,
    post_id: int,
    local_html: str,
    publisher: Any,
) -> dict[str, Any]:
    """Confirm the checkpoint anchors are back; a mismatch is recorded, not raised."""
    fixes = LinkFixRepo(ctx.pb)
    expected = scan(local_html).anchors
    try:
        readback = await publisher.get_post(post_id)
    except Exception as exc:
        ctx.warning(
            "rollback read-back failed",
            {"fix": fix_id, "error": f"{type(exc).__name__}: {exc}"[:300]},
        )
        return {"verified": False, "reason": "read-back failed"}
    if readback is None:
        return {"verified": False, "reason": "read-back empty"}

    remote = readback.content_html or ""
    read_anchors = scan(remote).anchors
    missing = [
        {"href": anchor.href, "anchor": anchor.text}
        for anchor in expected
        if not _anchor_present(read_anchors, normalize_href(anchor.href, ""), anchor.text)
    ]
    local_words = len(visible_text(local_html).split())
    remote_words = len(visible_text(remote).split())
    drift = abs(remote_words - local_words) / local_words if local_words else 0.0
    if missing or drift > WORD_COUNT_TOLERANCE:
        fixes.update(
            fix_id,
            {
                "missingAfterPush": missing,
                "reason": "rollback unverified: "
                + (
                    f"{len(missing)} checkpoint link(s) missing"
                    if missing
                    else "the restored body is shorter than the checkpoint"
                ),
            },
        )
        ctx.warning(
            "WordPress did not restore every checkpoint link",
            {"fix": fix_id, "missing": len(missing), "wordDrift": round(drift, 4)},
        )
        return {"verified": False, "missing": missing}

    fixes.update(fix_id, {"missingAfterPush": [], "reason": ""})
    ctx.info("link rollback verified by read-back", {"fix": fix_id, "post": post_id})
    return {"verified": True, "missing": []}


def _anchor_present(anchors: Iterable[Anchor], href: str, text: str) -> bool:
    wanted_text = " ".join((text or "").split()).casefold()
    for anchor in anchors:
        if normalize_href(anchor.href, "") != href:
            continue
        if " ".join((anchor.text or "").split()).casefold() == wanted_text:
            return True
    return False


def _duplicate_hrefs(anchors: Iterable[Anchor], expected: set[str]) -> list[str]:
    """Duplicate occurrences of a target this repair placed.

    A pre-existing duplicate citation (two links to the same source) is not a
    repair failure; only a target the plan wrapped twice is.
    """
    seen: set[str] = set()
    duplicates: list[str] = []
    for anchor in anchors:
        key = normalize_href(anchor.href, "")
        if not key or key not in expected:
            continue
        if key in seen and key not in duplicates:
            duplicates.append(key)
        seen.add(key)
    return duplicates


def _has_related_heading(html: str) -> bool:
    from app.domain.link_audit import RELATED_RE

    parsed = scan(html)
    for element in parsed.elements:
        if element.tag not in {"h1", "h2", "h3", "h4", "h5", "h6"}:
            continue
        text = visible_text(html[element.content_start : element.content_end])
        if RELATED_RE.match(text):
            return True
    return False


def _describe_mismatch(
    missing: list[dict[str, str]],
    truncated: bool,
    duplicates: list[str],
    related_left: bool,
) -> str:
    parts: list[str] = []
    if missing:
        parts.append(f"WordPress kept {len(missing)} fewer link(s) than planned")
    if truncated:
        parts.append("the read-back body is shorter than the local article")
    if duplicates:
        parts.append(f"{len(duplicates)} duplicate target(s) survived")
    if related_left:
        parts.append("the Related block is still present")
    return "; ".join(parts) or "read-back mismatch"
