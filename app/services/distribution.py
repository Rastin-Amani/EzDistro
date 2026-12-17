"""Distribution workspace service.

The loop this implements, in the user's words: *select content → find a few
suitable opportunities → choose one → generate and edit → copy → record
publication*. Publication stays manual; the app prepares the work.

Honesty rules baked in here:

- the LLM may only choose a platform that exists in the code catalog;
- a community or publication that needs a specific destination is never
  invented — it is labelled "needs research" until the user names it;
- without a research source (SERP) every recommendation is provisional and is
  marked as such on the opportunity;
- an unpublished source never gets a future URL written into publish-ready
  copy: the draft carries a link token, and the link resolves when the real
  URL exists.
"""

from __future__ import annotations

import datetime as dt
import json
import re
from typing import Any

from pocketbase.errors import ClientResponseError

from app.domain import distribution as dist
from app.domain.chunker import strip_html
from app.domain.parsing import extract_json
from app.providers.base import GenerationParams, PermanentError
from app.repositories.articles import ArticleRepo
from app.repositories.distribution import (
    DistributionCampaignRepo,
    DistributionOpportunityRepo,
)
from app.repositories.jobs import JobRepo, now_utc, pb_dt
from app.repositories.projects import ProjectSettingsRepo
from app.repositories.topics import TopicRepo
from app.services.prompt_service import PromptService
from app.services.serp import serp_available

DRAFTS_PER_OPPORTUNITY = 10
SOURCE_CONTENT_CHARS = 7000


# --------------------------------------------------------------------------- #
# Source resolution
# --------------------------------------------------------------------------- #
def _source_records(pb: Any, campaign: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    article_id = str(campaign.get("sourceArticle") or "")
    topic_id = str(campaign.get("sourceTopic") or "")
    article = ArticleRepo(pb).get(article_id) if article_id else None
    topic = TopicRepo(pb).get(topic_id) if topic_id else None
    article = article or {}
    topic = topic or {}
    if not topic and article.get("topicId"):
        topic = TopicRepo(pb).get(str(article["topicId"])) or {}
    if not article and topic.get("articleId"):
        article = ArticleRepo(pb).get(str(topic["articleId"])) or {}
    return article, topic


def source_material(pb: Any, campaign: dict[str, Any]) -> dict[str, Any]:
    article, topic = _source_records(pb, campaign)
    content = article.get("finalHtml") or article.get("generatedContent") or ""
    url = dist.normalize_url(article.get("wordpressUrl") or topic.get("url") or "")
    published = bool(url) and (
        article.get("status") == "published" or (not article and bool(topic.get("url")))
    )
    return {
        "article": article,
        "topic": topic,
        "title": article.get("title") or topic.get("title") or "",
        "keyword": topic.get("keyword") or "",
        "content": content,
        "url": url,
        "published": published,
    }


def _material_summary(material: dict[str, Any]) -> dict[str, Any]:
    return dist.source_summary(
        title=material["title"],
        keyword=material["keyword"],
        content=material["content"],
        url=material["url"],
        published=material["published"],
        max_chars=SOURCE_CONTENT_CHARS,
    )


def _source_ids(article: dict[str, Any], topic: dict[str, Any]) -> tuple[str, str]:
    return str(article.get("id") or ""), str(topic.get("id") or "")


# --------------------------------------------------------------------------- #
# Campaigns
# --------------------------------------------------------------------------- #
def _campaign_title(material: dict[str, Any], source_type: str) -> str:
    title = str(material["title"] or "").strip()
    if not title:
        return "Distribution"
    return f"Distribution: {title}"[:500]


def _effective_words(row: dict[str, Any]) -> int:
    words = int(row.get("wordCount") or 0)
    if words:
        return words
    from app.domain.chunker import word_count_from_html

    return word_count_from_html(row.get("finalHtml") or row.get("generatedContent") or "")


def _pick_next_article(pb: Any, project_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """Project-level answer to "what should I promote next?".

    Deterministic: published pages with a real URL and enough material first;
    articles that already have a campaign are considered only after the rest.
    Returns (article, recommendation). The article may be empty when the honest
    answer is "improve something first" or "nothing worthwhile found".
    """
    articles = ArticleRepo(pb).list_records(
        filter=f'project="{project_id}" && status="published"',
        sort="-wordCount,-publishedAt",
        per_page=50,
        fields=(
            "id,title,wordCount,status,wordpressUrl,topicId,publishedAt,slug,"
            "finalHtml,generatedContent"
        ),
    )
    published = [row for row in articles if dist.normalize_url(row.get("wordpressUrl"))]
    if published:
        campaigns = DistributionCampaignRepo(pb).list_for_project(project_id, per_page=100)
        per_article: dict[str, int] = {}
        for campaign in campaigns:
            article_id = str(campaign.get("sourceArticle") or "")
            if article_id:
                per_article[article_id] = per_article.get(article_id, 0) + 1
        ranked = sorted(
            published,
            key=lambda row: (
                per_article.get(str(row.get("id") or ""), 0),
                -_effective_words(row),
            ),
        )
        chosen = ranked[0]
        if _effective_words(chosen) < 400:
            return chosen, {
                "kind": "improve_first",
                "articleId": str(chosen.get("id") or ""),
                "message": (
                    "This article is too thin to support a useful contribution elsewhere. "
                    "Improve it first, then promote it."
                ),
            }
        if per_article.get(str(chosen.get("id") or ""), 0) == 0:
            return chosen, {"kind": "ok", "articleId": str(chosen.get("id") or "")}
        return chosen, {
            "kind": "no_opportunity",
            "articleId": str(chosen.get("id") or ""),
            "message": (
                "Every published article already has a distribution campaign. Review the "
                "queue, record outcomes, or publish new content before asking again."
            ),
        }

    drafts = ArticleRepo(pb).list_records(
        filter=f'project="{project_id}"',
        sort="-updated",
        per_page=20,
        fields="id,title,status,wordCount,wordpressUrl,topicId,finalHtml,generatedContent",
    )
    with_content = [
        row for row in drafts if (row.get("finalHtml") or row.get("generatedContent") or "").strip()
    ]
    if with_content:
        chosen = with_content[0]
        return chosen, {
            "kind": "improve_first",
            "articleId": str(chosen.get("id") or ""),
            "message": (
                "No published page has a working destination URL yet. Publish this article "
                "first — distribution needs a real link and real source material."
            ),
        }
    return {}, {
        "kind": "no_opportunity",
        "message": (
            "No published article with enough material was found. Write and publish "
            "something useful before promoting it elsewhere."
        ),
    }


def start_campaign(
    pb: Any,
    *,
    project_id: str,
    source_type: str,
    source_article_id: str = "",
    source_topic_id: str = "",
    goal: str = "",
    user_id: str = "",
) -> tuple[dict[str, Any], bool]:
    """Create (or reuse) a campaign and queue its first discovery run.

    Returns (campaign, created). A project-level campaign stores the chosen
    source article so the rest of the workspace has one clear subject.
    """
    source_type = source_type if source_type in {"article", "topic", "project"} else "article"
    article: dict[str, Any] = {}
    topic: dict[str, Any] = {}
    recommendation: dict[str, Any] = {}

    if source_type == "project":
        article, recommendation = _pick_next_article(pb, project_id)
        if article:
            source_article_id = str(article.get("id") or "")
            source_topic_id = str(article.get("topicId") or "")
    elif source_type == "article":
        article = (ArticleRepo(pb).get(source_article_id) if source_article_id else None) or {}
        if not article or article.get("project") != project_id:
            raise ValueError("Article not found")
        topic = (
            TopicRepo(pb).get(str(article["topicId"])) if article.get("topicId") else None
        ) or {}
        source_topic_id = str(topic.get("id") or "")
    elif source_type == "topic":
        topic = (TopicRepo(pb).get(source_topic_id) if source_topic_id else None) or {}
        if not topic or topic.get("project") != project_id:
            raise ValueError("Topic not found")
        article = (
            ArticleRepo(pb).get(str(topic["articleId"])) if topic.get("articleId") else None
        ) or {}
        source_article_id = str(article.get("id") or "")
    if topic and topic.get("project") and topic.get("project") != project_id:
        raise ValueError("Topic not found")
    if article and article.get("project") and article.get("project") != project_id:
        raise ValueError("Article not found")

    material = {
        "title": article.get("title") or topic.get("title") or "",
        "keyword": topic.get("keyword") or "",
        "content": article.get("finalHtml") or article.get("generatedContent") or "",
        "url": dist.normalize_url(article.get("wordpressUrl") or topic.get("url") or ""),
        "published": bool(dist.normalize_url(article.get("wordpressUrl") or topic.get("url") or ""))
        and (article.get("status") == "published" or not article),
    }

    repo = DistributionCampaignRepo(pb)
    if source_article_id or source_topic_id:
        for existing in repo.for_source(
            project_id, article_id=source_article_id, topic_id=source_topic_id
        ):
            if existing.get("status") == "active":
                if goal and goal != existing.get("goal"):
                    existing = repo.update(existing["id"], {"goal": goal})
                return existing, False

    campaign = repo.create_campaign(
        project=project_id,
        source_type=source_type,
        title=_campaign_title(material, source_type),
        source_article=source_article_id,
        source_topic=source_topic_id,
        goal=(goal or "")[:4000],
        recommendation=recommendation,
        created_by=user_id,
    )

    if recommendation.get("kind") in {"improve_first", "no_opportunity"}:
        repo.update(
            campaign["id"],
            {
                "status": "completed",
                "recommendation": recommendation,
                "lastRunAt": pb_dt(now_utc()),
            },
        )
        return repo.get(campaign["id"]) or campaign, True

    job = JobRepo(pb).create(
        project=project_id,
        type="find_distribution_opportunities",
        payload={"campaignId": campaign["id"]},
        idempotency_key=f"distribution:find:{campaign['id']}",
        entity_type="distribution_campaign",
        entity_id=campaign["id"],
        max_attempts=2,
    )
    repo.update(campaign["id"], {"lastJob": job["id"]})
    return repo.get(campaign["id"]) or campaign, True


def _today() -> str:
    return pb_dt(now_utc())


# --------------------------------------------------------------------------- #
# Opportunity discovery
# --------------------------------------------------------------------------- #
async def _research_evidence(
    ctx: Any, material: dict[str, Any]
) -> tuple[list[dict[str, Any]], bool, str]:
    """Optional live evidence. Never fabricates a discussion or a rule."""
    try:
        provider = ctx.registry.get_serp_provider(ctx.config.project, ctx.config.settings)
    except Exception as exc:  # a missing/broken SERP connection is not fatal
        ctx.warning(f"distribution research source unavailable: {exc}")
        return [], False, "unavailable"
    if not serp_available(provider):
        return [], False, "none"

    keyword = material["keyword"] or material["title"]
    if not keyword:
        return [], False, "none"
    targeting = ctx.config.settings or {}

    queries = [keyword, f"{keyword} discussion"]
    evidence: list[dict[str, Any]] = []
    seen: set[str] = set()
    for query in queries:
        try:
            observation = await provider.search(
                keyword=query,
                locale=str(targeting.get("targetLocale") or ctx.config.language),
                location=str(targeting.get("targetCountry") or ""),
            )
        except Exception as exc:
            ctx.warning(f"distribution research query failed: {exc}")
            continue
        for result in list(getattr(observation, "results", []) or [])[:8]:
            url = dist.normalize_url(getattr(result, "url", ""))
            if not url or url in seen:
                continue
            seen.add(url)
            evidence.append(
                {
                    "source": getattr(result, "domain", "") or "",
                    "title": getattr(result, "title", "") or "",
                    "url": url,
                    "note": (getattr(result, "snippet", "") or "")[:280],
                    "checkedAt": _today(),
                }
            )
    return evidence[:12], bool(evidence), "serp" if evidence else "serp_empty"


def _base_link(
    *,
    item: dict[str, Any],
    material: dict[str, Any],
    published_url: str,
    anchor_fallback: str,
) -> dict[str, Any]:
    raw_link: dict[str, Any] = dict(item.get("link") or {})
    include = item.get("link_include")
    if not isinstance(include, bool):
        include = bool(raw_link.get("include", True))
    anchor = str(
        item.get("link_anchor") or raw_link.get("anchor") or anchor_fallback or "the full guide"
    ).strip()[:500]
    url = published_url if include else ""
    return {
        "include": include,
        "anchor": anchor,
        "placement": str(item.get("link_placement") or raw_link.get("placement") or "").strip()[
            :2000
        ],
        "reason": str(item.get("link_reason") or raw_link.get("reason") or "").strip()[:2000],
        "fallback": str(
            item.get("link_fallback")
            or raw_link.get("fallback")
            or (
                "If the destination does not allow a link, publish the same contribution "
                "without one."
            )
        ).strip()[:2000],
        "targetArticleId": str(material["article"].get("id") or ""),
        "targetTopicId": str(material["topic"].get("id") or ""),
        "url": url,
        "resolved": bool(url),
        "pending": bool(include and not url),
    }


def _normalize_fit(value: Any) -> str:
    text = re.sub(r"[\s-]+", "_", str(value or "").strip().lower())
    aliases = {
        "strong_fit": "strong",
        "possible_fit": "possible",
        "needs_research": "needs_research",
        "needs_more_research": "needs_research",
    }
    text = aliases.get(text, text)
    return text if text in dist.FITS else "needs_research"


def _normalize_benefit(value: Any) -> str:
    text = re.sub(r"[\s-]+", "_", str(value or "").strip().lower())
    return text if text in dist.BENEFITS else "referral_traffic"


def _clean_evidence(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in list(raw or [])[:10]:
        if isinstance(item, str):
            item = {"source": item}
        if not isinstance(item, dict):
            continue
        url = dist.normalize_url(item.get("url"))
        source = str(item.get("source") or item.get("title") or "").strip()[:300]
        note = str(item.get("note") or "")[:600]
        if not (url or source):
            continue
        out.append(
            {
                "source": source or url,
                "title": str(item.get("title") or "")[:300],
                "url": url,
                "note": note,
                "checkedAt": str(item.get("checkedAt") or _today()),
            }
        )
    return out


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
        claim = str(item.get("claim") or "").strip()
        if claim:
            out.append(
                {
                    "claim": claim[:600],
                    "needs": str(item.get("needs") or item.get("why") or "").strip()[:600],
                }
            )
    return out


def _opportunity_row(
    item: dict[str, Any],
    *,
    candidates: dict[str, dict[str, Any]],
    material: dict[str, Any],
    campaign: dict[str, Any],
    research_ok: bool,
    provisional: bool,
    default_evidence: list[dict[str, Any]],
) -> dict[str, Any] | None:
    key = str(item.get("platform_key") or item.get("platform") or "").strip().lower()
    candidate = candidates.get(key)
    if candidate is None:
        return None
    platform = dist.platform_for(key)
    if platform is None:
        return None

    destination_name = str(
        item.get("destination_name") or item.get("destination") or platform.name
    ).strip()[:500]
    destination_url = dist.normalize_url(item.get("destination_url") or item.get("url"))
    evidence = _clean_evidence(item.get("evidence")) or default_evidence
    # A destination URL is only kept when the research evidence actually contains
    # it. A model-invented thread or submission URL is worse than none.
    verified_urls = {entry.get("url") for entry in evidence if entry.get("url")}
    if destination_url and destination_url not in verified_urls:
        destination_url = ""
    needs_specific = (
        platform.needs_specific_destination
        and not destination_url
        and (
            destination_name.strip().lower()
            in {"", platform.name.lower(), "reddit", "quora", "stack overflow"}
        )
    )
    if needs_specific:
        destination_name = "Choose a specific community or publication"

    fit = _normalize_fit(item.get("fit") or item.get("confidence"))
    if provisional and fit == "strong":
        fit = "possible"
    if needs_specific or (provisional and not evidence):
        fit = "needs_research"
    benefit = _normalize_benefit(item.get("benefit"))

    source_published = bool(material["published"])
    dependency = "none"
    if not source_published:
        dependency = "waiting_for_source"
    elif fit == "needs_research" or not evidence:
        dependency = "needs_evidence"
    elif platform.requires_account:
        dependency = "needs_account"
    raw_dependency = str(item.get("dependency") or "")
    if raw_dependency in dist.DEPENDENCIES:
        dependency = raw_dependency

    article_id, topic_id = _source_ids(material["article"], material["topic"])
    link = _base_link(
        item=item,
        material=material,
        published_url=material["url"] if source_published else "",
        anchor_fallback=material["keyword"] or material["title"],
    )
    fingerprint = dist.fingerprint(
        project=str(campaign.get("project") or ""),
        source_article=article_id,
        source_topic=topic_id,
        platform_key=key,
        destination_name=destination_name,
        destination_url=destination_url,
    )
    return {
        "project": str(campaign.get("project") or ""),
        "campaign": str(campaign.get("id") or ""),
        "sourceArticle": article_id,
        "sourceTopic": topic_id,
        "platformKey": key,
        "platform": platform.name,
        "destinationName": destination_name,
        "destinationUrl": destination_url,
        "status": "suggested",
        "fit": fit,
        "benefit": benefit,
        "dependency": dependency,
        "provisional": bool(provisional),
        "audience": str(item.get("audience") or "").strip()[:2000],
        "format": str(item.get("format") or item.get("contribution_format") or "").strip()[:500]
        or (platform.formats[0] if platform.formats else ""),
        "headline": str(item.get("headline") or item.get("title") or "").strip()[:500],
        "opening": str(item.get("opening") or item.get("introduction") or "").strip()[:8000],
        "whyFit": str(item.get("why_fit") or item.get("why") or "").strip()[:8000],
        "requirements": str(item.get("requirements") or platform.requirements).strip()[:8000],
        "linkPolicy": str(item.get("link_policy") or platform.link_policy).strip()[:8000],
        "nextAction": str(item.get("next_action") or "").strip()[:500],
        "evidence": evidence,
        "lastCheckedAt": _today() if evidence else "",
        "link": link,
        "claims": _clean_claims(item.get("claims_to_check") or item.get("claims")),
        "fingerprint": fingerprint,
        "createdBy": "",
    }


def _deterministic_rows(
    *,
    candidates: list[dict[str, Any]],
    material: dict[str, Any],
    campaign: dict[str, Any],
    reason: str,
) -> list[dict[str, Any]]:
    """Honest fallback when no LLM is available: platform-level suggestions only."""
    rows: list[dict[str, Any]] = []
    for candidate in candidates[:4]:
        platform = dist.platform_for(candidate["key"])
        if platform is None:
            continue
        specific = platform.needs_specific_destination
        rows.append(
            {
                "platform_key": platform.key,
                "destination_name": (
                    "Choose a specific community or publication" if specific else platform.name
                ),
                "destination_url": "",
                "audience": "",
                "format": platform.formats[0] if platform.formats else "",
                "headline": "",
                "opening": "",
                "why_fit": "",
                "next_action": (
                    f"Research a specific {platform.name} destination and its current rules."
                    if specific
                    else f"Prepare a {platform.formats[0].lower() if platform.formats else 'contribution'}."
                ),
                "benefit": platform.benefits[0] if platform.benefits else "referral_traffic",
                "fit": "needs_research",
                "requirements": platform.requirements,
                "link_policy": platform.link_policy,
                "evidence": [],
                "claims": [],
            }
        )
    return rows


async def discover_opportunities(
    ctx: Any, *, campaign: dict[str, Any], force: bool = False
) -> dict[str, Any]:
    project_id = str(campaign.get("project") or "")
    if not project_id or project_id != str(ctx.project_id):
        raise PermanentError("distribution campaign does not belong to this project")

    material = source_material(ctx.pb, campaign)
    if not (material["title"] or material["keyword"] or strip_html(material["content"]).strip()):
        DistributionCampaignRepo(ctx.pb).update(
            campaign["id"],
            {
                "recommendation": {
                    "kind": "no_opportunity",
                    "message": "This source has no usable material to build a contribution from.",
                },
                "lastRunAt": _today(),
            },
        )
        return {"created": 0, "skipped": 0, "reason": "empty_source"}

    candidates = dist.candidates_for_source(
        title=material["title"],
        keyword=material["keyword"],
        content=strip_html(material["content"])[:4000],
    )
    candidates_by_key = {row["key"]: row for row in candidates}
    evidence, research_ok, research_source = await _research_evidence(ctx, material)
    provisional = not research_ok

    repo = DistributionOpportunityRepo(ctx.pb)
    processed: set[str] = set()
    created = skipped = 0
    source_note = research_source
    errors: list[str] = []

    service = PromptService(ctx.pb)
    system_template = ctx.config.prompt("distribution_system")
    user_template = ctx.config.prompt("distribution_user")
    role = ctx.config.role_llm("meta")
    try:
        llm = ctx.providers.llm_for("meta")
    except Exception:
        llm = None

    rows: list[dict[str, Any]] = []
    llm_ok = False
    if llm is not None:
        params = GenerationParams(
            temperature=float(role.get("temperature") or 0.3),
            max_tokens=int(role.get("max_tokens") or 4096),
            timeout=float(role.get("timeout") or 120.0),
        )
        try:
            context = service.build_context(
                ctx.config,
                article=material["article"],
                topic=material["topic"],
                extra={
                    "distribution_source": json.dumps(
                        _material_summary(material), ensure_ascii=False
                    ),
                    "distribution_catalog": json.dumps(candidates, ensure_ascii=False),
                    "distribution_evidence": json.dumps(evidence, ensure_ascii=False),
                    "distribution_goal": campaign.get("goal") or "",
                    "source_url": material["url"],
                },
            )
            system = service.render(system_template, context) if system_template else ""
            user = (
                service.render(user_template, context)
                if user_template
                else json.dumps({"source": _material_summary(material)}, ensure_ascii=False)
            )
            result = await llm.generate(system=system or None, user=user, params=params)
            data = extract_json(result.text)
            raw = data.get("opportunities") if isinstance(data, dict) else None
            if not isinstance(raw, list):
                raise ValueError("distribution response contained no opportunities list")
            rows = [item for item in raw if isinstance(item, dict)]
            llm_ok = True
            source_note = "llm+serp" if research_ok else "llm"
        except Exception as exc:
            errors.append(str(exc)[:200])
            ctx.warning(
                "distribution generation failed; using the catalog fallback",
                {"error": str(exc)[:200]},
            )
            rows = []

    if not llm_ok:
        rows = _deterministic_rows(
            candidates=candidates,
            material=material,
            campaign=campaign,
            reason=errors[-1] if errors else "AI writer unavailable",
        )
        source_note = "catalog"
        provisional = True

    for item in rows:
        row = _opportunity_row(
            item,
            candidates=candidates_by_key,
            material=material,
            campaign=campaign,
            research_ok=research_ok,
            provisional=provisional,
            default_evidence=evidence,
        )
        if row is None:
            skipped += 1
            continue
        if row["fingerprint"] in processed:
            skipped += 1
            continue
        if repo.by_fingerprint(project_id, row["fingerprint"]):
            skipped += 1
            continue
        try:
            repo.create_opportunity(row)
        except ClientResponseError as exc:
            if exc.status in (400, 409):
                skipped += 1
                continue
            raise
        processed.add(row["fingerprint"])
        created += 1

    recommendation: dict[str, Any]
    if created == 0:
        recommendation = {
            "kind": "no_opportunity",
            "message": (
                "No new worthwhile opportunity turned up — anything suitable is already in "
                "the queue or was dismissed/published earlier."
            ),
        }
    else:
        recommendation = {
            "kind": "ok",
            "message": (
                "Provisional matches only: connect a SERP research source to confirm current "
                "discussions and rules."
                if provisional
                else "Opportunities matched against live research evidence."
            ),
            "provisional": provisional,
            "source": source_note,
        }

    DistributionCampaignRepo(ctx.pb).update(
        campaign["id"],
        {
            "recommendation": recommendation,
            "summary": {
                "found": len(rows),
                "created": created,
                "skipped": skipped,
                "researchSource": source_note,
                "provisional": provisional,
                "errors": errors[-3:],
            },
            "lastRunAt": _today(),
            "status": "active",
        },
    )
    phrase = "opportunity" if created == 1 else "opportunities"
    ctx.info(f"distribution discovery finished: {created} new {phrase}")

    updated = DistributionCampaignRepo(ctx.pb).get(campaign["id"]) or campaign
    return {
        "campaignId": campaign["id"],
        "created": created,
        "skipped": skipped,
        "provisional": provisional,
        "researchSource": source_note,
        "recommendation": updated.get("recommendation") or recommendation,
    }


# --------------------------------------------------------------------------- #
# Writing packages
# --------------------------------------------------------------------------- #
def _draft_link(
    item: dict[str, Any], *, material: dict[str, Any], fallback_link: dict[str, Any]
) -> dict[str, Any]:
    raw: dict[str, Any] = dict(item.get("link") or {})
    include = raw.get("include", item.get("link_include", fallback_link.get("include", True)))
    anchor = str(
        raw.get("anchor") or item.get("link_anchor") or fallback_link.get("anchor") or ""
    ).strip()[:500]
    published = bool(material["published"]) and bool(material["url"])
    return {
        "include": bool(include),
        "anchor": anchor,
        "placement": str(
            raw.get("placement")
            or item.get("link_placement")
            or fallback_link.get("placement")
            or ""
        ).strip()[:2000],
        "reason": str(
            raw.get("reason") or item.get("link_reason") or fallback_link.get("reason") or ""
        ).strip()[:2000],
        "fallback": str(
            raw.get("fallback")
            or item.get("link_fallback")
            or fallback_link.get("fallback")
            or "Publish the contribution without a link."
        ).strip()[:2000],
        "targetArticleId": str(material["article"].get("id") or ""),
        "targetTopicId": str(material["topic"].get("id") or ""),
        "url": material["url"] if (include and published) else "",
        "resolved": bool(include and published and material["url"]),
        "pending": bool(include and not (published and material["url"])),
    }


def _draft_instructions(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip()[:8000]
    if isinstance(raw, list):
        lines = [f"- {str(item).strip()}" for item in raw if str(item).strip()]
        return "\n".join(lines)[:8000]
    return ""


async def generate_draft(
    ctx: Any,
    *,
    opportunity: dict[str, Any],
    regenerate: bool = False,
    expected_version: int | None = None,
) -> dict[str, Any]:
    campaign = DistributionCampaignRepo(ctx.pb).get(opportunity.get("campaign") or "") or {}
    if not campaign or campaign.get("project") != ctx.project_id:
        raise PermanentError("distribution opportunity does not belong to this project")

    current_version = int(opportunity.get("draftVersion") or 0)
    if regenerate and expected_version is not None and current_version != int(expected_version):
        return {"opportunityId": opportunity["id"], "skipped": True, "reason": "version_changed"}
    if opportunity.get("draftBody") and not regenerate:
        return {"opportunityId": opportunity["id"], "skipped": True, "reason": "draft_exists"}

    material = source_material(ctx.pb, campaign)
    if not (material["title"] or material["keyword"] or strip_html(material["content"]).strip()):
        raise PermanentError("this opportunity has no source material to write from")

    service = PromptService(ctx.pb)
    system_template = ctx.config.prompt("distribution_draft_system")
    user_template = ctx.config.prompt("distribution_draft_user")
    role = ctx.config.role_llm("section")
    try:
        llm = ctx.providers.llm_for("section")
    except Exception as exc:
        raise PermanentError(f"no writing model is configured: {exc}") from exc

    fallback_link = opportunity.get("link") or {}
    context = service.build_context(
        ctx.config,
        article=material["article"],
        topic=material["topic"],
        extra={
            "distribution_source": json.dumps(_material_summary(material), ensure_ascii=False),
            "distribution_opportunity": json.dumps(
                {
                    "platform": opportunity.get("platform"),
                    "destination": opportunity.get("destinationName"),
                    "destination_url": opportunity.get("destinationUrl"),
                    "audience": opportunity.get("audience"),
                    "format": opportunity.get("format"),
                    "headline": opportunity.get("headline"),
                    "opening": opportunity.get("opening"),
                    "why_fit": opportunity.get("whyFit"),
                    "requirements": opportunity.get("requirements"),
                    "link_policy": opportunity.get("linkPolicy"),
                    "next_action": opportunity.get("nextAction"),
                    "provisional": bool(opportunity.get("provisional")),
                },
                ensure_ascii=False,
            ),
            "distribution_link_policy": opportunity.get("linkPolicy") or "",
            "source_url": material["url"],
            "draft_link_destination": material["url"] if material["published"] else "",
        },
    )
    system = service.render(system_template, context) if system_template else ""
    user = (
        service.render(user_template, context)
        if user_template
        else json.dumps({"opportunity": opportunity.get("headline")}, ensure_ascii=False)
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
    headline = str(data.get("headline") or opportunity.get("headline") or "").strip()[:500]
    link = _draft_link(data, material=material, fallback_link=fallback_link)

    # A published source gets its real URL; an unpublished one gets the token,
    # never an invented future URL. "Include a link" means the reader gets the
    # anchor text even when the fallback is used.
    if link["include"] and link["url"]:
        snippet = dist.link_snippet(link)
        if snippet and link["url"] not in body and dist.LINK_PLACEHOLDER not in body:
            body = f"{body.rstrip()}\n\n{snippet}"
    elif link["include"] and dist.LINK_PLACEHOLDER not in body:
        body = f"{body.rstrip()}\n\n{dist.LINK_PLACEHOLDER}"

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
        history = history[-DRAFTS_PER_OPPORTUNITY:]

    new_version = current_version + 1
    changes: dict[str, Any] = {
        "draftHeadline": headline,
        "draftBody": body[:100_000],
        "draftVersion": new_version,
        "draftEdited": False,
        "draftHistory": history,
        "link": link,
        "claims": _clean_claims(data.get("claims")),
        "instructions": _draft_instructions(data.get("instructions")),
        "draftGeneratedAt": _today(),
        "sourceStale": False,
    }
    if opportunity.get("status") not in {"published", "dismissed"}:
        changes["status"] = "preparing"
    repo = DistributionOpportunityRepo(ctx.pb)
    repo.update(opportunity["id"], changes)
    ctx.info(f"distribution draft v{new_version} ready for {opportunity.get('platform')}")
    return {
        "opportunityId": opportunity["id"],
        "version": new_version,
        "headline": headline,
        "linkResolved": bool(link["resolved"]),
    }


def save_draft(pb: Any, opportunity: dict[str, Any], *, headline: str, body: str) -> dict[str, Any]:
    """Persist the user's edits. Version stays the same until regeneration."""
    repo = DistributionOpportunityRepo(pb)
    changes: dict[str, Any] = {
        "draftHeadline": (headline or "").strip()[:500],
        "draftBody": (body or "")[:100_000],
        "draftEdited": True,
        "sourceStale": False,
    }
    if not opportunity.get("draftVersion"):
        changes["draftVersion"] = 1
    return repo.update(opportunity["id"], changes)


def mark_ready(pb: Any, opportunity: dict[str, Any]) -> dict[str, Any]:
    if not (opportunity.get("draftBody") or "").strip():
        raise ValueError("Generate or write a draft before marking it ready.")
    return DistributionOpportunityRepo(pb).update(
        opportunity["id"], {"status": "ready", "sourceStale": False}
    )


def dismiss(pb: Any, opportunity: dict[str, Any], reason: str = "") -> dict[str, Any]:
    return DistributionOpportunityRepo(pb).update(
        opportunity["id"],
        {"status": "dismissed", "dismissedReason": (reason or "").strip()[:2000]},
    )


def set_dependency(pb: Any, opportunity: dict[str, Any], dependency: str) -> dict[str, Any]:
    if dependency not in dist.DEPENDENCIES:
        raise ValueError("Unknown dependency.")
    changes: dict[str, Any] = {"dependency": dependency}
    if dependency == "none":
        changes["nextAction"] = opportunity.get("nextAction") or ""
    return DistributionOpportunityRepo(pb).update(opportunity["id"], changes)


def set_due_date(pb: Any, opportunity: dict[str, Any], value: str) -> dict[str, Any]:
    text = (value or "").strip()
    if not text:
        return DistributionOpportunityRepo(pb).update(opportunity["id"], {"dueDate": ""})
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("Due date must be a date like 2026-12-03.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return DistributionOpportunityRepo(pb).update(opportunity["id"], {"dueDate": pb_dt(parsed)})


def _publication_date(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return pb_dt(now_utc())
    try:
        parsed = dt.datetime.fromisoformat(text)
    except ValueError as exc:
        raise ValueError("Publication date must be a date like 2026-12-03.") from exc
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.UTC)
    return pb_dt(parsed)


def record_publication(
    pb: Any,
    opportunity: dict[str, Any],
    *,
    url: str,
    notes: str = "",
    published_at: str = "",
) -> dict[str, Any]:
    destination = dist.normalize_url(url)
    if not destination:
        raise ValueError("Enter the public URL of the published contribution (http/https).")
    return DistributionOpportunityRepo(pb).update(
        opportunity["id"],
        {
            "status": "published",
            "publishState": "published",
            "publishedUrl": destination,
            "publicationNotes": (notes or "").strip()[:8000],
            "publishedAt": _publication_date(published_at),
            "dependency": "none",
        },
    )


# --------------------------------------------------------------------------- #
# Publication hooks
# --------------------------------------------------------------------------- #
def resolve_source_links(pb: Any, *, article: dict[str, Any]) -> int:
    """Point pending link recommendations at the article's real live URL."""
    url = dist.normalize_url(article.get("wordpressUrl") or "")
    if not url:
        return 0
    project_id = str(article.get("project") or "")
    article_id = str(article.get("id") or "")
    if not project_id or not article_id:
        return 0
    repo = DistributionOpportunityRepo(pb)
    rows = repo.for_source(
        project_id,
        article_id=article_id,
        statuses=("suggested", "preparing", "ready"),
    )
    updated = 0
    for opportunity in rows:
        link = dict(opportunity.get("link") or {})
        if not link or not link.get("include"):
            continue
        if link.get("url") == url and link.get("resolved"):
            continue
        link.update(
            {
                "url": url,
                "resolved": True,
                "pending": False,
                "targetArticleId": article_id,
            }
        )
        changes: dict[str, Any] = {"link": link}
        if opportunity.get("dependency") == "waiting_for_source":
            changes["dependency"] = "none"
        repo.update(opportunity["id"], changes)
        updated += 1
    return updated


def mark_source_changed(pb: Any, *, article_id: str, project_id: str) -> int:
    """Flag drafts whose source materially changed; never silently rewrite them."""
    repo = DistributionOpportunityRepo(pb)
    rows = repo.for_source(
        project_id,
        article_id=article_id,
        statuses=("preparing", "ready"),
    )
    updated = 0
    for opportunity in rows:
        if opportunity.get("draftBody"):
            repo.update(opportunity["id"], {"sourceStale": True})
            updated += 1
    return updated


def distribution_settings(pb: Any, project_id: str) -> dict[str, Any]:
    settings = ProjectSettingsRepo(pb).get_for_project(project_id)
    value = settings.get("distribution") or {}
    return {
        "autoRecommendOnPublish": bool(value.get("autoRecommendOnPublish")),
        "dailyCostCapUsd": float(value.get("dailyCostCapUsd") or 0),
    }


def save_distribution_settings(pb: Any, project_id: str, data: dict[str, Any]) -> None:
    current = distribution_settings(pb, project_id)
    current.update(data)
    ProjectSettingsRepo(pb).upsert(project_id, {"distribution": current})


def sync_article(ctx: Any, *, article_id: str, event: str = "publish") -> dict[str, Any]:
    """Worker hook after a live publish/update. Never delays or fails a publish."""
    article = ArticleRepo(ctx.pb).get(article_id) or {}
    if not article or article.get("project") != ctx.project_id:
        raise PermanentError("article not found for this project")
    resolved = resolve_source_links(ctx.pb, article=article)
    stale = 0
    if event == "update":
        stale = mark_source_changed(ctx.pb, article_id=article_id, project_id=ctx.project_id)
    auto_started = False
    if event == "publish":
        settings = distribution_settings(ctx.pb, ctx.project_id)
        campaigns = DistributionCampaignRepo(ctx.pb).for_source(
            ctx.project_id, article_id=article_id
        )
        if settings["autoRecommendOnPublish"] and not campaigns:
            try:
                start_campaign(
                    ctx.pb,
                    project_id=ctx.project_id,
                    source_type="article",
                    source_article_id=article_id,
                )
                auto_started = True
            except Exception as exc:
                ctx.warning(f"could not start a distribution campaign: {exc}")
    return {
        "articleId": article_id,
        "event": event,
        "linksResolved": resolved,
        "draftsFlagged": stale,
        "campaignStarted": auto_started,
    }


# --------------------------------------------------------------------------- #
# Job handlers
# --------------------------------------------------------------------------- #
def _register() -> None:
    from app.jobs.handlers import register_job

    @register_job("find_distribution_opportunities")
    async def handle_find_opportunities(ctx: Any) -> dict[str, Any]:
        payload = ctx.payload()
        campaign_id = str(payload.get("campaignId") or "")
        if not campaign_id:
            raise PermanentError("find_distribution_opportunities requires a campaignId")
        campaign = DistributionCampaignRepo(ctx.pb).get(campaign_id)
        if campaign is None:
            raise PermanentError("distribution campaign not found")
        return await discover_opportunities(
            ctx, campaign=campaign, force=bool(payload.get("force"))
        )

    @register_job("generate_distribution_draft")
    async def handle_generate_draft(ctx: Any) -> dict[str, Any]:
        payload = ctx.payload()
        opportunity_id = str(payload.get("opportunityId") or "")
        if not opportunity_id:
            raise PermanentError("generate_distribution_draft requires an opportunityId")
        opportunity = DistributionOpportunityRepo(ctx.pb).get(opportunity_id)
        if opportunity is None:
            raise PermanentError("distribution opportunity not found")
        campaign = DistributionCampaignRepo(ctx.pb).get(str(opportunity.get("campaign") or ""))
        expected = payload.get("expectedVersion")
        if campaign and campaign.get("scopeType"):
            from app.services import parasite

            return await parasite.generate_piece(
                ctx,
                opportunity=opportunity,
                regenerate=bool(payload.get("regenerate")),
                expected_version=int(expected) if expected is not None else None,
            )
        return await generate_draft(
            ctx,
            opportunity=opportunity,
            regenerate=bool(payload.get("regenerate")),
            expected_version=int(expected) if expected is not None else None,
        )

    @register_job("distribution_sync")
    async def handle_distribution_sync(ctx: Any) -> dict[str, Any]:
        payload = ctx.payload()
        article_id = str(payload.get("articleId") or "")
        if not article_id:
            raise PermanentError("distribution_sync requires an articleId")
        return sync_article(
            ctx, article_id=article_id, event=str(payload.get("event") or "publish")
        )


_register()
