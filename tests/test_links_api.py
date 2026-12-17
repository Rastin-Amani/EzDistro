"""Links tab routes: summary, queueing, settings and diff rendering."""

from __future__ import annotations

from app.api import links as L
from app.api import projects as P
from app.repositories.articles import ArticleRepo
from app.repositories.link_fixes import LinkFixRepo
from app.repositories.members import MemberRepo
from app.repositories.projects import ProjectRepo, ProjectSettingsRepo
from app.repositories.revisions import ArticleRevisionRepo
from tests.fakes import FakePocketBase, default_unique_fields
from tests.helpers import call_route, make_article, make_member, make_req, make_user

HTML = (
    "<h1>T</h1><p>A long enough paragraph that mentions gym software for clubs.</p>"
    "<h2>Related</h2><ul><li>"
    '<a href="https://site.test/gym">gym software</a></li></ul>'
)


def _setup():
    pb = FakePocketBase(default_unique_fields())
    pb.collection("users").create(
        {"email": "u@x.com", "password": "x", "passwordConfirm": "x", "role": "member"}
    )
    project = ProjectRepo(pb).create(name="P", slug="proj-a")
    MemberRepo(pb).add(project=project["id"], user="u1", role="owner")
    article = make_article(
        pb,
        project["id"],
        status="published",
        final_html=HTML,
        wp_id=10,
    )
    ArticleRepo(pb).set_link_audit(article["id"], 2)
    return pb, project, ArticleRepo(pb).get(article["id"])


def _fix(pb, project, article, status: str = "planned") -> dict:
    return LinkFixRepo(pb).create(
        project=project["id"],
        article=article["id"],
        status=status,
        plan={"operations": [], "issues": [], "counts": {}, "inlineLinks": 0},
        before_hash="abc",
    )


def test_links_tab_renders_in_project_page():
    pb, project, _article = _setup()
    req = make_req(pb, make_user(), project["id"])
    resp = call_route(P.project_tab, req, project["id"], "links")
    assert resp.status_code == 200
    body = resp.body.decode()
    assert "Internal links" in body
    assert "Audit published articles" in body


def test_links_tab_context_summarises_published_articles():
    pb, project, _article = _setup()
    context = L.links_tab_context(pb, project["id"])
    assert context["link_summary"]["published"] == 1
    assert context["link_summary"]["audited"] == 1
    assert context["link_rows"][0]["issueCount"] == 2


def test_audit_route_queues_one_job_per_published_article():
    pb, project, article = _setup()
    make_article(pb, project["id"], status="review")
    req = make_req(pb, make_user(), project["id"])
    resp = call_route(L.links_audit, req, project["id"], http_check="")
    assert resp.status_code == 200
    jobs = pb.collection("jobs").get_full_list()
    audit_jobs = [job for job in jobs if job["type"] == "audit_article_links"]
    assert len(audit_jobs) == 1
    assert audit_jobs[0]["payload"]["articleId"] == article["id"]


def test_repair_route_only_queues_planned_fixes():
    pb, project, article = _setup()
    planned = _fix(pb, project, article, "planned")
    _fix(pb, project, article, "applied")
    req = make_req(pb, make_user(), project["id"])
    resp = call_route(L.links_repair, req, project["id"], fix_ids=planned["id"])
    assert resp.status_code == 200
    jobs = [
        job
        for job in pb.collection("jobs").get_full_list()
        if job["type"] == "repair_article_links"
    ]
    assert len(jobs) == 1
    assert jobs[0]["payload"]["fixId"] == planned["id"]


def test_repair_route_without_selection_queues_every_planned_fix():
    pb, project, article = _setup()
    first = _fix(pb, project, article, "planned")
    second = _fix(pb, project, article, "planned")
    _fix(pb, project, article, "applied")
    req = make_req(pb, make_user(), project["id"])
    resp = call_route(L.links_repair, req, project["id"])
    assert resp.status_code == 200
    jobs = [
        job
        for job in pb.collection("jobs").get_full_list()
        if job["type"] == "repair_article_links"
    ]
    assert {job["payload"]["fixId"] for job in jobs} == {first["id"], second["id"]}


def test_settings_route_persists_link_repair_defaults():
    pb, project, _article = _setup()
    req = make_req(pb, make_user(), project["id"])
    resp = call_route(
        L.links_settings,
        req,
        project["id"],
        auto_apply="1",
        max_per_paragraph="2",
        max_per_article="5",
        min_paragraph_chars="60",
        pilot_batch="5",
    )
    assert resp.status_code == 200
    settings = ProjectSettingsRepo(pb).get_for_project(project["id"])
    assert settings["linkRepair"] == {
        "autoApply": True,
        "maxPerParagraph": 2,
        "maxPerArticle": 5,
        "minParagraphChars": 60,
        "pilotBatch": 5,
    }


def test_fix_detail_shows_the_reason_and_issues():
    pb, project, article = _setup()
    fix = LinkFixRepo(pb).create(
        project=project["id"],
        article=article["id"],
        status="applied",
        reason="no safe text-preserving repair",
        plan={
            "operations": [
                {
                    "op": "wrap",
                    "href": "https://site.test/gym",
                    "anchor": "gym software",
                    "paragraphIndex": 0,
                }
            ],
            "issues": [{"code": "R1", "message": "Related only", "anchor": "gym software"}],
            "counts": {"related_block": 1},
        },
        before_hash="abc",
    )
    ArticleRevisionRepo(pb).add(
        article=article["id"],
        revision=1,
        kind="checkpoint",
        snapshot={"finalHtml": HTML},
    )
    ArticleRepo(pb).update(article["id"], {"status": "published"})
    req = make_req(pb, make_user(), project["id"])
    resp = call_route(L.link_fix_detail, req, project["id"], fix["id"])
    body = resp.body.decode()
    assert "Related only" in body
    assert "no safe text-preserving repair" in body
    assert "Roll back" in body
