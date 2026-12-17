"""Smoke tests for the Svelte SPA shell and the /api/ui bridge."""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from app.main import app
from tests.helpers import (
    make_article,
    make_member,
    make_pb,
    make_project,
    make_topic,
)


@pytest.fixture()
def spa_pb(monkeypatch):
    pb = make_pb()
    user = {"id": "u1", "email": "owner@x.com", "role": "member", "displayName": "Owner"}
    pb.collection("users").create(user)
    project = make_project(pb, slug="proj-a", name="Project A")
    make_member(pb, project["id"], "u1", "owner")
    make_topic(pb, project["id"], title="Topic A", keyword="widgets", status="planned")
    article = make_article(
        pb,
        project["id"],
        status="review",
        final_html="<h2>Intro</h2><p>" + " ".join(f"word {i}" for i in range(80)) + "</p>",
    )
    pb.collection("integrations").create(
        {
            "project": project["id"],
            "category": "llm",
            "provider": "openai_compat",
            "displayName": "LLM",
            "enabled": True,
            "configuration": {"model": "gpt-4o-mini"},
            "secretsEnc": "super-secret-value",
        }
    )
    invoice = pb.collection("billing_invoices").create(
        {
            "invoiceNumber": "INV-001",
            "productCode": "pro",
            "productName": "Pro plan",
            "planDays": 30,
            "credits": 0,
            "expectedAmountUsd": 19.0,
            "paidAmountUsd": 0,
            "status": "pending",
            "provider": "gumroad",
            "userId": "u1",
        }
    )
    monkeypatch.setattr("app.middleware.get_pb", lambda: pb)
    monkeypatch.setattr("app.middleware.get_data_pb", lambda: pb)
    monkeypatch.setattr("app.pb.get_pb", lambda: pb)
    monkeypatch.setattr("app.pb.get_data_pb", lambda: pb)
    monkeypatch.setattr("app.middleware._dev_auto_user", lambda: None)

    def resolve(token: str):
        return user if token == "tok-u1" else None

    monkeypatch.setattr("app.middleware._resolve_user", resolve)
    return {"pb": pb, "user": user, "project": project, "article": article, "invoice": invoice}


def _client() -> TestClient:
    return TestClient(app, base_url="http://testserver")


def test_browser_gets_spa_shell_and_static_assets(spa_pb):
    with _client() as client:
        resp = client.get("/dashboard", headers={"Accept": "text/html", "Cookie": "pb_auth=tok-u1"})
        assert resp.status_code == 200
        assert '<div id="app"></div>' in resp.text
        assert "/static/ui/assets/" in resp.text
        assert "owner@x.com" in resp.text
        assert "hx-boost" not in resp.text
        match = re.search(r'src="(/static/ui/assets/[^"]+\.js)"', resp.text)
        assert match
        asset = client.get(match.group(1))
        assert asset.status_code == 200
        assert "javascript" in asset.headers["content-type"]


def test_spa_shell_served_for_anonymous_login_only():
    with _client() as client:
        login = client.get("/login", headers={"Accept": "text/html"})
        assert login.status_code == 200
        assert '<div id="app"></div>' in login.text
        gated = client.get("/dashboard", headers={"Accept": "text/html"}, follow_redirects=False)
        assert gated.status_code == 303
        assert gated.headers["location"] == "/login"


def test_legacy_html_route_still_works_without_browser_accept():
    with _client() as client:
        resp = client.get("/login")
        assert resp.status_code == 200
        assert "Sign in to EzDistro" in resp.text


def test_bridge_gate_and_allowlist():
    with _client() as client:
        denied = client.get("/api/ui/page", params={"path": "/dashboard"})
        assert denied.status_code == 200
        assert denied.json() == {"kind": "redirect", "location": "/login", "status": 303}
        bad = client.get(
            "/api/ui/page", params={"path": "/api/secrets"}, cookies={"pb_auth": "tok-u1"}
        )
        assert bad.json()["kind"] == "not_found"


def test_bridge_page_contexts_and_secret_scrubbing(spa_pb):
    project = spa_pb["project"]
    article = spa_pb["article"]
    invoice = spa_pb["invoice"]
    headers = {"Cookie": "pb_auth=tok-u1"}
    with _client() as client:
        for path in (
            "/dashboard",
            f"/projects/{project['id']}?tab=articles",
            f"/projects/{project['id']}?tab=integrations",
            f"/projects/{project['id']}/articles/{article['id']}",
            f"/projects/{project['id']}/articles/{article['id']}/workspace",
            f"/projects/{project['id']}/articles/{article['id']}/review",
            "/jobs",
            "/workers",
            "/schedules",
            "/logs",
            "/billing",
            f"/billing/invoices/{invoice['id']}",
        ):
            resp = client.get("/api/ui/page", params={"path": path}, headers=headers)
            body = resp.json()
            assert body["kind"] == "template", (path, body)
            assert body["context"]
            assert (
                body["context"].get("user") or body["context"].get("project_id") or body["template"]
            )
            assert "super-secret-value" not in resp.text
            assert "secretsEnc" not in resp.text

        detail = client.get(
            "/api/ui/page",
            params={"path": f"/projects/{project['id']}/articles/{article['id']}"},
            headers=headers,
        ).json()
        assert detail["context"]["pb_url"]
        assert detail["context"]["article"]["id"] == article["id"]

        review = client.get(
            "/api/ui/page",
            params={"path": f"/projects/{project['id']}/articles/{article['id']}/review"},
            headers=headers,
        ).json()
        assert review["context"]["report"]["ok"] in (True, False)
        assert isinstance(
            review["context"]["issues"]
            if "issues" in review["context"]
            else review["context"]["report"]["issues"],
            list,
        )

        partial = client.get(
            "/api/ui/page", params={"path": "/dashboard/partial/stats"}, headers=headers
        ).json()
        assert partial["kind"] == "template"
        assert "stats" in partial["context"]


def test_bridge_action_form_and_events(spa_pb):
    pb = spa_pb["pb"]
    project = spa_pb["project"]
    article = spa_pb["article"]
    section = pb.collection("article_sections").get_first_list_item(f'article="{article["id"]}"')
    with _client() as client:
        resp = client.post(
            "/api/ui/action",
            data={
                "_path": f"/projects/{project['id']}/articles/{article['id']}/sections/{section['id']}",
                "_method": "POST",
                "heading": "Intro",
                "content_brief": "Updated brief",
                "content": "<p>updated content</p>",
            },
            headers={"X-EZ-UI": "1", "Cookie": "pb_auth=tok-u1"},
        )
        assert resp.status_code == 200
        env = resp.json()
        assert env["kind"] == "events"
        assert env["events"]["show-toast"]["type"] == "success"
        assert env["events"]["refreshArticle"] is True
        assert (
            pb.collection("article_sections").get_one(section["id"])["content"]
            == "<p>updated content</p>"
        )

        bad_method = client.post(
            "/api/ui/action",
            data={"path": "/projects"},
            headers={"Cookie": "pb_auth=tok-u1"},
        )
        assert bad_method.json()["kind"] == "error"


def test_bridge_action_forwards_multipart_file_upload(spa_pb):
    project = spa_pb["project"]
    with _client() as client:
        resp = client.post(
            "/api/ui/action",
            data={
                "_path": f"/projects/{project['id']}/topics/import/preview",
                "_method": "POST",
            },
            files={
                "file": ("topics.csv", b"title,keyword\nHello,widget\nWorld,gadget\n", "text/csv")
            },
            headers={"X-EZ-UI": "1", "Cookie": "pb_auth=tok-u1"},
        )
        env = resp.json()
        assert env["kind"] == "template", env
        assert env["context"]["filename"] == "topics.csv"
        assert env["context"]["row_count"] == 2
        assert env["context"]["columns"]


def test_bridge_action_login_redirect_when_anonymous(spa_pb):
    project = spa_pb["project"]
    with _client() as client:
        resp = client.post(
            "/api/ui/action",
            data={"_path": f"/projects/{project['id']}/topics/import/preview", "_method": "POST"},
            headers={"X-EZ-UI": "1"},
        )
        assert resp.json() == {"kind": "redirect", "location": "/login", "status": 303}
