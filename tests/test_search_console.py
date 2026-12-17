"""Search Console ingestion + deterministic refresh opportunities."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
from typing import Any

from app.jobs.context import JobContext, ProviderStack
from app.repositories.articles import ArticleRepo
from app.repositories.integrations import IntegrationRepo
from app.repositories.jobs import JobEventRepo, JobRepo
from app.repositories.projects import ProjectSettingsRepo
from app.repositories.search_console import (
    OpportunityRepo,
    SearchPerformanceRepo,
    SearchQueryRepo,
)
from app.services import search_console as sc
from app.services import search_console_sync
from app.services.opportunities import detect_opportunities
from app.services.secrets import get_secrets_service
from app.services.settings import ProjectConfig
from tests.fake_providers import FakeRegistry
from tests.fakes import FakePocketBase, default_unique_fields
from tests.helpers import make_article, make_project, make_topic


class FakeSearchConsoleClient:
    def __init__(self, daily: list[dict[str, Any]], queries: list[dict[str, Any]]) -> None:
        self.daily = daily
        self.queries = queries
        self.calls: list[list[str]] = []
        self.closed = False

    async def search_analytics(
        self, site_url, *, start_date, end_date, dimensions, row_limit=25000, start_row=0
    ):
        self.calls.append(list(dimensions))
        rows = self.daily if dimensions == ["date", "page"] else self.queries
        return {"rows": rows[start_row : start_row + row_limit]}

    async def aclose(self):
        self.closed = True


def _ctx(pb: FakePocketBase, job: dict[str, Any]) -> JobContext:
    config = ProjectConfig.load(pb, job["project"])
    registry = FakeRegistry()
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


def _integration(pb: FakePocketBase, project_id: str) -> dict[str, Any]:
    encrypted = get_secrets_service().encrypt(
        json.dumps({"client_secret": "secret", "refresh_token": "refresh"})
    )
    return IntegrationRepo(pb).create(
        project=project_id,
        category="search_console",
        provider="search_console",
        display_name="Search Console",
        configuration={
            "property": "https://site.test/",
            "client_id": "cid",
            "redirect_uri": "https://app.test/integrations/search-console/callback",
        },
        secrets_enc=encrypted,
    )


def _job(pb: FakePocketBase, project_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    return JobRepo(pb).create(
        project=project_id,
        type="ingest_search_console",
        payload=payload,
        idempotency_key=f"test:gsc:{payload}",
    )


def test_ingestion_stores_daily_totals_and_top_20_queries_per_page(monkeypatch):
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    _integration(pb, project["id"])
    daily = [
        {
            "keys": ["2026-11-01", "https://site.test/a"],
            "clicks": 3,
            "impressions": 100,
            "ctr": 0.03,
            "position": 6,
        },
        {
            "keys": ["2026-11-02", "https://site.test/a"],
            "clicks": 5,
            "impressions": 120,
            "ctr": 0.04,
            "position": 5,
        },
    ]
    queries = [
        {
            "keys": ["https://site.test/a", f"query {i}"],
            "clicks": i,
            "impressions": 30 - i,
            "ctr": 0.1,
            "position": 7,
        }
        for i in range(25)
    ]
    client = FakeSearchConsoleClient(daily, queries)
    monkeypatch.setattr(search_console_sync.sc, "client_for_project", lambda pb, pid: client)
    monkeypatch.setattr(
        search_console_sync,
        "window_for",
        lambda today=None: (dt.date(2026, 11, 1), dt.date(2026, 11, 28)),
    )
    job = _job(pb, project["id"], {})
    asyncio.run(search_console_sync.handle_ingest_search_console(_ctx(pb, job)))

    perf = SearchPerformanceRepo(pb).list_for_page(project["id"], "https://site.test/a")
    assert len(perf) == 2
    assert perf[0]["clicks"] == 3
    stored_queries = SearchQueryRepo(pb).list_for_page(
        project["id"], "https://site.test/a", per_page=100
    )
    assert len(stored_queries) == 20
    assert stored_queries[0]["query"] == "query 0"
    state = ProjectSettingsRepo(pb).get_for_project(project["id"])["searchConsole"]
    assert state["rows"] == 22
    assert state["lastError"] == ""
    assert client.closed is True
    assert ["date", "page"] in client.calls


def test_detection_requires_evidence_per_kind():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    topic = make_topic(
        pb, project["id"], title="Running shoes", keyword="running shoes", status="published"
    )
    article = make_article(
        pb,
        project["id"],
        status="published",
        topic_id=topic["id"],
        final_html=(
            "<h1>Running shoes</h1><p>How to choose running shoes for the road.</p>"
            "<h2>Road shoes</h2><p>Long enough paragraph about road shoes.</p>"
        ),
    )
    ArticleRepo(pb).update(article["id"], {"wordpressUrl": "https://site.test/running"})
    start, end = dt.date(2026, 11, 1), dt.date(2026, 11, 28)
    perf = SearchPerformanceRepo(pb)
    # position 4, 1000 impressions, 2 clicks → CTR gap and striking distance
    perf.upsert_day(
        project=project["id"],
        page="https://site.test/running",
        date="2026-11-10 00:00:00.000Z",
        clicks=1,
        impressions=1000,
        ctr=0.001,
        position=4,
    )
    SearchQueryRepo(pb).upsert_window(
        project=project["id"],
        page="https://site.test/running",
        query="trail running shoes",
        window_start="2026-11-01 00:00:00.000Z",
        window_end="2026-11-28 00:00:00.000Z",
        clicks=1,
        impressions=90,
        ctr=0.01,
        position=5,
    )
    counts = detect_opportunities(pb, project["id"], start, end)
    assert counts["ctr_gap"] == 1
    assert counts["striking_distance"] == 1
    assert counts["query_mismatch"] == 1
    rows = OpportunityRepo(pb).list_for_project(project["id"], status="open")
    kinds = {row["kind"] for row in rows}
    assert kinds == {"ctr_gap", "striking_distance", "query_mismatch"}
    gap = next(row for row in rows if row["kind"] == "ctr_gap")
    assert gap["evidence"]["benchmarkNote"] == "internal heuristic, not Google data"


def test_detection_does_not_invent_an_opportunity_without_rows():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    counts = detect_opportunities(pb, project["id"], dt.date(2026, 11, 1), dt.date(2026, 11, 28))
    assert counts == {}
    assert OpportunityRepo(pb).list_for_project(project["id"]) == []


def test_connected_requires_a_refresh_token_and_configured_client():
    pb = FakePocketBase(default_unique_fields())
    project = make_project(pb)
    integration = _integration(pb, project["id"])
    assert sc.client_configured(pb, project["id"]) is True
    assert sc.connected(pb, project["id"]) is True
    IntegrationRepo(pb).update(
        integration["id"],
        {"secretsEnc": get_secrets_service().encrypt(json.dumps({"client_secret": "s"}))},
    )
    assert sc.connected(pb, project["id"]) is False
