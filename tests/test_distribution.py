"""Distribution workspace: campaigns, discovery, drafts and link resolution.

Everything runs on the in-memory fake PocketBase and fake providers.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app.domain import distribution as dist
from app.jobs.context import JobContext, ProviderStack
from app.providers.base import PermanentError
from app.repositories.distribution import (
    DistributionCampaignRepo,
    DistributionOpportunityRepo,
)
from app.repositories.jobs import JobEventRepo, JobRepo
from app.services import distribution as service
from app.services.settings import ProjectConfig
from tests.fake_providers import FakeLLM, FakeRegistry
from tests.helpers import (
    make_article,
    make_pb,
    make_project,
    make_req,
    make_req_plain,
    make_topic,
    make_user,
)

SOURCE_HTML = (
    "<h2>Introduction</h2><p>"
    + " ".join(f"word{i}" for i in range(300))
    + "</p><h2>Setup</h2><p>"
    + " ".join(f"detail{i}" for i in range(300))
    + "</p>"
)


def make_ctx(pb: Any, registry: FakeRegistry, project_id: str) -> JobContext:
    job = JobRepo(pb).create(
        project=project_id,
        type="find_distribution_opportunities",
        payload={},
        idempotency_key=f"test:{project_id}:{id(pb)}",
    )
    config = ProjectConfig.load(pb, project_id)
    return JobContext(
        pb=pb,
        job=job,
        config=config,
        providers=ProviderStack(registry=registry, config=config),
        registry=registry,
        events=JobEventRepo(pb),
        set_progress=lambda *a, **k: None,
        request_cancel=lambda jid: False,
    )


def _published_project(pb: Any | None = None) -> tuple[Any, dict[str, Any], dict[str, Any]]:
    pb = pb or make_pb()
    project = make_project(pb)
    topic = make_topic(pb, project["id"], title="Automate SEO", keyword="seo automation")
    article = make_article(
        pb,
        project["id"],
        status="published",
        final_html=SOURCE_HTML,
        wp_id=101,
        topic_id=topic["id"],
    )
    pb.collection("articles").update(article["id"], {"wordCount": 1200})
    return pb, project, pb.collection("articles").get_one(article["id"])


def _campaign(pb: Any, project: dict[str, Any], article: dict[str, Any]) -> dict[str, Any]:
    campaign, _ = service.start_campaign(
        pb,
        project_id=project["id"],
        source_type="article",
        source_article_id=article["id"],
    )
    return campaign


# ---------------------------------------------------------------------------
# Domain
# ---------------------------------------------------------------------------
def test_placeholder_renders_anchor_text_until_link_resolves():
    body = "Read the guide: [[LINK]] — it covers the setup."
    pending = dist.render_draft_text(
        body, {"include": True, "anchor": "the full guide", "url": "", "resolved": False}
    )
    assert "[[LINK]]" not in pending
    assert "the full guide" in pending
    assert "http" not in pending

    resolved = dist.render_draft_text(
        body,
        {"include": True, "anchor": "the full guide", "url": "https://s.test/x", "resolved": True},
    )
    assert "[the full guide](https://s.test/x)" in resolved


def test_render_omits_link_when_destination_forbids_it():
    text = dist.render_draft_text(
        "Answer [[LINK]] here.",
        {"include": False, "anchor": "the guide", "url": "https://s.test/x"},
    )
    assert text == "Answer the guide here."


def test_candidates_only_contain_catalog_platforms():
    candidates = dist.candidates_for_source(
        title="A Python FastAPI tutorial", keyword="fastapi tutorial"
    )
    keys = {row["key"] for row in candidates}
    assert {"devto", "hackernews"} & keys
    for row in candidates:
        assert row["key"] in dist.PLATFORM_BY_KEY
        assert row["link_policy"]


def test_fingerprint_is_stable_and_destination_specific():
    one = dist.fingerprint(
        project="p", source_article="a", platform_key="reddit", destination_name="r/Python"
    )
    two = dist.fingerprint(
        project="p", source_article="a", platform_key="reddit", destination_name="r/Python"
    )
    other = dist.fingerprint(
        project="p", source_article="a", platform_key="reddit", destination_name="r/FastAPI"
    )
    assert one == two
    assert one != other


# ---------------------------------------------------------------------------
# Campaign start
# ---------------------------------------------------------------------------
def test_project_recommendation_picks_a_published_article_and_queues_a_job():
    pb, project, article = _published_project()
    campaign, created = service.start_campaign(pb, project_id=project["id"], source_type="project")
    assert created is True
    assert campaign["sourceArticle"] == article["id"]
    assert campaign["status"] == "active"
    assert campaign["recommendation"]["kind"] == "ok"
    jobs = pb.collection("jobs").get_full_list()
    assert any(job["type"] == "find_distribution_opportunities" for job in jobs)


def test_project_recommendation_refuses_a_thin_article():
    pb = make_pb()
    project = make_project(pb)
    topic = make_topic(pb, project["id"], status="published")
    article = make_article(
        pb,
        project["id"],
        status="published",
        final_html=SOURCE_HTML,
        wp_id=5,
        topic_id=topic["id"],
    )
    pb.collection("articles").update(article["id"], {"wordCount": 120})
    campaign, created = service.start_campaign(pb, project_id=project["id"], source_type="project")
    assert created is True
    assert campaign["recommendation"]["kind"] == "improve_first"
    assert campaign["status"] == "completed"


def test_starting_the_same_article_twice_reuses_the_open_campaign():
    pb, project, article = _published_project()
    first = _campaign(pb, project, article)
    second, created = service.start_campaign(
        pb,
        project_id=project["id"],
        source_type="article",
        source_article_id=article["id"],
    )
    assert created is False
    assert second["id"] == first["id"]


def test_mutation_routes_require_htmx_and_project_access():
    from app.api.distribution import distribution_start
    from tests.helpers import hx_events

    pb, project, article = _published_project()
    user = make_user()
    pb.collection("project_members").create(
        {"project": project["id"], "user": user["id"], "role": "owner"}
    )
    response = distribution_start(
        make_req_plain(pb, user, project["id"]),
        project["id"],
        source_type="article",
        article_id=article["id"],
        topic_id="",
        goal="",
    )
    assert hx_events(response)["show-toast"]["type"] == "error"
    assert DistributionCampaignRepo(pb).list_for_project(project["id"]) == []

    other = make_project(pb, slug="proj-b", name="B")
    response = distribution_start(
        make_req(pb, user, other["id"]),
        other["id"],
        source_type="article",
        article_id=article["id"],
        topic_id="",
        goal="",
    )
    assert hx_events(response)["show-toast"]["type"] == "error"
    assert DistributionCampaignRepo(pb).list_for_project(other["id"]) == []


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------
def _llm_rows() -> str:
    return json.dumps(
        {
            "opportunities": [
                {
                    "platform_key": "devto",
                    "destination_name": "DEV Community",
                    "audience": "developers automating SEO",
                    "format": "Technical tutorial",
                    "headline": "A practical SEO automation setup",
                    "opening": "A short, working setup.",
                    "why_fit": "The source has real implementation detail.",
                    "next_action": "Publish the walkthrough.",
                    "benefit": "referral_traffic",
                    "fit": "strong",
                    "link_include": True,
                    "link_anchor": "the full setup guide",
                },
                {
                    "platform_key": "myspace",
                    "destination_name": "Myspace",
                    "fit": "strong",
                },
            ]
        }
    )


def test_discovery_ignores_platforms_outside_the_catalog_and_dedupes():
    pb, project, article = _published_project()
    campaign = _campaign(pb, project, article)
    registry = FakeRegistry()
    registry.llm = FakeLLM([_llm_rows()])
    ctx = make_ctx(pb, registry, project["id"])

    result = asyncio.run(service.discover_opportunities(ctx, campaign=campaign))
    assert result["created"] == 1
    assert result["skipped"] == 1
    rows = DistributionOpportunityRepo(pb).list_for_campaign(campaign["id"])
    assert len(rows) == 1
    row = rows[0]
    assert row["platformKey"] == "devto"
    # No research source → never claims a strong, verified match.
    assert row["provisional"] is True
    assert row["fit"] == "needs_research"
    assert row["dependency"] == "needs_evidence"
    assert row["link"]["resolved"] is True

    registry.llm = FakeLLM([_llm_rows()])
    ctx = make_ctx(pb, registry, project["id"])
    again = asyncio.run(service.discover_opportunities(ctx, campaign=campaign))
    assert again["created"] == 0


def test_discovery_keeps_an_unpublished_source_link_pending():
    pb = make_pb()
    project = make_project(pb)
    topic = make_topic(pb, project["id"], title="Automate SEO", keyword="seo automation")
    article = make_article(
        pb, project["id"], status="review", final_html=SOURCE_HTML, topic_id=topic["id"]
    )
    campaign = _campaign(pb, project, article)
    registry = FakeRegistry()
    registry.llm = FakeLLM([_llm_rows()])
    ctx = make_ctx(pb, registry, project["id"])
    asyncio.run(service.discover_opportunities(ctx, campaign=campaign))

    row = DistributionOpportunityRepo(pb).list_for_campaign(campaign["id"])[0]
    assert row["link"]["pending"] is True
    assert row["link"]["url"] == ""
    assert row["dependency"] == "waiting_for_source"


def test_discovery_rejects_a_campaign_from_another_project():
    pb, project, article = _published_project()
    other = make_project(pb, slug="proj-b", name="B")
    campaign = _campaign(pb, project, article)
    ctx = make_ctx(pb, FakeRegistry(), other["id"])
    with pytest.raises(PermanentError):
        asyncio.run(service.discover_opportunities(ctx, campaign=campaign))


def test_an_ai_verdict_of_no_opportunity_is_respected():
    pb, project, article = _published_project()
    campaign = _campaign(pb, project, article)
    registry = FakeRegistry()
    registry.llm = FakeLLM([json.dumps({"opportunities": []})])
    ctx = make_ctx(pb, registry, project["id"])
    result = asyncio.run(service.discover_opportunities(ctx, campaign=campaign))
    assert result["created"] == 0
    assert result["researchSource"] != "catalog"
    assert DistributionOpportunityRepo(pb).list_for_campaign(campaign["id"]) == []


def test_a_broken_research_source_degrades_to_provisional():
    class BrokenSERP:
        provider_name = "broken"
        available = True

        async def search(self, **kwargs: Any) -> Any:
            raise RuntimeError("serp is down")

    pb, project, article = _published_project()
    campaign = _campaign(pb, project, article)
    registry = FakeRegistry()
    registry.serp = BrokenSERP()  # type: ignore[assignment]
    registry.llm = FakeLLM([_llm_rows()])
    ctx = make_ctx(pb, registry, project["id"])
    result = asyncio.run(service.discover_opportunities(ctx, campaign=campaign))
    assert result["created"] == 1
    assert result["provisional"] is True
    row = DistributionOpportunityRepo(pb).list_for_campaign(campaign["id"])[0]
    assert row["provisional"] is True


# ---------------------------------------------------------------------------
# Drafts
# ---------------------------------------------------------------------------
DRAFT = json.dumps(
    {
        "headline": "Automate SEO without breaking the site",
        "body": "Here is what actually worked.\n\n[[LINK]]",
        "link": {
            "include": True,
            "anchor": "the full setup guide",
            "placement": "after the setup paragraph",
            "reason": "It carries the complete configuration.",
            "fallback": "Publish without the link.",
        },
        "instructions": ["Read the destination rules", "Post as a tutorial"],
        "claims": [{"claim": "setup takes ten minutes", "needs": "a measured timing"}],
    }
)


def _prepared(pb: Any, project: dict[str, Any], article: dict[str, Any]) -> dict[str, Any]:
    campaign = _campaign(pb, project, article)
    registry = FakeRegistry()
    registry.llm = FakeLLM([_llm_rows()])
    ctx = make_ctx(pb, registry, project["id"])
    asyncio.run(service.discover_opportunities(ctx, campaign=campaign))
    return DistributionOpportunityRepo(pb).list_for_campaign(campaign["id"])[0]


def test_unpublished_draft_keeps_the_link_token_and_the_placeholder():
    pb = make_pb()
    project = make_project(pb)
    topic = make_topic(pb, project["id"], title="Automate SEO", keyword="seo automation")
    article = make_article(
        pb, project["id"], status="review", final_html=SOURCE_HTML, topic_id=topic["id"]
    )
    opportunity = _prepared(pb, project, article)
    registry = FakeRegistry()
    registry.llm = FakeLLM([DRAFT])
    ctx = make_ctx(pb, registry, project["id"])
    asyncio.run(service.generate_draft(ctx, opportunity=opportunity))

    saved = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert saved["draftVersion"] == 1
    assert dist.LINK_PLACEHOLDER in saved["draftBody"]
    assert saved["link"]["pending"] is True
    assert saved["status"] == "preparing"


def test_regenerating_keeps_the_previous_draft_in_history():
    pb, project, article = _published_project()
    opportunity = _prepared(pb, project, article)
    registry = FakeRegistry()
    registry.llm = FakeLLM([DRAFT])
    ctx = make_ctx(pb, registry, project["id"])
    asyncio.run(service.generate_draft(ctx, opportunity=opportunity))

    edited = service.save_draft(
        pb,
        DistributionOpportunityRepo(pb).get(opportunity["id"]),
        headline="My edited headline",
        body="My edited body.",
    )
    assert edited["draftEdited"] is True
    assert edited["draftVersion"] == 1

    registry.llm = FakeLLM([DRAFT.replace("actually worked", "actually helped")])
    ctx = make_ctx(pb, registry, project["id"])
    result = asyncio.run(
        service.generate_draft(
            ctx,
            opportunity=DistributionOpportunityRepo(pb).get(opportunity["id"]),
            regenerate=True,
            expected_version=1,
        )
    )
    assert result["version"] == 2
    saved = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert saved["draftVersion"] == 2
    assert len(saved["draftHistory"]) == 1
    assert saved["draftHistory"][0]["body"] == "My edited body."
    assert saved["link"]["resolved"] is True


def test_a_stale_regeneration_request_is_skipped():
    pb, project, article = _published_project()
    opportunity = _prepared(pb, project, article)
    registry = FakeRegistry()
    registry.llm = FakeLLM([DRAFT])
    ctx = make_ctx(pb, registry, project["id"])
    asyncio.run(service.generate_draft(ctx, opportunity=opportunity))
    registry.llm = FakeLLM([DRAFT])
    ctx = make_ctx(pb, registry, project["id"])
    result = asyncio.run(
        service.generate_draft(
            ctx,
            opportunity=DistributionOpportunityRepo(pb).get(opportunity["id"]),
            regenerate=True,
            expected_version=0,
        )
    )
    assert result["skipped"] is True
    assert result["reason"] == "version_changed"


# ---------------------------------------------------------------------------
# Publication hooks
# ---------------------------------------------------------------------------
def test_publishing_resolves_pending_links_and_clears_the_dependency():
    pb = make_pb()
    project = make_project(pb)
    topic = make_topic(pb, project["id"], title="Automate SEO", keyword="seo automation")
    article = make_article(
        pb, project["id"], status="review", final_html=SOURCE_HTML, topic_id=topic["id"]
    )
    opportunity = _prepared(pb, project, article)
    assert opportunity["link"]["pending"] is True

    updated = pb.collection("articles").update(
        article["id"],
        {"status": "published", "wordpressUrl": "https://s.test/automate-seo"},
    )
    count = service.resolve_source_links(pb, article=updated)
    assert count == 1
    saved = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert saved["link"]["url"] == "https://s.test/automate-seo"
    assert saved["link"]["resolved"] is True
    assert saved["dependency"] == "none"
