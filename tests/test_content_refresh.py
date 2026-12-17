"""Content refresh: proposal, guards, apply, publish, read-back verification."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest

from app.jobs.context import JobContext, ProviderStack
from app.repositories.articles import ArticleRepo
from app.repositories.jobs import JobEventRepo, JobRepo
from app.repositories.search_console import OpportunityRepo
from app.services.content_refresh import handle_content_refresh
from app.services.publishing_service import handle_publish_article
from app.services.settings import ProjectConfig
from tests.fake_providers import FakeLLM, FakeRegistry
from tests.fakes import FakePocketBase, default_unique_fields
from tests.helpers import make_article, make_project, make_topic

BEFORE_BODY = (
    "<h1>Running shoes</h1><p>Running shoes for the road, chosen with care.</p>"
    "<h2>Introduction</h2><p>This introduction explains the basics of running shoes.</p>"
    "<h2>Body</h2><p>Old body text with enough words to stay stable for the guard.</p>"
)
AFTER_BODY = "<p>New body text with enough words to stay stable for the guard.</p>"
PROPOSAL = {
    "title": "",
    "metaDescription": "",
    "sections": [{"key": "body", "heading": "Body", "html": AFTER_BODY}],
    "notes": "The query evidence points at the body section.",
}


def _ctx(pb: FakePocketBase, registry: FakeRegistry, job: dict[str, Any]) -> JobContext:
    config = ProjectConfig.load(pb, job["project"])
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


def _setup() -> tuple[FakePocketBase, dict[str, Any], dict[str, Any], dict[str, Any]]:
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    topic = make_topic(
        pb, project["id"], title="Running shoes", keyword="running shoes", status="published"
    )
    article = make_article(
        pb,
        project["id"],
        status="published",
        final_html=BEFORE_BODY,
        wp_id=102,
        topic_id=topic["id"],
    )
    pb.collection("articles").update(
        article["id"],
        {
            "wordpressUrl": "https://site.test/running",
            "outline": {
                "title": "Running shoes",
                "slug": "running",
                "sections": [
                    {"key": "intro", "heading": "Introduction", "content_brief": "b"},
                    {"key": "body", "heading": "Body", "content_brief": "b"},
                ],
            },
        },
    )
    opportunity = OpportunityRepo(pb).create(
        {
            "project": project["id"],
            "article": article["id"],
            "kind": "query_mismatch",
            "severity": "medium",
            "evidence": {
                "query": "trail running shoes",
                "queryImpressions": 90,
                "period": {"start": "2026-11-01", "end": "2026-11-28"},
            },
            "status": "approved",
            "periodStart": "2026-11-01",
            "periodEnd": "2026-11-28",
            "proposedChange": {"action": "new_section", "query": "trail running shoes"},
        }
    )
    return pb, project, article, opportunity


def _job(pb, project_id, article_id, opportunity_id, *, apply=False) -> dict[str, Any]:
    return JobRepo(pb).create(
        project=project_id,
        type="content_refresh",
        payload={
            "articleId": article_id,
            "opportunityId": opportunity_id,
            "apply": apply,
        },
        idempotency_key=f"refresh:test:{article_id}:{opportunity_id}:{apply}",
    )


def test_proposal_changes_nothing_until_it_is_applied():
    pb, project, article, opportunity = _setup()
    registry = FakeRegistry()
    registry.llm = FakeLLM([json.dumps(PROPOSAL)])

    result = asyncio.run(
        handle_content_refresh(
            _ctx(pb, registry, _job(pb, project["id"], article["id"], opportunity["id"]))
        )
    )
    assert result["proposalReady"] is True
    fresh = ArticleRepo(pb).get(article["id"])
    assert fresh["finalHtml"] == BEFORE_BODY  # byte-for-byte untouched
    stored = OpportunityRepo(pb).get(opportunity["id"])["proposedChange"]["proposal"]
    assert stored["beforeHash"]
    assert len(stored["sections"]) == 1


def test_apply_splices_only_the_named_section_and_verifies_the_live_copy():
    pb, project, article, opportunity = _setup()
    registry = FakeRegistry()
    registry.llm = FakeLLM([json.dumps(PROPOSAL)])
    asyncio.run(
        handle_content_refresh(
            _ctx(pb, registry, _job(pb, project["id"], article["id"], opportunity["id"]))
        )
    )

    applied = asyncio.run(
        handle_content_refresh(
            _ctx(
                pb,
                registry,
                _job(pb, project["id"], article["id"], opportunity["id"], apply=True),
            )
        )
    )
    assert applied["applied"] is True
    fresh = ArticleRepo(pb).get(article["id"])
    assert "New body text" in fresh["finalHtml"]
    assert "This introduction explains" in fresh["finalHtml"]  # untouched section survives
    assert fresh["slug"] == article["slug"]
    assert fresh["title"] == article["title"]

    publish_job = JobRepo(pb).get(applied["publishJob"])
    asyncio.run(handle_publish_article(_ctx(pb, registry, publish_job)))

    done = OpportunityRepo(pb).get(opportunity["id"])
    assert done["status"] == "done"
    assert done["proposedChange"]["verification"]["verified"] is True
    post = next(p for p in registry.publisher.posts if p.id == 102)
    assert "New body text" in post.content_html


def test_a_proposal_that_adds_external_links_is_rejected_without_changing_the_article():
    pb, project, article, opportunity = _setup()
    bad = dict(PROPOSAL)
    bad["sections"] = [
        {
            "key": "body",
            "heading": "Body",
            "html": AFTER_BODY + '<p><a href="https://spam.test/x">spam</a></p>',
        }
    ]
    registry = FakeRegistry()
    registry.llm = FakeLLM([json.dumps(bad)])
    asyncio.run(
        handle_content_refresh(
            _ctx(pb, registry, _job(pb, project["id"], article["id"], opportunity["id"]))
        )
    )
    with pytest.raises(ValueError, match="external links"):
        asyncio.run(
            handle_content_refresh(
                _ctx(
                    pb,
                    registry,
                    _job(pb, project["id"], article["id"], opportunity["id"], apply=True),
                )
            )
        )
    assert ArticleRepo(pb).get(article["id"])["finalHtml"] == BEFORE_BODY


def test_a_proposal_that_changes_the_length_too_much_is_rejected():
    pb, project, article, opportunity = _setup()
    huge = dict(PROPOSAL)
    huge["sections"] = [
        {
            "key": "body",
            "heading": "Body",
            "html": AFTER_BODY + "<p>" + " ".join(["more"] * 200) + "</p>",
        }
    ]
    registry = FakeRegistry()
    registry.llm = FakeLLM([json.dumps(huge)])
    asyncio.run(
        handle_content_refresh(
            _ctx(pb, registry, _job(pb, project["id"], article["id"], opportunity["id"]))
        )
    )
    with pytest.raises(ValueError, match="word count"):
        asyncio.run(
            handle_content_refresh(
                _ctx(
                    pb,
                    registry,
                    _job(pb, project["id"], article["id"], opportunity["id"], apply=True),
                )
            )
        )
