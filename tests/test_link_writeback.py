"""Link repair job pipeline + WordPress read-back verification."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.domain.link_audit import scan
from app.jobs.context import JobContext, ProviderStack
from app.providers.base import PermanentError, WPPost
from app.repositories.articles import ArticleRepo
from app.repositories.jobs import JobEventRepo, JobRepo
from app.repositories.link_fixes import LinkFixRepo
from app.services.link_repair import (
    handle_audit_article_links,
    handle_repair_article_links,
)
from app.services.publishing_service import handle_publish_article
from app.services.settings import ProjectConfig
from tests.fake_providers import FakeRegistry
from tests.fakes import FakePocketBase, default_unique_fields
from tests.helpers import make_article, make_project, make_topic

TARGET_URL = "https://site.test/gym-software"
ARTICLE_URL = "https://site.test/post"
TARGET_HTML = (
    "<h1>Gym software</h1><p>Buy gym software for your club.</p>"
    "<h2>Related</h2><ul><li>"
    f'<a href="{TARGET_URL}">gym software</a></li></ul>'
)
PARAGRAPH = (
    "This paragraph is long enough to host a link and it already mentions gym "
    "software in a natural sentence for readers."
)
ARTICLE_HTML = f"<h1>Article</h1><p>{PARAGRAPH}</p>{TARGET_HTML[TARGET_HTML.index('<h2>') :]}"


def _ctx(
    pb: FakePocketBase,
    registry: FakeRegistry,
    job: dict[str, Any],
) -> JobContext:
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


def _setup(
    *, final_html: str = ARTICLE_HTML
) -> tuple[FakePocketBase, dict[str, Any], dict[str, Any], FakeRegistry]:
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    target_topic = make_topic(
        pb, project["id"], title="Gym software", keyword="gym software", status="published"
    )
    target = make_article(
        pb,
        project["id"],
        status="published",
        wp_id=101,
        topic_id=target_topic["id"],
    )
    pb.collection("articles").update(
        target["id"],
        {"title": "Gym software guide", "wordpressUrl": TARGET_URL},
    )
    article = make_article(pb, project["id"], status="published", final_html=final_html, wp_id=102)
    pb.collection("articles").update(article["id"], {"wordpressUrl": ARTICLE_URL})
    return pb, project, ArticleRepo(pb).get(article["id"]), FakeRegistry()


def _job(pb: FakePocketBase, project_id: str, job_type: str, payload: dict[str, Any]) -> dict:
    return JobRepo(pb).create(
        project=project_id,
        type=job_type,
        payload=payload,
        idempotency_key=f"{job_type}:{payload}",
        max_attempts=3,
    )


def _audit(pb, project, article, registry) -> dict[str, Any]:
    job = _job(
        pb,
        project["id"],
        "audit_article_links",
        {"articleId": article["id"]},
    )
    return asyncio.run(handle_audit_article_links(_ctx(pb, registry, job)))


def _repair(pb, project, article, registry, fix_id: str) -> dict[str, Any]:
    job = _job(
        pb,
        project["id"],
        "repair_article_links",
        {"articleId": article["id"], "fixId": fix_id},
    )
    return asyncio.run(handle_repair_article_links(_ctx(pb, registry, job)))


def _publish(pb, project, article, registry, fix_id: str) -> dict[str, Any]:
    job = _job(
        pb,
        project["id"],
        "publish_article",
        {"articleId": article["id"], "action": "update", "fixId": fix_id},
    )
    return asyncio.run(handle_publish_article(_ctx(pb, registry, job)))


def test_repair_pipeline_places_the_link_and_verifies_it_on_wordpress():
    pb, project, article, registry = _setup()
    audit_result = _audit(pb, project, article, registry)
    assert audit_result["operations"] > 0

    fix_id = audit_result["fixId"]
    repaired = _repair(pb, project, article, registry, fix_id)
    assert repaired["operations"] >= 1

    fresh = ArticleRepo(pb).get(article["id"])
    assert f'<a href="{TARGET_URL}">gym software</a>' in fresh["finalHtml"]
    assert "<h2>Related</h2>" not in fresh["finalHtml"]

    _publish(pb, project, fresh, registry, fix_id)

    fix = LinkFixRepo(pb).get(fix_id)
    assert fix["status"] == "verified", fix
    # The live post really carries the link.
    post = next(p for p in registry.publisher.posts if p.id == 102)
    assert f'<a href="{TARGET_URL}">gym software</a>' in post.content_html


def test_read_back_mismatch_marks_unverified_without_failing_the_publish():
    pb, project, article, registry = _setup()
    audit_result = _audit(pb, project, article, registry)
    fix_id = audit_result["fixId"]
    _repair(pb, project, article, registry, fix_id)
    fresh = ArticleRepo(pb).get(article["id"])

    original = registry.publisher.update_post

    async def drop_links(post_id, **kwargs):
        kwargs["html"] = (
            kwargs["html"].replace(f'<a href="{TARGET_URL}">', "<span>").replace("</a>", "</span>")
        )
        return await original(post_id, **kwargs)

    registry.publisher.update_post = drop_links  # type: ignore[method-assign]

    _publish(pb, project, fresh, registry, fix_id)

    fix = LinkFixRepo(pb).get(fix_id)
    assert fix["status"] == "unverified"
    assert fix["missingAfterPush"][0]["href"] == TARGET_URL
    # The article stays published: a mismatch is a warning, not a data loss.
    assert ArticleRepo(pb).get(article["id"])["status"] == "published"


def test_read_back_failure_leaves_the_fix_applied():
    pb, project, article, registry = _setup()
    audit_result = _audit(pb, project, article, registry)
    fix_id = audit_result["fixId"]
    _repair(pb, project, article, registry, fix_id)
    fresh = ArticleRepo(pb).get(article["id"])

    async def boom(post_id):
        raise RuntimeError("read-back timed out")

    registry.publisher.get_post = boom  # type: ignore[method-assign]

    _publish(pb, project, fresh, registry, fix_id)

    fix = LinkFixRepo(pb).get(fix_id)
    assert fix["status"] == "applied"


def test_repair_refuses_an_article_whose_wordpress_copy_drifted():
    pb, project, article, registry = _setup()
    audit_result = _audit(pb, project, article, registry)
    ArticleRepo(pb).update(article["id"], {"syncStatus": "update_available"})
    job = _job(
        pb,
        project["id"],
        "repair_article_links",
        {"articleId": article["id"], "fixId": audit_result["fixId"]},
    )
    with pytest.raises(Exception) as exc:
        asyncio.run(handle_repair_article_links(_ctx(pb, registry, job)))
    assert "reconcile" in str(exc.value)


def test_rollback_restores_the_checkpoint_and_verifies_the_old_anchors():
    from app.api import links as links_api
    from tests.helpers import call_route, make_member, make_req, make_user

    pb, project, article, registry = _setup()
    make_member(pb, project["id"], "u1", "owner")
    audit_result = _audit(pb, project, article, registry)
    fix_id = audit_result["fixId"]
    _repair(pb, project, article, registry, fix_id)
    fresh = ArticleRepo(pb).get(article["id"])
    _publish(pb, project, fresh, registry, fix_id)

    req = make_req(pb, make_user(), project["id"])
    resp = call_route(links_api.link_fix_rollback, req, project["id"], fix_id)
    assert resp.status_code == 200

    rollback_job = next(
        job
        for job in pb.collection("jobs").get_full_list()
        if job["payload"].get("rollbackFixId") == fix_id
    )
    asyncio.run(handle_publish_article(_ctx(pb, registry, rollback_job)))

    restored = ArticleRepo(pb).get(article["id"])
    assert restored["finalHtml"] == ARTICLE_HTML
    fix = LinkFixRepo(pb).get(fix_id)
    assert fix["status"] == "rolled_back"
    assert fix["missingAfterPush"] == []
    post = next(p for p in registry.publisher.posts if p.id == 102)
    assert f'<a href="{TARGET_URL}">gym software</a>' in post.content_html


def test_repair_recomputes_a_stale_plan_against_current_html():
    pb, project, article, registry = _setup()
    audit_result = _audit(pb, project, article, registry)
    fix_id = audit_result["fixId"]

    changed = f"<h1>Article</h1><p>{PARAGRAPH}</p><p>New closing paragraph.</p>"
    ArticleRepo(pb).update(article["id"], {"finalHtml": changed})

    repaired = _repair(pb, project, article, registry, fix_id)
    assert repaired["operations"] >= 1
    fresh = ArticleRepo(pb).get(article["id"])
    assert f'<a href="{TARGET_URL}">gym software</a>' in fresh["finalHtml"]


def test_audit_never_touches_an_unpublished_article():
    pb, project, article, registry = _setup()
    ArticleRepo(pb).update(article["id"], {"status": "review", "wordpressPostId": 0})
    audit_result = _audit(pb, project, ArticleRepo(pb).get(article["id"]), registry)
    # The audit itself is read-only; the repair job refuses the article.
    job = _job(
        pb,
        project["id"],
        "repair_article_links",
        {"articleId": article["id"], "fixId": audit_result["fixId"]},
    )
    with pytest.raises(Exception) as exc:
        asyncio.run(handle_repair_article_links(_ctx(pb, registry, job)))
    assert "published" in str(exc.value)


def test_post_write_scan_sees_the_link_in_gutenberg_output():
    # The read-back compares anchors on WordPress HTML, not on the local body;
    # Gutenberg comments must not confuse the scanner.
    from app.domain.gutenberg import to_gutenberg_blocks

    html = to_gutenberg_blocks(f'<p>Read <a href="{TARGET_URL}">gym software</a> now.</p>')
    anchors = scan(html).anchors
    assert [anchor.href for anchor in anchors] == [TARGET_URL]
    assert anchors[0].text == "gym software"


def test_post_readback_with_a_stripped_link_is_detected():
    pb, project, article, registry = _setup()
    registry.publisher.posts = [
        WPPost(
            id=102,
            title="Article",
            content_html=f"<p>{PARAGRAPH}</p>",
            link=ARTICLE_URL,
            status="publish",
        )
    ]
    from app.services.link_repair import verify_fix_after_push

    job = _job(pb, project["id"], "publish_article", {"articleId": article["id"]})
    ctx = _ctx(pb, registry, job)
    fix = LinkFixRepo(pb).create(
        project=project["id"],
        article=article["id"],
        status="applied",
        plan={
            "operations": [
                {
                    "op": "wrap",
                    "href": TARGET_URL,
                    "anchor": "gym software",
                }
            ]
        },
    )
    result = asyncio.run(
        verify_fix_after_push(
            ctx,
            article=article,
            fix_id=fix["id"],
            post_id=102,
            local_html=f"<p>{PARAGRAPH}</p>",
            publisher=registry.publisher,
        )
    )
    assert result["verified"] is False
    assert LinkFixRepo(pb).get(fix["id"])["status"] == "unverified"


def test_repair_refuses_a_wordpress_post_shared_by_two_articles():
    pb, project, article, registry = _setup()
    # A stale mirror row pointing at the same live post would make the repair
    # overwrite the other article's content.
    make_article(pb, project["id"], status="published", wp_id=102)
    audit_result = _audit(pb, project, article, registry)
    with pytest.raises(PermanentError):
        _repair(pb, project, article, registry, audit_result["fixId"])


def test_preexisting_external_duplicate_does_not_fail_verification():
    pb, project, article, registry = _setup()
    html = ArticleRepo(pb).get(article["id"])["finalHtml"]
    duplicate_citation = (
        '<p>See <a href="https://example.com/source">source</a> and again '
        '<a href="https://example.com/source">source</a>.</p>'
    )
    ArticleRepo(pb).update(article["id"], {"finalHtml": html + duplicate_citation})

    audit_result = _audit(pb, project, article, registry)
    fix_id = audit_result["fixId"]
    _repair(pb, project, article, registry, fix_id)
    fresh = ArticleRepo(pb).get(article["id"])
    _publish(pb, project, fresh, registry, fix_id)

    assert LinkFixRepo(pb).get(fix_id)["status"] == "verified"


def test_duplicate_planned_target_after_push_is_unverified():
    pb, project, article, registry = _setup()
    audit_result = _audit(pb, project, article, registry)
    fix_id = audit_result["fixId"]
    _repair(pb, project, article, registry, fix_id)
    fresh = ArticleRepo(pb).get(article["id"])

    original = registry.publisher.update_post

    async def duplicate_target(post_id, **kwargs):
        anchor = f'<a href="{TARGET_URL}">gym software</a>'
        kwargs["html"] = kwargs["html"].replace(anchor, anchor + " " + anchor)
        return await original(post_id, **kwargs)

    registry.publisher.update_post = duplicate_target  # type: ignore[method-assign]
    _publish(pb, project, fresh, registry, fix_id)

    fix = LinkFixRepo(pb).get(fix_id)
    assert fix["status"] == "unverified"
    assert "duplicate" in fix["reason"]
