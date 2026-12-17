"""WordPress publishing provider tests: categories/tags, pagination,
update-instead-of-create, request ids, response status, unpublish, retry."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.jobs.context import JobContext, ProviderStack
from app.providers.base import ProviderError
from app.providers.publish.wordpress import WordPressPublisher
from app.repositories.jobs import JobEventRepo, JobRepo
from app.repositories.projects import DEFAULT_SETTINGS
from app.repositories.publishing_runs import PublishingRunRepo
from app.services.publishing_service import handle_publish_article
from app.services.settings import ProjectConfig
from tests.fake_providers import FakePublisher, FakeRegistry
from tests.fakes import FakePocketBase, default_unique_fields


def transport_for(handler):
    return httpx.MockTransport(handler)


# ---------------------------------------------------------------------------
# Provider: categories / tags / unpublish / status codes
# ---------------------------------------------------------------------------
def test_provider_categories_and_tags_paginated():
    def handler(request: httpx.Request) -> httpx.Response:
        endpoint = request.url.path.rsplit("/", 1)[-1]
        page = int(request.url.params.get("page", 1))
        items = [
            {
                "id": i + (page - 1) * 2,
                "name": f"{endpoint}-{i + (page - 1) * 2}",
                "slug": f"s{i}",
                "count": 1,
            }
            for i in range(2)
        ]
        return httpx.Response(200, json=items)

    pub = WordPressPublisher(
        base_url="https://s.test", username="u", password="p", transport=transport_for(handler)
    )
    categories = asyncio.run(pub.list_categories())
    tags = asyncio.run(pub.list_tags())
    assert len(categories) == 2
    assert categories[0]["name"] == "categories-0"
    assert tags[0]["name"] == "tags-0"
    assert all(isinstance(c, dict) and "id" in c for c in categories)
    asyncio.run(pub.aclose())


def test_provider_unpublish_sets_private():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen["status"] = body.get("status")
        return httpx.Response(
            200, json={"id": 77, "link": "https://s.test/?p=77", "status": body.get("status")}
        )

    pub = WordPressPublisher(
        base_url="https://s.test", username="u", password="p", transport=transport_for(handler)
    )
    result = asyncio.run(pub.unpublish_post(77))
    assert seen["status"] == "private"
    assert result.post_id == 77
    assert result.status_code == 200
    asyncio.run(pub.aclose())


def test_provider_paginated_fetch_stops_at_end():
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        page = int(request.url.params.get("page", 1))
        if page > 2:
            return httpx.Response(400, json={"code": "rest_post_invalid_page_number"})
        return httpx.Response(
            200,
            json=[
                {
                    "id": page,
                    "title": {"rendered": f"p{page}"},
                    "content": {"rendered": "<p>x</p>"},
                    "link": f"https://s.test/{page}",
                    "status": "publish",
                    "modified": "2026-01-01",
                }
            ]
            * 2,
        )

    pub = WordPressPublisher(
        base_url="https://s.test", username="u", password="p", transport=transport_for(handler)
    )
    posts = asyncio.run(pub.list_posts(per_page=2))
    assert len(posts) == 4  # 2 pages × 2
    assert posts[0].id == 1
    asyncio.run(pub.aclose())


# ---------------------------------------------------------------------------
# Publishing service: update-instead-of-create + audit fields
# ---------------------------------------------------------------------------
def make_project(pb: FakePocketBase) -> dict[str, Any]:
    project = pb.collection("projects").create(
        {
            "name": "P",
            "slug": "p1",
            "language": "en",
            "status": "active",
            "timezone": "Asia/Tehran",
        }
    )
    pb.collection("project_settings").create({"project": project["id"], **DEFAULT_SETTINGS})
    return project


def make_ctx(pb: FakePocketBase, registry: FakeRegistry, job: dict[str, Any]) -> JobContext:
    config = ProjectConfig.load(pb, job["project"])
    return JobContext(
        pb=pb,
        job=job,
        config=config,
        providers=ProviderStack(registry=registry, config=config),
        registry=registry,
        events=JobEventRepo(pb),
        set_progress=lambda jid, pct, **kw: None,
        request_cancel=lambda jid: False,
    )


def make_article(
    pb: FakePocketBase, project_id: str, *, wp_id: int | None = None
) -> dict[str, Any]:
    topic = pb.collection("topics").create(
        {"project": project_id, "title": "T", "keyword": "K", "status": "published"}
    )
    article = pb.collection("articles").create(
        {
            "project": project_id,
            "topicId": topic["id"],
            "title": "Title",
            "slug": "onvan",
            "status": "approved",
            "finalHtml": "<h1>Title</h1><p>content</p>",
            "metaDescription": "M",
            "outlineVersion": 1,
        }
    )
    if wp_id:
        pb.collection("articles").update(
            article["id"],
            {
                "wordpressPostId": wp_id,
                "wordpressUrl": f"https://s.test/?p={wp_id}",
                "status": "published",
            },
        )
    return pb.collection("articles").get_one(article["id"])


def run_publish(
    pb: FakePocketBase,
    registry: FakeRegistry,
    article_id: str,
    action: str = "publish",
    key: str = "k",
) -> dict[str, Any]:
    job = JobRepo(pb).create(
        project=article_project(pb, article_id),
        type="publish_article",
        payload={"articleId": article_id, "action": action},
        idempotency_key=key,
        max_attempts=3,
    )
    return asyncio.run(handle_publish_article(make_ctx(pb, registry, job)))


def article_project(pb: FakePocketBase, article_id: str) -> str:
    return pb.collection("articles").get_one(article_id)["project"]


def test_create_when_no_wp_id_then_update_when_exists():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    article = make_article(pb, project["id"])
    registry = FakeRegistry()

    # no stored WP id → CREATE
    result = run_publish(pb, registry, article["id"], key="c1")
    assert result["updated"] is False
    assert len(registry.publisher.created) == 1
    assert len(registry.publisher.updated) == 0
    wp_id = result["postId"]

    # stored WP id → UPDATE, never a duplicate create
    result2 = run_publish(pb, registry, article["id"], action="update", key="u1")
    assert result2["updated"] is True
    assert len(registry.publisher.created) == 1  # still exactly one CREATE
    assert len(registry.publisher.updated) == 1
    assert registry.publisher.updated[0]["post_id"] == wp_id

    # each attempt recorded with request id + response status + attempt number
    runs = PublishingRunRepo(pb).list_for_article(article["id"])
    assert len(runs) == 2
    for run in runs:
        assert run["requestId"]
        assert run["wordpressPostId"] == wp_id
        assert run["responseMetadata"]["responseStatus"] == 200
    attempts = sorted(r["attempt"] for r in runs)
    assert attempts == [1, 2]  # attempt numbers increment across runs


def test_publish_records_failure_in_runs():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    article = make_article(pb, project["id"])
    registry = FakeRegistry()

    async def boom(*args, **kwargs):
        raise ProviderError("wp down", retryable=True)

    registry.publisher.create_post = boom  # type: ignore[method-assign]
    with pytest.raises(ProviderError):
        run_publish(pb, registry, article["id"], key="f1")

    runs = PublishingRunRepo(pb).list_for_article(article["id"])
    assert len(runs) == 1
    assert runs[0]["status"] == "failed"
    assert runs[0]["requestId"]
    assert "wp down" in runs[0]["error"]["message"]
    assert pb.collection("articles").get_one(article["id"])["status"] == "failed"


def test_failed_refresh_keeps_a_live_article_published():
    """A transient WP error while refreshing must not demote a live post.

    It used to set the article to "failed", which then blocked every later
    update — the article looked broken on the dashboard while the site was fine.
    """
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    article = make_article(pb, project["id"], wp_id=77)
    registry = FakeRegistry()
    original = registry.publisher.update_post

    async def boom(*args, **kwargs):
        raise ProviderError("wp down", retryable=True)

    registry.publisher.update_post = boom  # type: ignore[method-assign]
    with pytest.raises(ProviderError):
        run_publish(pb, registry, article["id"], action="update", key="refresh-fail")
    assert pb.collection("articles").get_one(article["id"])["status"] == "published"

    # A row left "failed" by an older build is still refreshable (idempotent).
    pb.collection("articles").update(article["id"], {"status": "failed"})
    registry.publisher.update_post = original  # type: ignore[method-assign]
    result = run_publish(pb, registry, article["id"], action="update", key="refresh-retry")
    assert result["updated"] is True


def test_unpublish_sets_private_and_records_run():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    article = make_article(pb, project["id"], wp_id=99)
    registry = FakeRegistry()

    result = run_publish(pb, registry, article["id"], action="unpublish", key="un1")
    assert result["unpublished"] is True
    assert registry.publisher.updated[-1]["status"] == "private"

    runs = PublishingRunRepo(pb).list_for_article(article["id"])
    assert runs[0]["mode"] == "unpublish"
    assert runs[0]["status"] == "unpublished"


def test_publish_gate_refuses_non_approved():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    article = make_article(pb, project["id"])
    pb.collection("articles").update(article["id"], {"status": "review"})
    registry = FakeRegistry()
    with pytest.raises(ProviderError) as excinfo:
        run_publish(pb, registry, article["id"], key="gate1")
    assert excinfo.value.details.get("required_state") == "approved"
    assert registry.publisher.created == []


def test_publish_enqueues_instant_index_job_for_live_posts():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)  # DEFAULT_SETTINGS → publishingMode="publish"
    article = make_article(pb, project["id"])
    registry = FakeRegistry()

    result = run_publish(pb, registry, article["id"], key="idx1")
    jobs = pb.collection("jobs").get_full_list()
    index_jobs = [j for j in jobs if j["type"] == "index_document"]
    assert len(index_jobs) == 1
    assert index_jobs[0]["payload"]["sourceId"] == str(result["postId"])
    assert index_jobs[0]["project"] == project["id"]


def test_publish_draft_mode_skips_indexing():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    settings = pb.collection("project_settings").get_first_list_item(
        f'project="{project["id"]}"', {"perPage": 1}
    )
    pb.collection("project_settings").update(settings["id"], {"publishingMode": "draft"})
    article = make_article(pb, project["id"])
    registry = FakeRegistry()

    run_publish(pb, registry, article["id"], key="draft1")
    jobs = pb.collection("jobs").get_full_list()
    assert all(j["type"] != "index_document" for j in jobs)


# ---------------------------------------------------------------------------
# Multilingual (Polylang): ?lang=, translation linking, hreflang read-back
# ---------------------------------------------------------------------------
def test_polylang_lang_query_and_translation_endpoint():
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/translations"):
            seen["payload"] = json.loads(request.content)
            return httpx.Response(200, json={"post_id": 5, "lang": "fa"})
        seen["path"] = request.url.path
        seen["lang"] = request.url.params.get("lang")
        return httpx.Response(200, json={"id": 5, "link": "https://s.test/fa/post"})

    pub = WordPressPublisher(
        base_url="https://s.test", username="u", password="p", transport=transport_for(handler)
    )
    asyncio.run(pub.create_post(title="T", html="<p>x</p>", status="publish", slug="t", lang="fa"))
    asyncio.run(pub.link_translation(5, lang="fa", translation_of=3))
    assert seen["path"] == "/wp-json/wp/v2/posts"
    assert seen["lang"] == "fa"
    assert seen["payload"] == {"post_id": 5, "lang": "fa", "translation_of": 3}
    asyncio.run(pub.aclose())


def test_publish_links_a_translation_and_flags_hreflang(monkeypatch):
    from app.repositories.articles import ArticleRepo
    from app.repositories.projects import ProjectSettingsRepo

    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    ProjectSettingsRepo(pb).upsert(
        project["id"],
        {"multilingual": {"stack": "polylang", "defaultLang": "en", "languages": []}},
    )
    source = make_article(pb, project["id"], wp_id=55)
    variant = make_article(pb, project["id"])
    ArticleRepo(pb).update(
        variant["id"], {"wpLang": "fa", "translationOf": source["id"], "status": "approved"}
    )
    registry = FakeRegistry()
    job = JobRepo(pb).create(
        project=project["id"],
        type="publish_article",
        payload={"articleId": variant["id"], "action": "publish"},
        idempotency_key="publish:multilingual:1",
    )

    class _Response:
        status_code = 200
        text = '<link rel="alternate" hreflang="en" href="https://s.test/post">'

    class _Client:
        def __init__(self, *args, **kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url):
            return _Response()

    monkeypatch.setattr("app.services.publishing_service.httpx.AsyncClient", _Client)
    monkeypatch.setattr("app.domain.validation.validate_url", lambda url: url)

    asyncio.run(handle_publish_article(make_ctx(pb, registry, job)))
    assert registry.publisher.created[0]["lang"] == "fa"
    assert registry.publisher.translations == [
        {"post_id": registry.publisher.created[0]["id"], "lang": "fa", "translation_of": 55}
    ]
    fresh = ArticleRepo(pb).get(variant["id"])
    assert fresh["hreflangStatus"] == "verified"


def test_multilingual_languages_are_capped_at_ten():
    from app.api.projects import _multilingual_settings

    pairs = ", ".join(f"l{i}-X{i}:x{i}" for i in range(14))
    parsed = _multilingual_settings("polylang", "en", pairs)
    assert parsed["stack"] == "polylang"
    assert len(parsed["languages"]) == 10
    assert _multilingual_settings("bogus", "", "")["stack"] == "none"
