"""Parasite service: scope-first planning, writing, scheduling and publishing.

The loop: choose what to promote (website / product / service / section) →
understand the site's real pages → plan pieces across destinations → write each
piece for its platform → schedule → publish through a connected account where
the API supports the format → record the result and coverage.

Honesty rules:
- pages exist because they were observed in a sitemap, a real link, WordPress
  or a published article — never because a model imagined them;
- a piece publishes automatically only when a connected account exists *and*
  the platform's documented API supports the chosen format;
- an ambiguous platform response (request may have been accepted) never
  triggers an automatic repost: the piece becomes `uncertain` for a human.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hashlib
import hmac
import json
import re
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urlencode, urlparse

import httpx
from structlog import get_logger

from app.domain import distribution as dist
from app.domain import parasite as para
from app.domain.chunker import strip_html
from app.domain.parsing import extract_json
from app.domain.validation import UnsafeUrlError, validate_url
from app.providers import parasite as adapters
from app.providers.base import (
    GenerationParams,
    PermanentError,
    ProviderError,
    TransientError,
)
from app.repositories.articles import ArticleRepo
from app.repositories.distribution import (
    DistributionCampaignRepo,
    DistributionOpportunityRepo,
)
from app.repositories.integrations import IntegrationRepo
from app.repositories.jobs import JobRepo, now_utc, pb_dt
from app.repositories.parasite import (
    ParasitePageRepo,
    campaigns_for_scope,
    due_opportunities,
    stale_publishing,
)
from app.repositories.projects import ProjectSettingsRepo
from app.services.prompt_service import PromptService
from app.services.secrets import SecretsService

# A planning run processes a batch of pages; the next run continues with the
# rest, so this is throughput, not a ceiling on pages or pieces.
PLAN_BATCH = 8
PAGE_TEXT_CHARS = 5000
TITLE_FETCH_BUDGET = 250
SITEMAP_CHILD_BUDGET = 20
PUBLISH_LEASE_MINUTES = 15
# Display snapshot only: planning always sees every page, but a campaign
# record must stay small on sites with thousands of URLs.
PAGE_SNAPSHOT = 200

logger = get_logger(__name__)

_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>", re.I)
_TITLE = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_HREF = re.compile(r'href=["\']([^"\'#]+)["\']', re.I)
_ASSET = re.compile(
    r"\.(?:png|jpe?g|gif|svg|webp|avif|pdf|zip|css|js|json|xml|ico|mp4|mp3|woff2?|ttf)$",
    re.I,
)


def _today() -> str:
    return pb_dt(now_utc())


def _now_dt() -> dt.datetime:
    return now_utc()


def _parse_dt(value: str, *, label: str = "date") -> dt.datetime:
    text = (value or "").strip()
    if not text:
        return _now_dt()
    try:
        parsed = dt.datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{label} must look like 2026-12-03T09:00.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return parsed


def _origin(url: str) -> str:
    parsed = urlparse(dist.normalize_url(url))
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc}"


def site_url(pb: Any, project_id: str) -> str:
    """The project's public website: settings first, then a live article."""
    settings = ProjectSettingsRepo(pb).get_for_project(project_id)
    url = dist.normalize_url(settings.get("landingPageUrl"))
    if url:
        return url
    rows = ArticleRepo(pb).list_records(
        filter=f'project="{project_id}" && wordpressUrl != ""',
        sort="-publishedAt",
        per_page=1,
        fields="wordpressUrl",
    )
    return dist.normalize_url(rows[0].get("wordpressUrl")) if rows else ""


# --------------------------------------------------------------------------- #
# Page inventory
# --------------------------------------------------------------------------- #
def _slug_title(url: str) -> str:
    path = urlparse(url).path.strip("/")
    tail = path.rsplit("/", 1)[-1] if path else "Home"
    words = re.sub(r"[-_]+", " ", tail).strip()
    return words.title()[:200] if words else "Home"


def _suitable(kind: str, url: str) -> tuple[bool, str]:
    if _ASSET.search(urlparse(url).path or ""):
        return False, "Asset file, not a page."
    if "/tag/" in url or "/category/" in url or "/author/" in url:
        return False, "Archive page: rarely a useful link destination."
    return True, ""


async def _get(client: httpx.AsyncClient, url: str) -> httpx.Response | None:
    try:
        validate_url(url)
    except UnsafeUrlError:
        return None
    try:
        return await client.get(url, follow_redirects=True)
    except httpx.HTTPError:
        return None


async def _sitemap_urls(client: httpx.AsyncClient, origin: str) -> list[str]:
    candidates = [
        f"{origin}/sitemap.xml",
        f"{origin}/sitemap_index.xml",
        f"{origin}/wp-sitemap.xml",
    ]
    found: dict[str, None] = {}
    children: list[str] = []
    for candidate in candidates:
        response = await _get(client, candidate)
        if response is None or response.status_code != 200:
            continue
        locs = [loc.strip() for loc in _LOC.findall(response.text[:2_000_000])]
        if not locs:
            continue
        if "<sitemapindex" in response.text.lower():
            children.extend(locs[:SITEMAP_CHILD_BUDGET])
        else:
            for loc in locs:
                found.setdefault(loc, None)
        if found:
            break
    for child in children[:SITEMAP_CHILD_BUDGET]:
        response = await _get(client, child)
        if response is None or response.status_code != 200:
            continue
        for loc in _LOC.findall(response.text[:2_000_000]):
            found.setdefault(loc.strip(), None)
    return list(found)


async def _home_links(client: httpx.AsyncClient, origin: str) -> list[str]:
    """Fallback inventory when there is no sitemap: real links on the home page."""
    response = await _get(client, origin)
    if response is None or response.status_code != 200:
        return []
    out: list[str] = []
    host = urlparse(origin).netloc.lower()
    for href in _HREF.findall(response.text[:1_500_000]):
        url = dist.normalize_url(href if "://" in href else f"{origin}/{href.lstrip('/')}")
        if url and urlparse(url).netloc.lower() == host:
            out.append(url)
    return list(dict.fromkeys(out))


async def _enrich_pages(pages: list[dict[str, Any]], budget: int) -> None:
    """Fetch title + visible text for pages that still lack a title."""
    targets = [page for page in pages if not page.get("title")][:budget]
    if not targets:
        return
    semaphore = asyncio.Semaphore(8)

    async def enrich(client: httpx.AsyncClient, page: dict[str, Any]) -> None:
        async with semaphore:
            response = await _get(client, page["url"])
        if response is None or response.status_code != 200:
            return
        html = response.text[:1_000_000]
        match = _TITLE.search(html)
        page["title"] = re.sub(r"\s+", " ", match.group(1)).strip()[:200] if match else ""
        page["text"] = strip_html(html)[:PAGE_TEXT_CHARS]

    async with httpx.AsyncClient(timeout=20.0) as client:
        await asyncio.gather(*(enrich(client, page) for page in targets))


async def refresh_pages(ctx: Any) -> dict[str, Any]:
    """Rebuild the page inventory from observed sources. Never invents pages."""
    project_id = ctx.project_id
    base = site_url(ctx.pb, project_id)
    origin = _origin(base)
    if not origin:
        return {"pages": 0, "reason": "no_website_url"}

    async with httpx.AsyncClient(
        timeout=20.0, headers={"User-Agent": "EzDistroParasite/1.0 (+page inventory)"}
    ) as client:
        urls = await _sitemap_urls(client, origin)
        if not urls:
            urls = await _home_links(client, origin)

    inventory: list[dict[str, Any]] = []
    seen: set[str] = set()

    def add(url: str, *, source: str, title: str = "", page_status: str = "published") -> None:
        normalized = dist.normalize_url(url)
        if not normalized or normalized in seen:
            return
        if _origin(normalized) != origin:
            return
        seen.add(normalized)
        kind = para.classify_page(normalized, title)
        suitable, reason = _suitable(kind, normalized)
        inventory.append(
            {
                "url": normalized,
                "title": title[:200],
                "kind": kind,
                "source": source,
                "pageStatus": page_status,
                "weight": para.page_weight(kind),
                "suitable": suitable,
                "reason": reason,
                "summary": "",
            }
        )

    for url in urls:
        add(url, source="sitemap")

    articles = ArticleRepo(ctx.pb).list_records(
        filter=f'project="{project_id}"',
        sort="-updated",
        per_page=500,
        fields="id,title,status,wordpressUrl,slug,finalHtml,generatedContent",
    )
    for article in articles:
        url = dist.normalize_url(article.get("wordpressUrl"))
        title = str(article.get("title") or "")
        if url:
            add(url, source="wordpress", title=title)
        elif article.get("status") in {"draft", "planned"}:
            # No live URL yet: keep it visible as a planned page, never as a
            # valid link destination.
            slug = str(article.get("slug") or "").strip()
            if slug:
                planned = f"{origin}/{slug.strip('/')}"
                add(planned, source="article", title=title, page_status="planned")

    existing = {row["url"]: row for row in ParasitePageRepo(ctx.pb).list_for_project(project_id)}
    for page in inventory:
        prior = existing.get(page["url"])
        if prior:
            page["title"] = page["title"] or prior.get("title") or ""
            page["summary"] = prior.get("summary") or ""
    await _enrich_pages([p for p in inventory if not p.get("title")], TITLE_FETCH_BUDGET)
    for page in inventory:
        prior = existing.get(page["url"]) or {}
        metadata = dict(prior.get("metadata") or {})
        if page.get("text"):
            metadata["text"] = page["text"]
        page["metadata"] = metadata

    repo = ParasitePageRepo(ctx.pb)
    created = updated = 0
    for page in inventory:
        page["project"] = project_id
        page["lastSeenAt"] = _today()
        before = existing.get(page["url"])
        if not page.get("title"):
            page["title"] = _slug_title(page["url"])
        repo.upsert_page(page)
        if before:
            updated += 1
        else:
            created += 1

    ctx.info(f"page inventory refreshed: {created} new, {updated} known")
    return {"pages": len(inventory), "created": created, "updated": updated}


# --------------------------------------------------------------------------- #
# Campaigns
# --------------------------------------------------------------------------- #
def _scope_title(scope_type: str, scope_value: str, project_name: str) -> str:
    label = para.scope_label(scope_type, scope_value)
    return f"Parasite: {label} — {project_name}"[:500]


def start_campaign(
    pb: Any,
    *,
    project_id: str,
    scope_type: str = "website",
    scope_value: str = "",
    scope_url: str = "",
    mode: str = "review_first",
    goal: str = "",
    cadence_days: int = 2,
    user_id: str = "",
) -> tuple[dict[str, Any], bool]:
    """Create (or reopen) the campaign for one scope and queue its first plan."""
    scope_type = scope_type if scope_type in para.SCOPE_TYPES else "website"
    mode = mode if mode in para.MODES else "review_first"
    scope_url = dist.normalize_url(scope_url)
    if scope_url:
        try:
            validate_url(scope_url)
        except UnsafeUrlError as exc:
            raise ValueError("The scope URL must be a public http(s) address.") from exc
    if scope_type != "website" and not (scope_value.strip() or scope_url):
        raise ValueError("Name the product, service or section this campaign promotes.")
    if cadence_days < 1:
        cadence_days = 2

    repo = DistributionCampaignRepo(pb)
    for existing in campaigns_for_scope(repo, project_id, scope_type, scope_value):
        if existing.get("status") != "archived":
            changes: dict[str, Any] = {"status": "active"}
            if mode != existing.get("mode"):
                changes["mode"] = mode
            if scope_url and scope_url != existing.get("scopeUrl"):
                changes["scopeUrl"] = scope_url
            if cadence_days != int(existing.get("cadenceDays") or 0):
                changes["cadenceDays"] = cadence_days
            if goal and goal != existing.get("goal"):
                changes["goal"] = goal[:4000]
            repo.update(existing["id"], changes)
            # Starting an existing campaign means "plan again now".
            job = JobRepo(pb).create(
                project=project_id,
                type="parasite_plan",
                payload={"campaignId": existing["id"], "force": True},
                idempotency_key=f"parasite:plan:{existing['id']}:{int(_now_dt().timestamp())}",
                entity_type="distribution_campaign",
                entity_id=existing["id"],
                max_attempts=3,
            )
            repo.update(existing["id"], {"lastJob": job["id"]})
            return repo.get(existing["id"]) or existing, False

    project = {}
    try:
        from app.repositories.projects import ProjectRepo

        project = ProjectRepo(pb).get(project_id) or {}
    except Exception:
        project = {}
    campaign = repo.create_campaign(
        project=project_id,
        source_type="scope",
        title=_scope_title(scope_type, scope_value, str(project.get("name") or "Website")),
        goal=(goal or "")[:4000],
        created_by=user_id,
        scope_type=scope_type,
        scope_value=scope_value.strip()[:300],
        scope_url=scope_url,
        mode=mode,
        cadence_days=cadence_days,
    )
    job = JobRepo(pb).create(
        project=project_id,
        type="parasite_plan",
        payload={"campaignId": campaign["id"]},
        idempotency_key=f"parasite:plan:{campaign['id']}:seed",
        entity_type="distribution_campaign",
        entity_id=campaign["id"],
        max_attempts=3,
    )
    repo.update(campaign["id"], {"lastJob": job["id"], "lastRunAt": _today()})
    return repo.get(campaign["id"]) or campaign, True


# --------------------------------------------------------------------------- #
# Target-page selection (scope-first; no word-count gate)
# --------------------------------------------------------------------------- #
def pages_in_scope(pages: list[dict[str, Any]], campaign: dict[str, Any]) -> list[dict[str, Any]]:
    scope_type = str(campaign.get("scopeType") or "website")
    scope_url = dist.normalize_url(campaign.get("scopeUrl"))
    value = str(campaign.get("scopeValue") or "").strip().lower()
    if scope_type == "website":
        return list(pages)
    out: list[dict[str, Any]] = []
    for page in pages:
        url = str(page.get("url") or "")
        haystack = f"{url} {page.get('title') or ''}".lower()
        if scope_url and url.startswith(scope_url.rstrip("/")) or value and value in haystack:
            out.append(page)
        elif page.get("kind") in {"pricing", "comparison", "alternative", "feature", "use_case"}:
            # Supporting pages remain eligible even when the scope is a product.
            out.append(page)
    return out


def _coverage_counts(opportunities: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for opportunity in opportunities:
        if opportunity.get("status") == "dismissed":
            continue
        urls: set[str] = set()
        if opportunity.get("pageUrl"):
            urls.add(dist.normalize_url(opportunity.get("pageUrl")))
        for link in list(opportunity.get("links") or []):
            if link.get("include", True):
                urls.add(dist.normalize_url(link.get("url")))
        for url in urls:
            if url:
                counts[url] = counts.get(url, 0) + 1
    return counts


def select_target_pages(
    pages: list[dict[str, Any]],
    campaign: dict[str, Any],
    opportunities: list[dict[str, Any]],
    *,
    limit: int = PLAN_BATCH,
) -> list[dict[str, Any]]:
    """Rank observed pages by usefulness and under-coverage.

    Commercial/evaluation pages outrank blog archives; anything already covered
    by a live piece moves behind. A page is never chosen for its word count.
    """
    counts = _coverage_counts(opportunities)
    eligible = [
        page
        for page in pages_in_scope(pages, campaign)
        if page.get("suitable", True)
        and page.get("pageStatus", "published") == "published"
        and dist.normalize_url(page.get("url"))
    ]
    eligible.sort(
        key=lambda page: (
            counts.get(dist.normalize_url(page.get("url")), 0),
            -float(page.get("weight") or para.page_weight(page.get("kind") or "other")),
            -len(str(page.get("title") or "")),
        )
    )
    return eligible[:limit]


def _scope_anchor(campaign: dict[str, Any], page: dict[str, Any]) -> str:
    value = str(campaign.get("scopeValue") or "").strip()
    if value and campaign.get("scopeType") in {"product", "service"}:
        return value[:200]
    return str(page.get("title") or "")[:200] or "the full details"


def build_links(
    page: dict[str, Any],
    pages: list[dict[str, Any]],
    campaign: dict[str, Any],
    plan_links: Any = None,
) -> list[dict[str, Any]]:
    """Campaign link plan: one primary page plus genuinely useful supporting pages."""
    known = {dist.normalize_url(row.get("url")): row for row in pages}
    raw = para.normalize_links(plan_links)
    if raw:
        return raw
    primary = dist.normalize_url(page.get("url"))
    links: list[dict[str, Any]] = [
        {
            "url": primary,
            "anchor": _scope_anchor(campaign, page),
            "placement": "early, where the reader first needs the details",
            "reason": "The page this piece exists to support.",
            "fallback": "Publish the contribution without the link.",
            "kind": "primary",
            "pageId": str(page.get("id") or ""),
            "label": str(page.get("title") or ""),
            "include": True,
        }
    ]
    supporting_kinds = ("pricing", "comparison", "alternative", "feature", "use_case")
    for candidate in pages:
        if len(links) >= 3:
            break
        url = dist.normalize_url(candidate.get("url"))
        if not url or url == primary or not candidate.get("suitable", True):
            continue
        if candidate.get("kind") not in supporting_kinds:
            continue
        if known.get(url, {}).get("pageStatus", "published") != "published":
            continue
        links.append(
            {
                "url": url,
                "anchor": str(candidate.get("title") or "")[:200],
                "placement": "only if it answers the reader's next question",
                "reason": f"Supports the piece with the {candidate.get('kind')} page.",
                "fallback": "Leave this link out when the destination forbids links.",
                "kind": "supporting",
                "pageId": str(candidate.get("id") or ""),
                "label": str(candidate.get("title") or ""),
                "include": True,
            }
        )
    return para.normalize_links(links)


def _validated_links(
    raw: Any,
    *,
    page: dict[str, Any],
    pages: list[dict[str, Any]],
    campaign: dict[str, Any],
) -> list[dict[str, Any]]:
    """Only links to pages we actually observed survive planning."""
    known = {dist.normalize_url(row.get("url")) for row in pages}
    known.add(dist.normalize_url(page.get("url")))
    published = {
        dist.normalize_url(row.get("url"))
        for row in pages
        if row.get("pageStatus", "published") == "published"
    }
    scope_url = dist.normalize_url(campaign.get("scopeUrl"))
    if scope_url:
        known.add(scope_url)
    out: list[dict[str, Any]] = []
    for link in para.normalize_links(raw):
        url = dist.normalize_url(link.get("url"))
        if url and url not in known:
            continue
        # A page that is only planned or drafted is not a live destination yet.
        if url and link.get("kind") == "supporting" and url not in published:
            continue
        if not url and out:
            continue
        if not url:
            raise ValueError("the primary link has no verified URL")
        out.append(link)
    if not out:
        out = build_links(page, pages, campaign)
    # The piece exists for one page: that page is the primary link, regardless
    # of the order the planner wrote.
    page_url = dist.normalize_url(page.get("url"))
    if page_url:
        primary_index = next(
            (i for i, link in enumerate(out) if dist.normalize_url(link.get("url")) == page_url),
            None,
        )
        if primary_index is None:
            out.insert(0, build_links(page, pages, campaign)[0])
        elif primary_index:
            out.insert(0, out.pop(primary_index))
    out[0]["kind"] = "primary"
    for link in out[1:]:
        link["kind"] = "supporting"
    return out


# --------------------------------------------------------------------------- #
# Planning
# --------------------------------------------------------------------------- #
def _platform_candidates(connections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    connected = {str(row.get("provider") or "") for row in connections if row.get("enabled", True)}
    rows = [platform.as_candidate() for platform in dist.PLATFORMS]
    rows.sort(key=lambda row: (row["key"] not in connected, row["key"]))
    return rows


def _account_for(
    platform_key: str, connections: list[dict[str, Any]], requested: str = ""
) -> dict[str, Any] | None:
    for row in connections:
        if str(row.get("id") or "") != str(requested or ""):
            continue
        if str(row.get("provider") or "") == platform_key and row.get("enabled", True):
            return row
        return None
    return None


def _schedule_at(campaign: dict[str, Any], index: int) -> str:
    cadence = max(1, int(campaign.get("cadenceDays") or 2))
    moment = _now_dt() + dt.timedelta(days=cadence * index)
    moment = moment.replace(hour=9, minute=0, second=0, microsecond=0)
    return pb_dt(moment)


def _deterministic_pieces(
    pages: list[dict[str, Any]],
    campaign: dict[str, Any],
    platforms: list[dict[str, Any]],
    connections: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    pieces: list[dict[str, Any]] = []
    for index, page in enumerate(pages):
        platform = platforms[index % len(platforms)] if platforms else None
        if platform is None:
            break
        account = next((row for row in connections if row.get("provider") == platform["key"]), None)
        pieces.append(
            {
                "page_url": page.get("url"),
                "platform_key": platform["key"],
                "account_id": str(account.get("id") or "") if account else "",
                "format": platform["formats"][0] if platform["formats"] else "Contribution",
                "title": str(page.get("title") or "A useful contribution")[:500],
                "angle": "Explain a concrete problem this page solves, then point to the details.",
                "query": "",
                "intent": "",
                "audience": "",
                "brief": "",
                "outline": [],
                "evidence": [],
                "links": build_links(page, pages, campaign),
                "scheduled_at": _schedule_at(campaign, index),
            }
        )
    return pieces


async def plan_campaign(
    ctx: Any, *, campaign: dict[str, Any], force: bool = False
) -> dict[str, Any]:
    project_id = str(campaign.get("project") or "")
    if project_id != str(ctx.project_id):
        raise PermanentError("parasite campaign does not belong to this project")

    page_repo = ParasitePageRepo(ctx.pb)
    pages = page_repo.list_for_project(project_id)
    if not pages:
        await refresh_pages(ctx)
        pages = page_repo.list_for_project(project_id)

    opportunities = DistributionOpportunityRepo(ctx.pb).all_for_campaign(campaign["id"])
    targets = select_target_pages(pages, campaign, opportunities)
    if not targets:
        DistributionCampaignRepo(ctx.pb).update(
            campaign["id"],
            {
                "recommendation": {
                    "kind": "no_opportunity",
                    "message": (
                        "No uncovered page in this scope was observed. Refresh the page "
                        "inventory, widen the scope, or add a public website URL."
                    ),
                },
                "lastRunAt": _today(),
                "lastPlannedAt": _today(),
            },
        )
        return {"campaignId": campaign["id"], "created": 0, "reason": "no_pages"}

    connections = IntegrationRepo(ctx.pb).list_for_project(project_id, category="parasite")
    connections = [row for row in connections if row.get("enabled", True)]
    platforms = _platform_candidates(connections)
    platform_by_key = {row["key"]: row for row in platforms}

    pieces: list[dict[str, Any]] = []
    source = "catalog"
    errors: list[str] = []
    try:
        llm = ctx.providers.llm_for("meta")
    except Exception:
        llm = None

    if llm is not None:
        service = PromptService(ctx.pb)
        system_template = ctx.config.prompt("parasite_plan_system")
        user_template = ctx.config.prompt("parasite_plan_user")
        role = ctx.config.role_llm("meta")
        context = service.build_context(
            ctx.config,
            extra={
                "parasite_scope": json.dumps(
                    {
                        "type": campaign.get("scopeType"),
                        "value": campaign.get("scopeValue"),
                        "url": campaign.get("scopeUrl"),
                        "goal": campaign.get("goal"),
                        "mode": campaign.get("mode"),
                    },
                    ensure_ascii=False,
                ),
                "parasite_pages": json.dumps(
                    [
                        {
                            "url": page.get("url"),
                            "title": page.get("title"),
                            "kind": page.get("kind"),
                            "summary": (page.get("summary") or "")[:800],
                        }
                        for page in pages
                        if page.get("suitable", True)
                    ],
                    ensure_ascii=False,
                ),
                "parasite_platforms": json.dumps(platforms, ensure_ascii=False),
                "parasite_accounts": json.dumps(
                    [
                        {
                            "id": row.get("id"),
                            "platform": row.get("provider"),
                            "name": row.get("displayName"),
                            "formats": platform_by_key.get(str(row.get("provider") or ""), {}).get(
                                "auto_formats", []
                            ),
                        }
                        for row in connections
                    ],
                    ensure_ascii=False,
                ),
                "parasite_coverage": json.dumps(
                    {
                        page.get("url"): _coverage_counts(opportunities).get(
                            dist.normalize_url(page.get("url")), 0
                        )
                        for page in targets
                    },
                    ensure_ascii=False,
                ),
            },
        )
        system = service.render(system_template, context) if system_template else ""
        user = (
            service.render(user_template, context)
            if user_template
            else json.dumps({"scope": campaign.get("scopeValue")}, ensure_ascii=False)
        )
        params = GenerationParams(
            temperature=float(role.get("temperature") or 0.4),
            max_tokens=int(role.get("max_tokens") or 6000),
            timeout=float(role.get("timeout") or 180.0),
        )
        try:
            result = await llm.generate(system=system or None, user=user, params=params)
            data = extract_json(result.text)
            raw = data.get("pieces") if isinstance(data, dict) else None
            if not isinstance(raw, list):
                raise ValueError("the planner returned no pieces")
            pieces = [row for row in raw if isinstance(row, dict)]
            source = "llm"
        except Exception as exc:
            errors.append(str(exc)[:200])
            ctx.warning(
                "parasite planning failed; using the catalog fallback", {"error": str(exc)[:200]}
            )
            pieces = []

    if not pieces:
        pieces = _deterministic_pieces(targets, campaign, platforms, connections)
        source = "catalog"

    repo = DistributionOpportunityRepo(ctx.pb)
    created = skipped = 0
    touched_pages = {str(page.get("url")): page for page in targets}
    ordered_pages = list(targets)
    for position, item in enumerate(pieces):
        page = touched_pages.get(dist.normalize_url(item.get("page_url")))
        if page is None:
            if not ordered_pages:
                skipped += 1
                continue
            page = ordered_pages.pop(0)
        else:
            ordered_pages = [row for row in ordered_pages if row is not page]
        platform_key = str(item.get("platform_key") or "").strip().lower()
        platform = platform_by_key.get(platform_key)
        if platform is None:
            skipped += 1
            continue
        account = _account_for(platform_key, connections, str(item.get("account_id") or ""))
        format_name = str(item.get("format") or "").strip()
        if not format_name:
            format_name = platform["formats"][0] if platform["formats"] else "Contribution"
        if format_name not in platform["formats"]:
            format_name = platform["formats"][0] if platform["formats"] else format_name
        auto = bool(account and format_name in platform["auto_formats"])
        try:
            links = _validated_links(item.get("links"), page=page, pages=pages, campaign=campaign)
        except ValueError:
            skipped += 1
            continue
        dependency = "none"
        if not account:
            dependency = "needs_account" if platform["requires_account"] else "none"
        fingerprint = para.fingerprint(
            project=project_id,
            campaign=str(campaign.get("id") or ""),
            platform_key=platform_key,
            destination_name=platform["name"],
            destination_url="",
            target_page=str(page.get("url") or ""),
            query=str(item.get("query") or ""),
        )
        if repo.by_fingerprint(project_id, fingerprint):
            skipped += 1
            continue
        scheduled_at = str(item.get("scheduled_at") or "").strip()
        if scheduled_at:
            try:
                scheduled_at = pb_dt(_parse_dt(scheduled_at))
            except ValueError:
                scheduled_at = ""
        changes: dict[str, Any] = {
            "project": project_id,
            "campaign": campaign["id"],
            "platformKey": platform_key,
            "platform": platform["name"],
            "destinationName": platform["name"],
            "destinationUrl": "",
            "status": "suggested",
            "fit": "strong" if account else "possible",
            "benefit": platform["benefits"][0] if platform["benefits"] else "referral_traffic",
            "dependency": dependency,
            "provisional": not bool(account),
            "audience": str(item.get("audience") or "")[:2000],
            "format": format_name[:500],
            "headline": str(item.get("title") or page.get("title") or "")[:500],
            "opening": str(item.get("angle") or "")[:8000],
            "brief": str(item.get("brief") or "")[:8000],
            "outline": [
                str(point)[:500]
                for point in list(item.get("outline") or [])[:20]
                if str(point).strip()
            ],
            "whyFit": str(item.get("why_fit") or item.get("angle") or "")[:8000],
            "requirements": platform["requirements"],
            "linkPolicy": platform["link_policy"],
            "nextAction": (
                "Review the draft, then schedule it."
                if auto
                else "Publish this prepared draft by hand."
            ),
            "evidence": self_evidence(item.get("evidence")),
            "pageUrl": str(page.get("url") or ""),
            "pageTitle": str(page.get("title") or "")[:500],
            "pageKind": page.get("kind") or "other",
            "query": str(item.get("query") or "")[:500],
            "intent": str(item.get("intent") or "")[:500],
            "priority": float(item.get("priority") or 0),
            "planId": str(item.get("plan_id") or f"piece-{position + 1}"),
            "links": links,
            "link": _primary_legacy_link(links),
            "account": str(account.get("id") or "") if account else "",
            "platformAccount": str(account.get("displayName") or "") if account else "",
            "publishState": "scheduled" if (auto and scheduled_at) else "idle",
            "scheduledAt": scheduled_at if auto else "",
            "generationSource": source,
            "fingerprint": fingerprint,
            "createdBy": "",
        }
        try:
            piece = repo.create_opportunity(changes)
        except Exception as exc:
            if exc.__class__.__name__ == "ClientResponseError":
                skipped += 1
                continue
            raise
        # Write the draft now: automatic pieces then publish at their slot,
        # review pieces wait for a person. The key makes repeat plans harmless.
        _queue_draft(ctx.pb, campaign, piece)
        created += 1

    coverage_counts = _coverage_counts(opportunities)
    in_scope = [page for page in pages_in_scope(pages, campaign) if page.get("suitable", True)]
    targets_payload = [
        {
            "url": page.get("url"),
            "title": page.get("title"),
            "kind": page.get("kind"),
            "weight": page.get("weight"),
            "covered": coverage_counts.get(dist.normalize_url(page.get("url")), 0),
        }
        for page in in_scope[:PAGE_SNAPSHOT]
    ]
    campaign_repo = DistributionCampaignRepo(ctx.pb)
    campaign_repo.update(
        campaign["id"],
        {
            "targetPages": targets_payload,
            "plan": {"pieces": created, "source": source, "errors": errors[-3:]},
            "coverage": para.coverage(pages, repo.all_for_campaign(campaign["id"])),
            "recommendation": {
                "kind": "ok" if created else "no_opportunity",
                "message": (
                    f"Planned {created} piece(s) from {len(targets)} under-covered page(s)."
                    if created
                    else "Everything already planned or no page qualified this run."
                ),
                "source": source,
            },
            "summary": {
                "created": created,
                "skipped": skipped,
                "pages": len(in_scope),
                "source": source,
                "errors": errors[-3:],
            },
            "lastRunAt": _today(),
            "lastPlannedAt": _today(),
            "status": "active",
        },
    )
    ctx.info(f"parasite plan finished: {created} new piece(s)")
    return {
        "campaignId": campaign["id"],
        "created": created,
        "skipped": skipped,
        "pages": len(targets),
        "source": source,
    }


def _clean_claims(raw: Any) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for item in list(raw or [])[:20]:
        if isinstance(item, str):
            text = item.strip()
            if text:
                out.append({"claim": text[:600], "needs": ""})
            continue
        if not isinstance(item, dict):
            continue
        claim = str(item.get("claim") or item.get("text") or "").strip()
        if claim:
            out.append(
                {
                    "claim": claim[:600],
                    "needs": str(item.get("needs") or item.get("why") or "").strip()[:600],
                }
            )
    return out


def self_evidence(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in list(raw or [])[:10]:
        if isinstance(item, str):
            item = {"note": item}
        if not isinstance(item, dict):
            continue
        out.append(
            {
                "source": str(item.get("source") or "")[:300],
                "title": str(item.get("title") or "")[:300],
                "url": dist.normalize_url(item.get("url")),
                "note": str(item.get("note") or "")[:600],
                "checkedAt": str(item.get("checkedAt") or _today()),
            }
        )
    return out


def _primary_legacy_link(links: list[dict[str, Any]]) -> dict[str, Any]:
    primary = links[0]
    return {
        "include": True,
        "anchor": primary.get("anchor") or "",
        "placement": primary.get("placement") or "",
        "reason": primary.get("reason") or "",
        "fallback": primary.get("fallback") or "",
        "url": primary.get("url") or "",
        "resolved": bool(primary.get("url")),
        "pending": not bool(primary.get("url")),
    }


# --------------------------------------------------------------------------- #
# Writing
# --------------------------------------------------------------------------- #
def material_for_piece(
    pb: Any, campaign: dict[str, Any], opportunity: dict[str, Any]
) -> dict[str, Any]:
    page_url = dist.normalize_url(opportunity.get("pageUrl"))
    page = ParasitePageRepo(pb).get_by_url(str(campaign.get("project") or ""), page_url)
    page = page or {}
    summary = (page.get("summary") or "").strip()
    text = str((page.get("metadata") or {}).get("text") or summary)
    return {
        "page": page,
        "title": page.get("title") or opportunity.get("pageTitle") or "",
        "url": page_url,
        "summary": summary,
        "text": text,
        "kind": page.get("kind") or opportunity.get("pageKind") or "other",
    }


async def generate_piece(
    ctx: Any,
    *,
    opportunity: dict[str, Any],
    regenerate: bool = False,
    expected_version: int | None = None,
) -> dict[str, Any]:
    campaign = DistributionCampaignRepo(ctx.pb).get(str(opportunity.get("campaign") or "")) or {}
    if not campaign or campaign.get("project") != ctx.project_id:
        raise PermanentError("parasite piece does not belong to this project")
    current_version = int(opportunity.get("draftVersion") or 0)
    if regenerate and expected_version is not None and current_version != int(expected_version):
        return {"opportunityId": opportunity["id"], "skipped": True, "reason": "version_changed"}
    if opportunity.get("draftBody") and not regenerate:
        return {"opportunityId": opportunity["id"], "skipped": True, "reason": "draft_exists"}
    if opportunity.get("status") == "published":
        return {"opportunityId": opportunity["id"], "skipped": True, "reason": "published"}

    material = material_for_piece(ctx.pb, campaign, opportunity)
    if not material["url"]:
        raise PermanentError("this piece has no verified target page to write from")

    links = list(opportunity.get("links") or [])
    if not links:
        pages = ParasitePageRepo(ctx.pb).list_for_project(ctx.project_id)
        page = ParasitePageRepo(ctx.pb).get_by_url(ctx.project_id, material["url"])
        links = build_links(
            page or {"url": material["url"], "title": material["title"]}, pages, campaign
        )
    for index, link in enumerate(links, start=1):
        link["index"] = index

    service = PromptService(ctx.pb)
    system_template = ctx.config.prompt("parasite_draft_system")
    user_template = ctx.config.prompt("parasite_draft_user")
    role = ctx.config.role_llm("section")
    try:
        llm = ctx.providers.llm_for("section")
    except Exception as exc:
        raise PermanentError(f"no writing model is configured: {exc}") from exc

    context = service.build_context(
        ctx.config,
        extra={
            "parasite_piece": json.dumps(
                {
                    "platform": opportunity.get("platform"),
                    "format": opportunity.get("format"),
                    "account": opportunity.get("platformAccount"),
                    "headline": opportunity.get("headline"),
                    "angle": opportunity.get("opening"),
                    "audience": opportunity.get("audience"),
                    "brief": opportunity.get("brief") or opportunity.get("whyFit") or "",
                    "outline": list(opportunity.get("outline") or []),
                    "query": opportunity.get("query"),
                    "intent": opportunity.get("intent"),
                    "provisional": bool(opportunity.get("provisional")),
                },
                ensure_ascii=False,
            ),
            "parasite_page": json.dumps(
                {
                    "url": material["url"],
                    "title": material["title"],
                    "kind": material["kind"],
                    "summary": material["summary"][:2000],
                    "text": material["text"][:PAGE_TEXT_CHARS],
                },
                ensure_ascii=False,
            ),
            "parasite_links": json.dumps(links, ensure_ascii=False),
            "parasite_link_policy": opportunity.get("linkPolicy") or "",
        },
    )
    system = service.render(system_template, context) if system_template else ""
    user = (
        service.render(user_template, context)
        if user_template
        else json.dumps({"piece": opportunity.get("headline")}, ensure_ascii=False)
    )
    params = GenerationParams(
        temperature=float(role.get("temperature") or 0.7),
        max_tokens=int(role.get("max_tokens") or 4096),
        timeout=float(role.get("timeout") or 120.0),
    )
    result = await llm.generate(system=system or None, user=user, params=params)
    data = extract_json(result.text)
    if not isinstance(data, dict):
        raise PermanentError("the writing model returned no usable draft")
    body = str(data.get("body") or data.get("draft") or "").strip()
    if not body:
        raise PermanentError("the writing model returned an empty draft")

    # Writer-provided link overrides are allowed only for observed URLs.
    if isinstance(data.get("links"), list):
        candidate = _validated_links(
            data.get("links"),
            page=material["page"] or {"url": material["url"]},
            pages=ParasitePageRepo(ctx.pb).list_for_project(ctx.project_id),
            campaign=campaign,
        )
        links = candidate
    for index, link in enumerate(links, start=1):
        link["index"] = index
    body = para.ensure_tokens(body, links)
    headline = str(data.get("headline") or opportunity.get("headline") or "")[:500]

    history = list(opportunity.get("draftHistory") or [])
    if opportunity.get("draftBody"):
        history.append(
            {
                "version": current_version,
                "headline": opportunity.get("draftHeadline") or "",
                "body": opportunity.get("draftBody") or "",
                "edited": bool(opportunity.get("draftEdited")),
                "savedAt": _today(),
            }
        )
        history = history[-10:]
    new_version = current_version + 1
    auto = str(campaign.get("mode") or "") == "automatic"
    changes: dict[str, Any] = {
        "draftHeadline": headline,
        "draftBody": body[:100_000],
        "draftVersion": new_version,
        "draftEdited": False,
        "draftHistory": history,
        "links": links,
        "link": _primary_legacy_link(links),
        "claims": _clean_claims(data.get("claims")),
        "instructions": str(data.get("instructions") or "")[:8000],
        "draftGeneratedAt": _today(),
        "sourceStale": False,
        "generationSource": "llm",
        "linkDensity": len([link for link in links if link.get("include", True)]),
    }
    if auto:
        # Automatic pieces stay scheduled across draft generation so the tick
        # can publish them at their slot; a review piece waits for a person.
        changes["scheduledAt"] = str(opportunity.get("scheduledAt") or "") or _next_slot(
            ctx.pb, campaign
        )
        changes["publishState"] = "scheduled"
        if opportunity.get("status") not in {"published", "dismissed"}:
            changes["status"] = "scheduled"
    elif opportunity.get("status") not in {"published", "dismissed"}:
        changes["status"] = "preparing"
    repo = DistributionOpportunityRepo(ctx.pb)
    repo.update(opportunity["id"], changes)
    ctx.info(f"parasite draft v{new_version} ready for {opportunity.get('platform')}")
    return {
        "opportunityId": opportunity["id"],
        "version": new_version,
        "headline": headline,
        "automatic": auto,
    }


def _next_slot(pb: Any, campaign: dict[str, Any]) -> str:
    """The next free slot: after the campaign's last scheduled piece + cadence."""
    cadence = max(1, int(campaign.get("cadenceDays") or 2))
    now = _now_dt()
    latest = now
    for row in DistributionOpportunityRepo(pb).all_for_campaign(str(campaign.get("id") or "")):
        if row.get("status") in {"published", "dismissed"} or not row.get("scheduledAt"):
            continue
        try:
            latest = max(latest, _parse_dt(str(row.get("scheduledAt"))))
        except ValueError:
            continue
    moment = latest + dt.timedelta(days=cadence)
    return pb_dt(moment.replace(hour=9, minute=0, second=0, microsecond=0))


# --------------------------------------------------------------------------- #
# Connections
# --------------------------------------------------------------------------- #
def connections(pb: Any, project_id: str, platform_key: str = "") -> list[dict[str, Any]]:
    rows = IntegrationRepo(pb).list_for_project(project_id, category="parasite")
    if platform_key:
        rows = [row for row in rows if row.get("provider") == platform_key]
    return rows


def connection_by_id(pb: Any, project_id: str, record_id: str) -> dict[str, Any] | None:
    row = IntegrationRepo(pb).get(record_id)
    if not row or row.get("category") != "parasite" or str(row.get("project") or "") != project_id:
        return None
    return row


def connection_secrets(integration: dict[str, Any]) -> dict[str, Any]:
    raw = SecretsService().decrypt(integration.get("secretsEnc") or "")
    return json.loads(raw) if raw else {}


def connection_public(integration: dict[str, Any]) -> dict[str, Any]:
    """UI-safe row: configuration + health, never plaintext secrets."""
    platform = dist.platform_for(str(integration.get("provider") or ""))
    config = dict(integration.get("configuration") or {})
    capability = para.account_capability(platform, integration)
    return {
        "id": integration.get("id"),
        "platformKey": integration.get("provider"),
        "platform": platform.name if platform else integration.get("provider"),
        "name": integration.get("displayName"),
        "enabled": bool(integration.get("enabled", True)),
        "health": integration.get("healthStatus") or "unknown",
        "lastTestedAt": integration.get("lastTestedAt") or "",
        "auth": platform.auth if platform else "manual",
        "accountName": config.get("account_name") or config.get("username") or "",
        "accountUrn": config.get("account_urn") or "",
        "clientId": config.get("client_id") or "",
        "redirectUri": config.get("redirect_uri") or "",
        "subreddit": config.get("subreddit") or "",
        "publicationId": config.get("publication_id") or "",
        "username": config.get("username") or "",
        "destination": config.get("subreddit") or config.get("publication_id") or "",
        "expiresAt": config.get("token_expires_at") or "",
        "allowLinkPosts": bool(config.get("allow_link_posts")),
        "allowAutoPublish": bool(config.get("allow_auto_publish")),
        "capability": capability,
    }


def save_connection(
    pb: Any,
    *,
    project_id: str,
    platform_key: str,
    display_name: str = "",
    configuration: dict[str, Any] | None = None,
    secrets: dict[str, Any] | None = None,
    record_id: str = "",
    user_id: str = "",
) -> dict[str, Any]:
    platform = dist.platform_for(platform_key)
    if platform is None:
        raise ValueError("Unknown platform")
    repo = IntegrationRepo(pb)
    existing = repo.get(record_id) if record_id else None
    if existing and (
        existing.get("category") != "parasite" or existing.get("project") != project_id
    ):
        raise ValueError("Connection not found")
    cfg = dict(existing.get("configuration") or {}) if existing else {}
    for key, value in (configuration or {}).items():
        if isinstance(value, bool):
            cfg[key] = value
        elif str(value or "").strip():
            cfg[key] = str(value).strip()[:2000]
    incoming = {key: value for key, value in (secrets or {}).items() if str(value or "").strip()}
    existing_secrets: dict[str, Any] = {}
    if existing:
        # Editing one field must not wipe the others (client secret vs token).
        existing_secrets = connection_secrets(existing)
    merged = {**existing_secrets, **incoming}
    encrypted = SecretsService().encrypt(json.dumps(merged, ensure_ascii=False)) if merged else ""
    if existing:
        repo.update(
            existing["id"],
            {
                "configuration": cfg,
                "secretsEnc": encrypted or existing.get("secretsEnc") or "",
                "displayName": (display_name or existing.get("displayName") or platform.name)[:200],
                "provider": platform_key,
                "enabled": bool(existing.get("enabled", True)),
            },
        )
        return repo.get(existing["id"]) or existing
    return repo.create(
        project=project_id,
        category="parasite",
        provider=platform_key,
        display_name=(display_name or platform.name)[:200],
        configuration=cfg,
        secrets_enc=encrypted,
        enabled=True,
        created_by=user_id,
    )


async def test_connection(pb: Any, integration: dict[str, Any]) -> dict[str, Any]:
    platform_key = str(integration.get("provider") or "")
    try:
        result = await adapters.check(
            platform_key,
            dict(integration.get("configuration") or {}),
            connection_secrets(integration),
        )
    except Exception as exc:
        result = {"ok": False, "message": str(exc)[:300]}
    IntegrationRepo(pb).mark_health(
        str(integration.get("id") or ""),
        "healthy" if result.get("ok") else "unhealthy",
        now_utc(),
    )
    return result


# -- LinkedIn OAuth ---------------------------------------------------------- #
def _oauth_key() -> bytes:
    from app.services.secrets import SecretsService as _S

    return _S()._fernet._signing_key


def make_state(*, user_id: str, project_id: str, record_id: str) -> str:
    raw = f"{user_id}|{project_id}|{record_id}|{int(_now_dt().timestamp())}"
    sig = hmac.new(_oauth_key(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{raw}.{sig}"


def read_state(value: str) -> dict[str, str]:
    raw, _, sig = (value or "").partition(".")
    expected = hmac.new(_oauth_key(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    if not raw or not hmac.compare_digest(sig, expected):
        raise PermanentError("invalid OAuth state")
    user_id, project_id, record_id, stamp = (raw.split("|") + ["", "", "", ""])[:4]
    try:
        created = int(stamp)
    except ValueError as exc:
        raise PermanentError("invalid OAuth state") from exc
    if created < int(_now_dt().timestamp()) - 1800:
        raise PermanentError("OAuth state expired")
    return {"u": user_id, "p": project_id, "r": record_id}


def linkedin_authorize_url(pb: Any, integration: dict[str, Any], *, request_base: str) -> str:
    cfg = dict(integration.get("configuration") or {})
    secrets = connection_secrets(integration)
    client_id = str(cfg.get("client_id") or secrets.get("client_id") or "")
    if not client_id:
        raise PermanentError("Save the LinkedIn client ID first.")
    redirect = str(cfg.get("redirect_uri") or f"{request_base.rstrip('/')}/auth/parasite/callback")
    state = make_state(
        user_id=str(cfg.get("connected_by") or ""),
        project_id=str(integration.get("project") or ""),
        record_id=str(integration.get("id") or ""),
    )
    # Company pages need w_organization_social; requesting an unapproved scope
    # would break personal posting, so ask for it only when one was entered.
    organization = str(cfg.get("account_urn") or "").startswith("urn:li:organization:")
    scopes = "openid profile w_member_social"
    if organization:
        scopes += " w_organization_social"
    query = urlencode(
        {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect,
            "state": state,
            "scope": scopes,
        }
    )
    return f"https://www.linkedin.com/oauth/v2/authorization?{query}"


async def complete_linkedin(
    pb: Any, *, record_id: str, code: str, request_base: str
) -> dict[str, Any]:
    integration = IntegrationRepo(pb).get(record_id)
    if not integration or integration.get("category") != "parasite":
        raise PermanentError("LinkedIn connection not found")
    cfg = dict(integration.get("configuration") or {})
    secrets = connection_secrets(integration)
    client_id = str(cfg.get("client_id") or secrets.get("client_id") or "")
    client_secret = str(secrets.get("client_secret") or "")
    redirect = str(cfg.get("redirect_uri") or f"{request_base.rstrip('/')}/auth/parasite/callback")
    if not (client_id and client_secret):
        raise PermanentError("Save the LinkedIn client ID and secret first.")
    async with httpx.AsyncClient(timeout=30.0) as client:
        token_response = await client.post(
            "https://www.linkedin.com/oauth/v2/accessToken",
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect,
                "client_id": client_id,
                "client_secret": client_secret,
            },
        )
        if token_response.status_code != 200:
            raise PermanentError(f"LinkedIn rejected the code (HTTP {token_response.status_code})")
        payload = token_response.json()
        access = str(payload.get("access_token") or "")
        if not access:
            raise PermanentError("LinkedIn returned no access token")
        info = await client.get(
            "https://api.linkedin.com/v2/userinfo",
            headers={"Authorization": f"Bearer {access}"},
        )
    sub = str((info.json() if info.status_code == 200 else {}).get("sub") or "")
    name = str((info.json() if info.status_code == 200 else {}).get("name") or "")
    expires_in = int(payload.get("expires_in") or 0)
    expires_at = pb_dt(_now_dt() + dt.timedelta(seconds=expires_in)) if expires_in else ""
    cfg.update(
        {
            # A company-page URN entered by the user wins; otherwise the token
            # identifies the personal author.
            "account_urn": cfg.get("account_urn") or (f"urn:li:person:{sub}" if sub else ""),
            "account_name": cfg.get("account_name") or name,
            "token_expires_at": expires_at,
        }
    )
    updated_secrets = {
        **secrets,
        "access_token": access,
        "refresh_token": str(payload.get("refresh_token") or secrets.get("refresh_token") or ""),
        "client_id": client_id,
        "client_secret": client_secret,
    }
    IntegrationRepo(pb).update(
        record_id,
        {
            "configuration": cfg,
            "secretsEnc": SecretsService().encrypt(json.dumps(updated_secrets)),
            "healthStatus": "healthy" if sub else "degraded",
            "lastTestedAt": _today(),
            "enabled": True,
        },
    )
    return {"account": name or sub, "ok": bool(sub)}


# --------------------------------------------------------------------------- #
# Scheduling + publishing
# --------------------------------------------------------------------------- #
def schedule_piece(
    pb: Any,
    opportunity: dict[str, Any],
    *,
    when: str,
    account_id: str = "",
    confirm_account: bool = True,
) -> dict[str, Any]:
    moment = _parse_dt(when, label="schedule")
    changes: dict[str, Any] = {
        "scheduledAt": pb_dt(moment),
        "publishState": "scheduled",
        "status": "scheduled",
        "lastError": "",
    }
    account = (
        connection_by_id(pb, str(opportunity.get("project") or ""), account_id)
        if account_id
        else None
    )
    if account_id and account is None:
        raise ValueError("That publishing account is not connected to this project.")
    if account:
        if account.get("provider") != opportunity.get("platformKey"):
            raise ValueError("The selected account belongs to a different platform.")
        changes["account"] = account["id"]
        changes["platformAccount"] = account.get("displayName") or ""
        changes["dependency"] = "none"
    elif confirm_account and str(opportunity.get("dependency") or "") == "needs_account":
        raise ValueError("Connect an account for this platform first.")
    return DistributionOpportunityRepo(pb).update(opportunity["id"], changes)


def _render_for_publish(
    opportunity: dict[str, Any], *, platform_key: str = "", campaign: str = ""
) -> tuple[str, list[dict[str, Any]], bool]:
    """Return body + effective links + whether the primary link is unresolved."""
    links = [dict(link) for link in (opportunity.get("links") or [])]
    unresolved_primary = False
    for link in links:
        if not link.get("include", True):
            continue
        url = dist.normalize_url(link.get("url"))
        valid = False
        if url:
            try:
                validate_url(url)
                valid = True
            except UnsafeUrlError:
                valid = False
        if valid:
            link["url"] = dist.tagged_url(url, platform_key=platform_key, campaign=campaign) or url
            link["resolved"] = True
            link["pending"] = False
            continue
        # Unresolved placeholders must never reach a published body.
        link["include"] = False
        link["resolved"] = False
        link["pending"] = True
        if link.get("kind", "primary") == "primary":
            unresolved_primary = True
    body = para.render_body(opportunity.get("draftBody") or "", links)
    return body, links, unresolved_primary


class _PublicationProbe(HTMLParser):
    """Collect anchors, canonical and hreflang links from a live page."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[dict[str, str]] = []
        self.canonical = ""
        self.alternates: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = {key.lower(): (value or "") for key, value in attrs}
        if tag.lower() == "a" and values.get("href"):
            self.anchors.append(values)
        elif tag.lower() == "link":
            rel = values.get("rel", "").lower().split()
            if "canonical" in rel and values.get("href"):
                self.canonical = values["href"]
            if "alternate" in rel and values.get("hreflang"):
                self.alternates.append(values)


def _identity(url: str) -> str:
    """Host + path, ignoring scheme, query and a trailing slash."""
    parsed = urlparse(dist.normalize_url(url))
    return f"{parsed.netloc.lower()}{parsed.path or '/'}".rstrip("/")


async def verify_publication(
    ctx: Any,
    *,
    opportunity: dict[str, Any],
    platform: dist.Platform,
    published_url: str,
    links: list[dict[str, Any]],
) -> dict[str, Any]:
    """Read the published page back: an anchor is a fact, not an assumption."""
    repo = DistributionOpportunityRepo(ctx.pb)
    changes: dict[str, Any] = {
        "verificationStatus": "unverifiable",
        "verifiedAt": pb_dt(now_utc()),
        "observedRel": "",
        "canonicalUrl": "",
    }
    intended = {
        _identity(str(link.get("url") or ""))
        for link in links
        if link.get("include", True) and dist.normalize_url(link.get("url"))
    }
    if platform.verification == "none" or not published_url:
        repo.update(opportunity["id"], changes)
        return changes
    try:
        validate_url(published_url)
    except UnsafeUrlError:
        repo.update(opportunity["id"], changes)
        return changes
    async with httpx.AsyncClient(
        timeout=15.0,
        headers={"User-Agent": "EzDistro-Parasite-Verify/1.0"},
    ) as client:
        response = await _get(client, published_url)
    if response is None or response.status_code >= 400:
        repo.update(opportunity["id"], changes)
        return changes
    probe = _PublicationProbe()
    try:
        probe.feed(response.text[:2_000_000])
    except Exception:  # noqa: BLE001 - malformed HTML must not fail a publish
        repo.update(opportunity["id"], changes)
        return changes

    observed_rel = ""
    found = False
    for anchor in probe.anchors:
        if _identity(anchor.get("href", "")) in intended:
            found = True
            observed_rel = anchor.get("rel", "")
            break
    canonical = probe.canonical
    if not found and canonical and _identity(canonical) in intended:
        found = True
    changes.update(
        {
            "verificationStatus": "verified" if found else "unverified",
            "observedRel": observed_rel[:200],
            "canonicalUrl": dist.normalize_url(canonical)[:2000],
        }
    )
    repo.update(opportunity["id"], changes)
    if found:
        ctx.info("parasite publication verified on the live page")
    else:
        ctx.warning(
            "parasite publication could not be verified on the live page",
            {"opportunity": opportunity["id"], "url": published_url},
        )
    return changes


async def run_preflight(ctx: Any) -> dict[str, Any]:
    """One cheap authenticated call per connected platform; a failure disables it."""
    checked = 0
    failed: list[str] = []
    for integration in connections(ctx.pb, ctx.project_id):
        platform = dist.platform_for(str(integration.get("provider") or ""))
        if platform is None or not platform.preflight:
            continue
        checked += 1
        try:
            result = await adapters.check(
                platform.key,
                dict(integration.get("configuration") or {}),
                connection_secrets(integration),
            )
        except Exception as exc:  # noqa: BLE001 - report, never crash the batch
            result = {"ok": False, "message": f"{type(exc).__name__}: {exc}"[:300]}
        healthy = bool(result.get("ok"))
        IntegrationRepo(ctx.pb).mark_health(
            str(integration["id"]), "healthy" if healthy else "unhealthy", now_utc()
        )
        if not healthy:
            failed.append(platform.name)
            IntegrationRepo(ctx.pb).set_enabled(str(integration["id"]), False)
            ctx.warning(
                f"{platform.name} preflight failed — automatic publishing disabled",
                {"message": str(result.get("message") or "")[:300]},
            )
    for warning in dist.capability_warnings():
        logger.warning("parasite.api_sunset", warning=warning)
        ctx.warning(warning)
    return {"checked": checked, "failed": failed}


def queue_preflight(pb: Any, project_id: str, *, key: str = "") -> dict[str, Any] | None:
    """Queue a preflight unless the same day (or the given key) already ran."""
    stamp = key or dt.date.today().isoformat()
    return JobRepo(pb).create(
        project=project_id,
        type="parasite_preflight",
        payload={"trigger": "connect" if key else "daily"},
        idempotency_key=f"parasite:preflight:{project_id}:{stamp}",
        max_attempts=2,
        entity_type="project",
        entity_id=project_id,
    )


def queue_daily_preflight(pb: Any) -> int:
    """One daily preflight per project that has a parasite account."""
    projects = {
        str(row.get("project") or "")
        for row in IntegrationRepo(pb).list_all(filter='category="parasite"', fields="project")
    }
    created = 0
    for project_id in sorted(project for project in projects if project):
        try:
            queue_preflight(pb, project_id)
            created += 1
        except Exception:  # noqa: BLE001 - one project must not stop the rest
            logger.exception("parasite.preflight.queue_failed", project=project_id)
    return created


async def publish_piece(
    ctx: Any,
    *,
    opportunity: dict[str, Any],
    confirm_uncertain: bool = False,
) -> dict[str, Any]:
    repo = DistributionOpportunityRepo(ctx.pb)
    fresh = repo.get(opportunity["id"]) or opportunity
    if fresh.get("status") == "published":
        return {"opportunityId": fresh["id"], "skipped": True, "reason": "already_published"}
    if fresh.get("publishState") == "uncertain" and not confirm_uncertain:
        raise PermanentError(
            "This piece may already be live. Check the account, then confirm before retrying."
        )
    if fresh.get("publishState") == "publishing":
        raise TransientError("This piece is already being published.")

    campaign = DistributionCampaignRepo(ctx.pb).get(str(fresh.get("campaign") or "")) or {}
    if campaign.get("project") != ctx.project_id:
        raise PermanentError("parasite piece does not belong to this project")
    account_id = str(fresh.get("account") or "")
    account = connection_by_id(ctx.pb, ctx.project_id, account_id) if account_id else None
    if account is None:
        repo.update(
            fresh["id"],
            {
                "dependency": "needs_account",
                "lastError": "No publishing account is selected for this piece.",
                "publishState": "idle",
            },
        )
        raise PermanentError("Connect and select a publishing account for this platform.")
    if not account.get("enabled", True):
        repo.update(
            fresh["id"],
            {
                "dependency": "needs_account",
                "lastError": "The selected publishing account is disabled.",
                "publishState": "idle",
            },
        )
        raise PermanentError("Reconnect or enable the selected publishing account.")
    expires = str((account.get("configuration") or {}).get("token_expires_at") or "")
    if expires:
        try:
            expired = _parse_dt(expires) <= _now_dt()
        except ValueError:
            expired = False
        if expired:
            repo.update(
                fresh["id"],
                {
                    "dependency": "needs_account",
                    "lastError": "The account's access token expired — reconnect it.",
                    "publishState": "idle",
                },
            )
            raise PermanentError("The account's access token expired — reconnect it.")
    if str(account.get("provider") or "") != str(fresh.get("platformKey") or ""):
        raise PermanentError("The selected account belongs to a different platform.")

    platform = dist.platform_for(str(fresh.get("platformKey") or ""))
    if platform is None:
        raise PermanentError("unknown platform")
    capability = para.account_capability(platform, account)
    if str(fresh.get("format") or "") not in capability["autoFormats"]:
        raise PermanentError(
            f"{platform.name} cannot publish “{fresh.get('format')}” automatically — use the manual path."
        )

    body, links, unresolved_primary = _render_for_publish(
        fresh,
        platform_key=platform.key,
        campaign=str(fresh.get("campaign") or ""),
    )
    if not body.strip():
        raise PermanentError("There is no draft to publish.")
    if unresolved_primary:
        repo.update(
            fresh["id"],
            {
                "dependency": "waiting_for_source",
                "links": links,
                "lastError": "The primary destination has no verified live URL yet.",
            },
        )
        raise PermanentError("The primary link page is not published yet — it is a dependency.")

    account_config = dict(account.get("configuration") or {})
    has_link = any(
        link.get("include", True) and dist.normalize_url(link.get("url")) for link in links
    )
    if platform.link_opt_in and has_link and not bool(account_config.get("allow_link_posts")):
        raise PermanentError(
            f"{platform.name} link posts need an explicit opt-in on the account "
            "(and cost more per post)."
        )
    if platform.auto_opt_in and not bool(account_config.get("allow_auto_publish")):
        raise PermanentError(
            f"{platform.name} automatic posting is off. Enable it on the account "
            "only after reading the destination's current rules."
        )
    cost = dist.post_cost(platform, has_link=has_link)
    settings = ProjectSettingsRepo(ctx.pb).get_for_project(ctx.project_id)
    cap = float((settings.get("distribution") or {}).get("dailyCostCapUsd") or 0)
    if cap > 0 and cost > 0:
        today_start = f"{_today()[:10]} 00:00:00.000Z"
        spent = sum(
            float(row.get("costUsd") or 0)
            for row in repo.list_all(
                filter=(
                    f'project="{ctx.project_id}" && costUsd>0 && lastAttemptAt>="{today_start}"'
                )
            )
        )
        if spent + cost > cap:
            message = (
                f"Daily cost cap of ${cap:.2f} reached (${spent:.2f} spent today); "
                f"this post would cost ${cost:.2f}."
            )
            repo.update(fresh["id"], {"lastError": message})
            raise PermanentError(message)

    attempts = int(fresh.get("attemptCount") or 0) + 1
    repo.update(
        fresh["id"],
        {
            "status": "publishing",
            "publishState": "publishing",
            "links": links,
            "attemptCount": attempts,
            "lastAttemptAt": _today(),
            "lastError": "",
            "account": account_id,
            "platformAccount": account.get("displayName") or "",
        },
    )
    post = adapters.ParasitePost(
        title=str(fresh.get("draftHeadline") or fresh.get("headline") or ""),
        body=body,
        url=dist.normalize_url(fresh.get("pageUrl")) or dist.normalize_url(para.primary_url(links)),
        tags=list(platform.tags),
        format=str(fresh.get("format") or ""),
        destination=str(account.get("configuration", {}).get("subreddit") or ""),
    )
    try:
        result = await adapters.publish(
            str(fresh.get("platformKey") or ""),
            dict(account.get("configuration") or {}),
            connection_secrets(account),
            post,
        )
    except adapters.AmbiguousPublishError as exc:
        repo.update(
            fresh["id"],
            {
                "status": "failed",
                "publishState": "uncertain",
                "lastError": str(exc)[:8000],
                "costUsd": cost,
                "verificationStatus": "unverifiable",
            },
        )
        ctx.error_event(str(exc), {"opportunityId": fresh["id"]})
        return {"opportunityId": fresh["id"], "uncertain": True, "error": str(exc)}
    except TransientError as exc:
        repo.update(
            fresh["id"],
            {
                "status": "failed",
                "publishState": "failed",
                "lastError": str(exc)[:8000],
            },
        )
        raise
    except adapters.PublishAuthError as exc:
        repo.update(
            fresh["id"],
            {
                "status": "failed",
                "publishState": "failed",
                "dependency": "needs_account",
                "lastError": str(exc)[:8000],
            },
        )
        IntegrationRepo(ctx.pb).mark_health(str(account.get("id") or ""), "unhealthy", now_utc())
        # Pause this account so the next automatic piece does not repeat the
        # same rejection; independent platforms keep working.
        IntegrationRepo(ctx.pb).set_enabled(str(account.get("id") or ""), False)
        ctx.error_event(str(exc), {"opportunityId": fresh["id"]})
        return {"opportunityId": fresh["id"], "error": str(exc), "needs_reconnect": True}
    except ProviderError as exc:
        repo.update(
            fresh["id"],
            {
                "status": "failed",
                "publishState": "failed",
                "lastError": str(exc)[:8000],
            },
        )
        ctx.error_event(str(exc), {"opportunityId": fresh["id"]})
        return {"opportunityId": fresh["id"], "error": str(exc)}
    except Exception as exc:
        repo.update(
            fresh["id"],
            {
                "status": "failed",
                "publishState": "failed",
                "lastError": str(exc)[:8000],
            },
        )
        raise

    published_at = _today()
    repo.update(
        fresh["id"],
        {
            "status": "published",
            "publishState": "published",
            "publicationId": result.external_id,
            "publishedUrl": dist.normalize_url(result.url) or fresh.get("publishedUrl") or "",
            "publishedAt": published_at,
            "dependency": "none",
            "lastError": "",
            "costUsd": cost,
            "verificationStatus": "unverifiable",
        },
    )
    await verify_publication(
        ctx,
        opportunity=fresh,
        platform=platform,
        published_url=dist.normalize_url(result.url) or str(fresh.get("publishedUrl") or ""),
        links=links,
    )
    ctx.info(f"parasite piece published to {platform.name}")
    return {
        "opportunityId": fresh["id"],
        "url": result.url,
        "publicationId": result.external_id,
        "automatic": True,
    }


def confirm_uncertain(
    pb: Any, opportunity: dict[str, Any], *, url: str = "", published: bool = False
) -> dict[str, Any]:
    """Human resolution of an ambiguous result: record it or retry deliberately."""
    if published:
        destination = dist.normalize_url(url)
        if not destination:
            raise ValueError("Enter the public URL of the post.")
        return DistributionOpportunityRepo(pb).update(
            opportunity["id"],
            {
                "status": "published",
                "publishState": "published",
                "publishedUrl": destination,
                "publishedAt": _today(),
                "dependency": "none",
                "lastError": "",
            },
        )
    return DistributionOpportunityRepo(pb).update(
        opportunity["id"],
        {
            "publishState": "idle",
            "status": "scheduled" if opportunity.get("scheduledAt") else "ready",
            "dependency": "none",
            "lastError": "Marked safe to retry by a user.",
        },
    )


# --------------------------------------------------------------------------- #
# Autonomous tick
# --------------------------------------------------------------------------- #
def _queue(
    pb: Any,
    campaign: dict[str, Any],
    *,
    job_type: str,
    payload: dict[str, Any],
    key: str,
    entity_type: str,
    entity_id: str,
) -> None:
    JobRepo(pb).create(
        project=str(campaign.get("project") or ""),
        type=job_type,
        payload=payload,
        idempotency_key=key,
        entity_type=entity_type,
        entity_id=entity_id,
        max_attempts=3,
    )


def run_tick(pb: Any) -> int:
    """Autonomous heartbeat: plan, write, publish — with idempotent keys.

    Automatic campaigns plan and write on their own. Any active campaign can
    publish a piece whose schedule is due, because scheduling is an explicit
    approval in review mode too.
    """
    created = 0
    now = _now_dt()
    stamp = now.strftime("%Y%m%d%H%M")
    campaigns = DistributionCampaignRepo(pb).all_active()
    repo = DistributionOpportunityRepo(pb)
    due_by_project: dict[str, list[dict[str, Any]]] = {}
    stale_by_project: dict[str, list[dict[str, Any]]] = {}
    for campaign in campaigns:
        try:
            project_id = str(campaign.get("project") or "")
            automatic = str(campaign.get("mode") or "") == "automatic"
            if automatic:
                last_plan = _parse_dt(str(campaign.get("lastPlannedAt") or ""))
                cadence = max(1, int(campaign.get("cadenceDays") or 2))
                if last_plan + dt.timedelta(days=cadence) <= now:
                    _queue(
                        pb,
                        campaign,
                        job_type="parasite_plan",
                        payload={"campaignId": campaign["id"]},
                        key=f"parasite:plan:{campaign['id']}:{stamp[:10]}",
                        entity_type="distribution_campaign",
                        entity_id=campaign["id"],
                    )
                    created += 1
                for opportunity in repo.all_for_campaign(campaign["id"]):
                    if not needs_draft(opportunity):
                        continue
                    _queue_draft(pb, campaign, opportunity)
                    created += 1

            due_rows = due_by_project.get(project_id)
            if due_rows is None:
                due_rows = due_opportunities(repo, project_id, now=pb_dt(now))
                due_by_project[project_id] = due_rows
            for opportunity in due_rows:
                if opportunity.get("campaign") != campaign["id"]:
                    continue
                if opportunity.get("dependency") == "needs_account":
                    # Paused until the account is reconnected or reassigned.
                    continue
                if automatic and not _account_healthy(pb, opportunity):
                    # No unattended publishing until a preflight has passed.
                    # A failed check disables the account, but a freshly
                    # connected one must not publish before its first check.
                    continue
                if destination_ready(opportunity):
                    _queue(
                        pb,
                        campaign,
                        job_type="parasite_publish",
                        payload={"opportunityId": opportunity["id"]},
                        key=(
                            f"parasite:publish:{opportunity['id']}:"
                            f"{opportunity.get('scheduledAt') or ''}"
                        ),
                        entity_type="distribution_opportunity",
                        entity_id=opportunity["id"],
                    )
                    created += 1
                else:
                    # A due piece without a draft is written first, then
                    # published on a later tick.
                    _queue_draft(pb, campaign, opportunity)
                    created += 1

            # A publish that never reported back: unknown outcome, never repost.
            stale_rows = stale_by_project.get(project_id)
            if stale_rows is None:
                stale_rows = stale_publishing(
                    repo,
                    project_id,
                    before=pb_dt(now - dt.timedelta(minutes=PUBLISH_LEASE_MINUTES)),
                )
                stale_by_project[project_id] = stale_rows
            for stale in stale_rows:
                if stale.get("campaign") != campaign["id"]:
                    continue
                repo.update(
                    stale["id"],
                    {
                        "publishState": "uncertain",
                        "status": "failed",
                        "lastError": (
                            "The worker stopped before the platform confirmed this post. "
                            "Check the account before retrying."
                        ),
                    },
                )
        except Exception:
            logger.exception("parasite.tick.campaign_failed", campaign_id=campaign.get("id"))
            continue
    return created


def _account_healthy(pb: Any, opportunity: dict[str, Any]) -> bool:
    """Automatic publishing needs a connected account whose preflight passed."""
    account_id = str(opportunity.get("account") or "")
    if not account_id:
        return False
    account = IntegrationRepo(pb).get(account_id)
    if not account or not account.get("enabled", True):
        return False
    return str(account.get("healthStatus") or "") == "healthy"


def destination_ready(opportunity: dict[str, Any]) -> bool:
    """A piece can publish only once it has a draft and is not finished."""
    if opportunity.get("status") in {"published", "dismissed", "publishing"}:
        return False
    return bool(str(opportunity.get("draftBody") or "").strip())


def needs_draft(opportunity: dict[str, Any]) -> bool:
    """Only work-in-progress pieces are worth writing; never retry a finished one."""
    if opportunity.get("status") not in {"suggested", "preparing", "scheduled", "ready"}:
        return False
    return not str(opportunity.get("draftBody") or "").strip()


def _queue_draft(pb: Any, campaign: dict[str, Any], opportunity: dict[str, Any]) -> None:
    version = int(opportunity.get("draftVersion") or 0) + 1
    _queue(
        pb,
        campaign,
        job_type="parasite_generate_draft",
        payload={"opportunityId": opportunity["id"]},
        key=f"parasite:draft:{opportunity['id']}:v{version}",
        entity_type="distribution_opportunity",
        entity_id=opportunity["id"],
    )


def coverage_for(pb: Any, campaign: dict[str, Any]) -> dict[str, Any]:
    pages = ParasitePageRepo(pb).list_for_project(str(campaign.get("project") or ""))
    opportunities = DistributionOpportunityRepo(pb).all_for_campaign(str(campaign.get("id") or ""))
    result = para.coverage(pages, opportunities)
    DistributionCampaignRepo(pb).update(campaign["id"], {"coverage": result})
    return result


# --------------------------------------------------------------------------- #
# Job handlers
# --------------------------------------------------------------------------- #
def _register() -> None:
    from app.jobs.handlers import register_job

    @register_job("parasite_refresh_pages")
    async def handle_refresh_pages(ctx: Any) -> dict[str, Any]:
        return await refresh_pages(ctx)

    @register_job("parasite_plan")
    async def handle_plan(ctx: Any) -> dict[str, Any]:
        payload = ctx.payload()
        campaign_id = str(payload.get("campaignId") or "")
        campaign = DistributionCampaignRepo(ctx.pb).get(campaign_id) if campaign_id else None
        if campaign is None:
            raise PermanentError("parasite campaign not found")
        return await plan_campaign(ctx, campaign=campaign, force=bool(payload.get("force")))

    @register_job("parasite_generate_draft")
    async def handle_generate(ctx: Any) -> dict[str, Any]:
        payload = ctx.payload()
        opportunity_id = str(payload.get("opportunityId") or "")
        opportunity = (
            DistributionOpportunityRepo(ctx.pb).get(opportunity_id) if opportunity_id else None
        )
        if opportunity is None:
            raise PermanentError("parasite piece not found")
        expected = payload.get("expectedVersion")
        return await generate_piece(
            ctx,
            opportunity=opportunity,
            regenerate=bool(payload.get("regenerate")),
            expected_version=int(expected) if expected is not None else None,
        )

    @register_job("parasite_publish")
    async def handle_publish(ctx: Any) -> dict[str, Any]:
        payload = ctx.payload()
        opportunity_id = str(payload.get("opportunityId") or "")
        opportunity = (
            DistributionOpportunityRepo(ctx.pb).get(opportunity_id) if opportunity_id else None
        )
        if opportunity is None:
            raise PermanentError("parasite piece not found")
        return await publish_piece(
            ctx, opportunity=opportunity, confirm_uncertain=bool(payload.get("confirmUncertain"))
        )

    @register_job("parasite_tick")
    async def handle_tick(ctx: Any) -> dict[str, Any]:
        return {"queued": run_tick(ctx.pb)}

    @register_job("parasite_preflight")
    async def handle_preflight(ctx: Any) -> dict[str, Any]:
        return await run_preflight(ctx)


_register()
