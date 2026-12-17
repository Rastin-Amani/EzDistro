"""Multilingual: article language fields, translation linking, settings cap.

Polylang details live on the article (`wpLang`, `translationOf`) and in
`project_settings.multilingual`; the publisher itself is covered in
test_wordpress_publishing.
"""

from __future__ import annotations

from app.api import articles as A
from app.repositories.articles import ArticleRepo
from app.repositories.projects import ProjectSettingsRepo
from tests.helpers import (
    call_route,
    make_article,
    make_member,
    make_pb,
    make_project,
    make_req,
    make_user,
    toast_message,
)


def _setup(*, stack: str = "polylang"):
    pb = make_pb()
    project = make_project(pb)
    make_member(pb, project["id"], "u1", "owner")
    ProjectSettingsRepo(pb).upsert(
        project["id"],
        {
            "multilingual": {
                "stack": stack,
                "defaultLang": "en",
                "languages": [
                    {"locale": "en_US", "lang": "en"},
                    {"locale": "fa_IR", "lang": "fa"},
                ],
            }
        },
    )
    source = make_article(pb, project["id"], status="published", wp_id=55)
    variant = make_article(pb, project["id"], status="approved")
    return pb, project, source, variant


def test_save_meta_links_a_translation_and_shares_the_key():
    pb, project, source, variant = _setup()
    req = make_req(pb, make_user(), project["id"])
    call_route(
        A.save_meta,
        req,
        project["id"],
        variant["id"],
        title="عنوان",
        meta_description="M",
        wp_lang="fa",
        translation_of=source["id"],
    )
    fresh = ArticleRepo(pb).get(variant["id"])
    assert fresh["wpLang"] == "fa"
    assert fresh["translationOf"] == source["id"]
    assert fresh["translationKey"] == source["id"]
    assert fresh["hreflangStatus"] == "unknown"
    # The original joins the same group, so both rows carry one identity.
    assert ArticleRepo(pb).get(source["id"])["translationKey"] == source["id"]


def test_save_meta_refuses_an_unpublished_translation_source():
    pb, project, _source, variant = _setup()
    draft = make_article(pb, project["id"], status="approved")
    req = make_req(pb, make_user(), project["id"])
    resp = call_route(
        A.save_meta,
        req,
        project["id"],
        variant["id"],
        title="T",
        meta_description="M",
        wp_lang="fa",
        translation_of=draft["id"],
    )
    assert "published first" in toast_message(resp)
    fresh = ArticleRepo(pb).get(variant["id"])
    assert not fresh.get("wpLang")
    assert not fresh.get("translationOf")


def test_save_meta_ignores_language_fields_without_polylang():
    pb, project, source, variant = _setup(stack="none")
    req = make_req(pb, make_user(), project["id"])
    call_route(
        A.save_meta,
        req,
        project["id"],
        variant["id"],
        title="T",
        meta_description="M",
        wp_lang="fa",
        translation_of=source["id"],
    )
    fresh = ArticleRepo(pb).get(variant["id"])
    assert not fresh.get("wpLang")
    assert not fresh.get("translationOf")


def test_save_meta_never_links_an_article_from_another_project():
    pb, project, _source, variant = _setup()
    other = make_project(pb, slug="proj-b", name="B")
    foreign = make_article(pb, other["id"], status="published", wp_id=77)
    req = make_req(pb, make_user(), project["id"])
    call_route(
        A.save_meta,
        req,
        project["id"],
        variant["id"],
        title="T",
        meta_description="M",
        wp_lang="fa",
        translation_of=foreign["id"],
    )
    fresh = ArticleRepo(pb).get(variant["id"])
    assert fresh.get("wpLang") == "fa"
    assert not fresh.get("translationOf")


def test_detail_page_shows_language_controls_only_with_polylang():
    pb, project, _source, variant = _setup()
    req = make_req(pb, make_user(), project["id"])
    body = call_route(A.article_detail, req, project["id"], variant["id"]).body.decode()
    assert "Polylang language code" in body

    pb, project, _source, variant = _setup(stack="none")
    req = make_req(pb, make_user(), project["id"])
    body = call_route(A.article_detail, req, project["id"], variant["id"]).body.decode()
    assert "Polylang language code" not in body
