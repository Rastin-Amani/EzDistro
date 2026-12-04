"""Parasite: scope-first campaigns, page inventory, links, scheduling, publishing.

No network: the fake PocketBase, fake LLM and monkeypatched adapters only.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from app.domain import distribution as dist
from app.domain import parasite as para
from app.jobs.context import JobContext, ProviderStack
from app.jobs.handlers import JOB_TYPES
from app.providers.base import PermanentError
from app.repositories.distribution import (
    DistributionCampaignRepo,
    DistributionOpportunityRepo,
)
from app.repositories.jobs import JobEventRepo, JobRepo, now_utc, pb_dt
from app.repositories.parasite import ParasitePageRepo
from app.repositories.projects import ProjectSettingsRepo
from app.services import parasite as service
from app.services.settings import ProjectConfig
from tests.fake_providers import FakeLLM, FakeRegistry
from tests.helpers import make_pb, make_project

PRODUCT = {"url": "https://site.test/product", "title": "The product"}
PRICING = {"url": "https://site.test/pricing", "title": "Pricing"}
BLOG = {"url": "https://site.test/blog/why", "title": "A blog post"}


@pytest.fixture(autouse=True)
def _allow_test_urls(monkeypatch):
    """validate_url resolves DNS; tests use non-resolving example hosts."""
    monkeypatch.setattr("app.services.parasite.validate_url", lambda url: url)


def make_ctx(pb: Any, registry: FakeRegistry, project_id: str) -> JobContext:
    job = JobRepo(pb).create(
        project=project_id,
        type="parasite_plan",
        payload={},
        idempotency_key=f"test:parasite:{project_id}:{id(pb)}",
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


def _setup() -> tuple[Any, dict[str, Any], JobContext]:
    pb = make_pb()
    project = make_project(pb)
    registry = FakeRegistry()
    ProjectSettingsRepo(pb).upsert(project["id"], {"landingPageUrl": "https://site.test"})
    for row in (PRODUCT, PRICING, BLOG, {"url": "https://site.test/", "title": "Home"}):
        page = para.classify_page(row["url"], row["title"])
        ParasitePageRepo(pb).upsert_page(
            {
                "project": project["id"],
                "url": row["url"],
                "title": row["title"],
                "kind": page,
                "source": "sitemap",
                "pageStatus": "published",
                "weight": para.page_weight(page),
                "suitable": True,
                "lastSeenAt": pb_dt(now_utc()),
            }
        )
    return pb, project, make_ctx(pb, registry, project["id"])


def _campaign(pb: Any, project: dict[str, Any], mode: str = "review_first") -> dict[str, Any]:
    campaign, _ = service.start_campaign(
        pb,
        project_id=project["id"],
        scope_type="website",
        mode=mode,
    )
    return campaign


def _opportunity(
    pb: Any,
    campaign: dict[str, Any],
    *,
    platform: str = "linkedin",
    fmt: str = "Short professional post",
    body: str = "A useful post about [[LINK]].",
) -> dict[str, Any]:
    links = para.normalize_links(
        [
            {
                "url": PRODUCT["url"],
                "anchor": "the product",
                "kind": "primary",
                "include": True,
            }
        ]
    )
    return DistributionOpportunityRepo(pb).create_opportunity(
        {
            "project": campaign["project"],
            "campaign": campaign["id"],
            "platformKey": platform,
            "platform": dist.platform_for(platform).name
            if dist.platform_for(platform)
            else platform,
            "format": fmt,
            "headline": "Why the product helps",
            "draftHeadline": "Why the product helps",
            "draftBody": body,
            "draftVersion": 1,
            "status": "ready",
            "pageUrl": PRODUCT["url"],
            "pageTitle": PRODUCT["title"],
            "links": links,
            "link": service._primary_legacy_link(links),
            "fingerprint": f"fp-{platform}-{fmt}",
            "publishState": "idle",
        }
    )


# --------------------------------------------------------------------------- #
# Domain
# --------------------------------------------------------------------------- #
def test_link_tokens_render_primary_and_supporting_links():
    links = para.normalize_links(
        [
            {"url": "https://site.test/a", "anchor": "the product"},
            {"url": "https://site.test/pricing", "anchor": "pricing"},
        ]
    )
    rendered = para.render_body("Try [[LINK]] and see [[LINK:2]].", links)
    assert rendered == (
        "Try [the product](https://site.test/a) and see [pricing](https://site.test/pricing)."
    )
    assert para.primary_url(links) == "https://site.test/a"


def test_unresolved_link_renders_anchor_not_placeholder():
    links = para.normalize_links([{"anchor": "the product", "include": True}])
    assert para.render_body("Read [[LINK]] now.", links) == "Read the product now."


def test_ensure_tokens_adds_missing_planned_links():
    links = para.normalize_links(
        [
            {"url": "https://site.test/a", "anchor": "a"},
            {"url": "https://site.test/b", "anchor": "b"},
        ]
    )
    body = para.ensure_tokens("Only [[LINK]] here.", links)
    assert "[[LINK:2]]" in body


def test_coverage_separates_published_planned_and_unsuitable():
    pages = [
        {"url": "https://site.test/a", "title": "A", "kind": "product", "suitable": True},
        {"url": "https://site.test/b", "title": "B", "kind": "blog", "suitable": True},
        {"url": "https://site.test/tag/x", "title": "Tag", "kind": "other", "suitable": False},
    ]
    opportunities = [
        {
            "status": "published",
            "links": [{"url": "https://site.test/a", "include": True}],
        },
        {
            "status": "ready",
            "links": [{"url": "https://site.test/b", "include": True}],
        },
    ]
    result = para.coverage(pages, opportunities)
    assert [row["url"] for row in result["supported"]] == ["https://site.test/a"]
    assert [row["url"] for row in result["upcoming"]] == ["https://site.test/b"]
    assert result["totals"]["unsuitable"] == 1


def test_account_capability_is_automatic_only_for_connected_supported_format():
    linkedin = dist.platform_for("linkedin")
    assert para.account_capability(linkedin, None)["automatic"] is False
    assert para.account_capability(linkedin, {"id": "i1", "enabled": True})["autoFormats"] == [
        "Short professional post"
    ]
    linkedin_article = para.account_capability(linkedin, {"id": "i1", "enabled": True})
    assert "LinkedIn article" in linkedin_article["manualFormats"]


# --------------------------------------------------------------------------- #
# Scope-first planning
# --------------------------------------------------------------------------- #
def test_target_page_selection_prefers_commercial_pages_without_word_counts():
    campaign = {"scopeType": "website"}
    pages = [
        {"url": BLOG["url"], "title": BLOG["title"], "kind": "blog", "weight": 0.55},
        {"url": PRODUCT["url"], "title": PRODUCT["title"], "kind": "product", "weight": 1.0},
        {"url": PRICING["url"], "title": PRICING["title"], "kind": "pricing", "weight": 0.95},
    ]
    chosen = service.select_target_pages(pages, campaign, [])
    assert [row["url"] for row in chosen][:2] == [PRODUCT["url"], PRICING["url"]]


def test_target_page_becomes_the_primary_link_even_if_planned_last():
    links = service._validated_links(
        [
            {"url": PRICING["url"], "anchor": "pricing", "kind": "supporting"},
            {"url": PRODUCT["url"], "anchor": "the product", "kind": "primary"},
        ],
        page=PRODUCT,
        pages=[PRODUCT, PRICING, BLOG],
        campaign={"scopeType": "website"},
    )
    assert links[0]["url"] == PRODUCT["url"]
    assert links[0]["kind"] == "primary"
    assert [link["kind"] for link in links[1:]] == ["supporting"] * (len(links) - 1)


def test_starting_the_same_scope_twice_reuses_the_open_campaign_and_requeues_it():
    pb, project, _ctx = _setup()
    first, created = service.start_campaign(pb, project_id=project["id"], scope_type="website")
    second, created_again = service.start_campaign(
        pb, project_id=project["id"], scope_type="website"
    )
    assert created is True and created_again is False
    assert first["id"] == second["id"]
    jobs = [job for job in pb.collection("jobs").get_full_list() if job["type"] == "parasite_plan"]
    assert len({job["idempotencyKey"] for job in jobs}) == len(jobs) >= 2


def test_start_route_requires_htmx_and_project_access():
    from app.api.parasite import parasite_start
    from app.repositories.members import MemberRepo
    from tests.helpers import call_route, hx_events, make_req, make_req_plain, make_user

    pb, project, _ctx = _setup()
    user = make_user()
    MemberRepo(pb).add(project=project["id"], user=user["id"], role="owner")
    denied = call_route(
        parasite_start,
        make_req_plain(pb, user, project["id"]),
        project["id"],
    )
    assert hx_events(denied)["show-toast"]["type"] == "error"
    assert DistributionCampaignRepo(pb).list_for_project(project["id"]) == []

    other = make_project(pb, slug="proj-b", name="B")
    denied = call_route(parasite_start, make_req(pb, user, other["id"]), other["id"])
    assert hx_events(denied)["show-toast"]["type"] == "error"
    assert DistributionCampaignRepo(pb).list_for_project(other["id"]) == []


def test_covered_page_moves_behind_an_uncovered_one():
    campaign = {"scopeType": "website"}
    pages = [
        {"url": PRODUCT["url"], "title": PRODUCT["title"], "kind": "product", "weight": 1.0},
        {"url": PRICING["url"], "title": PRICING["title"], "kind": "pricing", "weight": 0.95},
    ]
    covered = [{"status": "published", "links": [{"url": PRODUCT["url"], "include": True}]}]
    chosen = service.select_target_pages(pages, campaign, covered)
    assert chosen[0]["url"] == PRICING["url"]


def test_start_campaign_is_scope_first_and_reuses_an_open_campaign():
    pb, project, _ctx = _setup()
    first, created = service.start_campaign(
        pb, project_id=project["id"], scope_type="product", scope_value="The product"
    )
    second, created_again = service.start_campaign(
        pb, project_id=project["id"], scope_type="product", scope_value="the product"
    )
    assert created is True
    assert created_again is False
    assert first["id"] == second["id"]
    assert first["scopeType"] == "product"
    assert first["scopeValue"] == "The product"


def test_plan_uses_observed_pages_and_creates_distinct_pieces():
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    result = __import__("asyncio").run(service.plan_campaign(ctx, campaign=campaign, force=True))
    assert result["created"] >= 3
    rows = DistributionOpportunityRepo(pb).list_for_campaign(campaign["id"])
    pages = {row["pageUrl"] for row in rows}
    assert PRODUCT["url"] in pages
    assert len(pages) == len(rows)
    for row in rows:
        assert row["links"]
        assert row["links"][0]["url"] in pages
        assert row["pageKind"]


def test_planner_drops_invented_pages_and_links():
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    ctx.providers.registry.llm.responses = [
        __import__("json").dumps(
            {
                "pieces": [
                    {
                        "page_url": "https://site.test/invented",
                        "platform_key": "linkedin",
                        "format": "Short professional post",
                        "title": "Invented",
                        "links": [
                            {
                                "url": "https://site.test/invented",
                                "anchor": "invented",
                            }
                        ],
                    }
                ]
            }
        )
    ]
    __import__("asyncio").run(service.plan_campaign(ctx, campaign=campaign, force=True))
    rows = DistributionOpportunityRepo(pb).list_for_campaign(campaign["id"])
    assert rows
    for row in rows:
        assert row["pageUrl"] in {PRODUCT["url"], PRICING["url"], BLOG["url"], "https://site.test/"}
        for link in row["links"]:
            assert link["url"] != "https://site.test/invented"


def test_automatic_campaign_schedules_new_pieces():
    pb, project, ctx = _setup()
    _connect(pb, project)
    campaign = _campaign(pb, project, mode="automatic")
    __import__("asyncio").run(service.plan_campaign(ctx, campaign=campaign, force=True))
    rows = DistributionOpportunityRepo(pb).list_for_campaign(campaign["id"])
    assert any(row["publishState"] == "scheduled" for row in rows)


# --------------------------------------------------------------------------- #
# Connections + publishing
# --------------------------------------------------------------------------- #
def _connect(pb: Any, project: dict[str, Any], platform: str = "linkedin") -> dict[str, Any]:
    return service.save_connection(
        pb,
        project_id=project["id"],
        platform_key=platform,
        display_name="My account",
        configuration={"account_urn": "urn:li:person:abc", "account_name": "Rastin"},
        secrets={"access_token": "secret-token-value", "client_secret": "top-secret"},
    )


def test_connection_secrets_are_encrypted_at_rest():
    pb, project, _ctx = _setup()
    conn = _connect(pb, project)
    stored = pb.collection("integrations").get_one(conn["id"])
    assert "secret-token-value" not in stored["secretsEnc"]
    assert service.connection_secrets(stored)["access_token"] == "secret-token-value"
    public = service.connection_public(stored)
    assert "secret" not in str(public).lower()


def test_publish_requires_an_explicit_account_never_the_first_active_one():
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    _connect(pb, project)
    opportunity = _opportunity(pb, campaign)
    with pytest.raises(PermanentError):
        __import__("asyncio").run(service.publish_piece(ctx, opportunity=opportunity))
    row = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert row["dependency"] == "needs_account"
    assert row["status"] != "published"


def test_publish_records_the_platform_id_and_url(monkeypatch):
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    conn = _connect(pb, project)
    opportunity = DistributionOpportunityRepo(pb).update(
        _opportunity(pb, campaign)["id"], {"account": conn["id"]}
    )

    async def ok(platform, config, secrets, post):
        assert secrets["access_token"] == "secret-token-value"
        return __import__("app.providers.parasite", fromlist=["ParasiteResult"]).ParasiteResult(
            external_id="urn:li:share:1", url="https://linkedin.com/feed/update/urn:li:share:1"
        )

    monkeypatch.setattr("app.services.parasite.adapters.publish", ok)
    result = __import__("asyncio").run(service.publish_piece(ctx, opportunity=opportunity))
    assert result["publicationId"] == "urn:li:share:1"
    row = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert row["status"] == "published"
    assert row["publishState"] == "published"
    assert row["publishedUrl"].startswith("https://linkedin.com/")


def test_ambiguous_publish_marks_uncertain_and_never_reposts(monkeypatch):
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    conn = _connect(pb, project)
    opportunity = DistributionOpportunityRepo(pb).update(
        _opportunity(pb, campaign)["id"], {"account": conn["id"]}
    )

    async def ambiguous(platform, config, secrets, post):
        raise __import__(
            "app.providers.parasite", fromlist=["AmbiguousPublishError"]
        ).AmbiguousPublishError("timeout after send")

    monkeypatch.setattr("app.services.parasite.adapters.publish", ambiguous)
    result = __import__("asyncio").run(service.publish_piece(ctx, opportunity=opportunity))
    assert result["uncertain"] is True
    row = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert row["publishState"] == "uncertain"
    with pytest.raises(PermanentError):
        __import__("asyncio").run(
            service.publish_piece(
                ctx, opportunity=DistributionOpportunityRepo(pb).get(opportunity["id"])
            )
        )


def test_unresolved_primary_destination_blocks_publication(monkeypatch):
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    conn = _connect(pb, project)
    opportunity = _opportunity(pb, campaign)
    links = para.normalize_links([{"anchor": "the product", "include": True}])
    opportunity = DistributionOpportunityRepo(pb).update(
        opportunity["id"], {"account": conn["id"], "links": links}
    )
    with pytest.raises(PermanentError):
        __import__("asyncio").run(service.publish_piece(ctx, opportunity=opportunity))
    row = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert row["dependency"] == "waiting_for_source"


def test_account_from_another_platform_is_rejected():
    pb, project, _ctx = _setup()
    conn = _connect(pb, project, platform="devto")
    campaign = _campaign(pb, project)
    opportunity = _opportunity(pb, campaign)
    with pytest.raises(ValueError):
        service.schedule_piece(pb, opportunity, when=pb_dt(now_utc()), account_id=conn["id"])


def test_manual_format_cannot_publish_automatically():
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    conn = _connect(pb, project)
    opportunity = _opportunity(pb, campaign, fmt="Native article")
    opportunity = DistributionOpportunityRepo(pb).update(opportunity["id"], {"account": conn["id"]})
    with pytest.raises(PermanentError):
        __import__("asyncio").run(service.publish_piece(ctx, opportunity=opportunity))


# --------------------------------------------------------------------------- #
# Autonomous tick
# --------------------------------------------------------------------------- #
def test_tick_queues_due_pieces_and_flags_stale_publishing():
    pb, project, _ctx = _setup()
    campaign = _campaign(pb, project, mode="automatic")
    conn = _connect(pb, project)
    due = _opportunity(pb, campaign)
    due = DistributionOpportunityRepo(pb).update(
        due["id"],
        {
            "account": conn["id"],
            "status": "scheduled",
            "publishState": "scheduled",
            "scheduledAt": pb_dt(now_utc() - dt.timedelta(minutes=5)),
        },
    )
    stale = _opportunity(pb, campaign, platform="devto", fmt="Technical tutorial")
    stale = DistributionOpportunityRepo(pb).update(
        stale["id"],
        {
            "status": "publishing",
            "publishState": "publishing",
            "lastAttemptAt": pb_dt(now_utc() - dt.timedelta(hours=1)),
            # A different fingerprint is required by the unique index.
            "pageUrl": PRICING["url"],
            "fingerprint": "fp-stale",
        },
    )
    assert service.run_tick(pb) >= 1
    jobs = pb.collection("jobs").get_full_list()
    assert any(job["type"] == "parasite_publish" for job in jobs)
    assert DistributionOpportunityRepo(pb).get(stale["id"])["publishState"] == "uncertain"
    assert DistributionOpportunityRepo(pb).get(due["id"])["publishState"] == "scheduled"


def test_all_parasite_job_types_are_declared():
    for job_type in (
        "parasite_refresh_pages",
        "parasite_plan",
        "parasite_generate_draft",
        "parasite_publish",
        "parasite_tick",
    ):
        assert job_type in JOB_TYPES


# --------------------------------------------------------------------------- #
# UI wiring
# --------------------------------------------------------------------------- #
def test_parasite_tab_renders_scope_form_and_accounts():
    from app.api import projects as P
    from app.repositories.members import MemberRepo
    from tests.helpers import call_route, make_req, make_user

    pb, project, _ctx = _setup()
    MemberRepo(pb).add(project=project["id"], user="u1", role="owner")
    _connect(pb, project)
    req = make_req(pb, make_user(), project["id"])
    response = call_route(P.project_tab, req, project["id"], "distribution")
    body = response.body.decode()
    assert 'name="scope_type"' in body
    assert "Refresh page map" in body
    assert "Publishing accounts" in body
    assert "My account" in body
    assert "Page map" in body


def test_tab_keeps_scope_and_mode_options_when_the_page_inventory_is_unavailable(
    monkeypatch,
):
    from app.api import projects as P
    from app.repositories.members import MemberRepo
    from app.repositories.parasite import ParasitePageRepo
    from tests.helpers import call_route, make_req, make_user

    pb, project, _ctx = _setup()
    MemberRepo(pb).add(project=project["id"], user="u1", role="owner")

    def missing(self, *args, **kwargs):
        raise RuntimeError("Missing collection context.")

    monkeypatch.setattr(ParasitePageRepo, "list_for_project", missing)
    req = make_req(pb, make_user(), project["id"])
    body = call_route(P.project_tab, req, project["id"], "distribution").body.decode()
    assert 'value="website"' in body
    assert 'value="automatic"' in body
    assert "Page map is empty" in body


def test_parasite_tab_renders_published_results_with_real_ids():
    from app.api import projects as P
    from app.repositories.members import MemberRepo
    from tests.helpers import call_route, make_req, make_user

    pb, project, _ctx = _setup()
    MemberRepo(pb).add(project=project["id"], user="u1", role="owner")
    campaign = _campaign(pb, project)
    piece = _opportunity(pb, campaign)
    DistributionOpportunityRepo(pb).update(
        piece["id"],
        {
            "status": "published",
            "publishState": "published",
            "publicationId": "urn:li:share:42",
            "publishedUrl": "https://www.linkedin.com/feed/update/urn:li:share:42",
            "publishedAt": "2026-01-02",
        },
    )
    req = make_req(pb, make_user(), project["id"])
    body = call_route(P.project_tab, req, project["id"], "distribution").body.decode()
    assert "Results" in body
    assert "urn:li:share:42" in body
    assert "linkedin.com/feed/update" in body


def test_campaign_page_renders_coverage_and_scheduled_pieces():
    from app.api.distribution import distribution_campaign_page
    from app.repositories.members import MemberRepo
    from tests.helpers import call_route, make_req, make_user

    pb, project, _ctx = _setup()
    MemberRepo(pb).add(project=project["id"], user="u1", role="owner")
    campaign = _campaign(pb, project)
    _opportunity(pb, campaign)
    req = make_req(pb, make_user(), project["id"])
    response = call_route(distribution_campaign_page, req, project["id"], campaign["id"])
    body = response.body.decode()
    assert "Coverage" in body
    assert "Needs coverage" in body
    assert "Parasite" in body


# --------------------------------------------------------------------------- #
# Editing, auth and the automatic loop
# --------------------------------------------------------------------------- #
def test_editing_a_connection_keeps_secrets_that_were_not_resubmitted():
    pb, project, _ctx = _setup()
    conn = _connect(pb, project)
    service.save_connection(
        pb,
        project_id=project["id"],
        platform_key="linkedin",
        display_name="Renamed",
        configuration={"account_name": "Rastin"},
        secrets={},
        record_id=conn["id"],
    )
    stored = pb.collection("integrations").get_one(conn["id"])
    secrets = service.connection_secrets(stored)
    assert secrets["access_token"] == "secret-token-value"
    assert secrets["client_secret"] == "top-secret"
    assert stored["displayName"] == "Renamed"


def test_updating_one_secret_keeps_the_others():
    pb, project, _ctx = _setup()
    conn = _connect(pb, project)
    service.save_connection(
        pb,
        project_id=project["id"],
        platform_key="linkedin",
        secrets={"access_token": "second-token"},
        record_id=conn["id"],
    )
    secrets = service.connection_secrets(pb.collection("integrations").get_one(conn["id"]))
    assert secrets["access_token"] == "second-token"
    assert secrets["client_secret"] == "top-secret"


def test_auth_failure_marks_the_connection_unhealthy_and_needs_account(monkeypatch):
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    conn = _connect(pb, project)
    opportunity = DistributionOpportunityRepo(pb).update(
        _opportunity(pb, campaign)["id"], {"account": conn["id"]}
    )

    async def rejected(platform, config, secrets, post):
        raise __import__("app.providers.parasite", fromlist=["PublishAuthError"]).PublishAuthError(
            "LinkedIn rejected the credentials (HTTP 401)"
        )

    monkeypatch.setattr("app.services.parasite.adapters.publish", rejected)
    result = __import__("asyncio").run(service.publish_piece(ctx, opportunity=opportunity))
    assert result["needs_reconnect"] is True
    row = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert row["dependency"] == "needs_account"
    stored = pb.collection("integrations").get_one(conn["id"])
    assert stored["healthStatus"] == "unhealthy"
    assert stored["enabled"] is False


def test_tick_publishes_a_review_campaigns_due_piece():
    pb, project, _ctx = _setup()
    campaign = _campaign(pb, project, mode="review_first")
    conn = _connect(pb, project)
    piece = DistributionOpportunityRepo(pb).update(
        _opportunity(pb, campaign)["id"],
        {
            "account": conn["id"],
            "status": "scheduled",
            "publishState": "scheduled",
            "scheduledAt": pb_dt(now_utc() - dt.timedelta(minutes=5)),
        },
    )
    service.run_tick(pb)
    jobs = [
        job for job in pb.collection("jobs").get_full_list() if job["type"] == "parasite_publish"
    ]
    assert any(job["entityId"] == piece["id"] for job in jobs)


def test_automatic_generated_draft_stays_scheduled_for_its_slot():
    pb, project, ctx = _setup()
    conn = _connect(pb, project)
    campaign = _campaign(pb, project, mode="automatic")
    opportunity = DistributionOpportunityRepo(pb).update(
        _opportunity(pb, campaign)["id"],
        {
            "account": conn["id"],
            "scheduledAt": pb_dt(now_utc() + dt.timedelta(days=2)),
            "publishState": "scheduled",
            "status": "scheduled",
            "draftBody": "",
        },
    )
    ctx.providers.registry.llm.responses = [
        '{"headline": "Why it helps", "body": "A concrete post using [[LINK]]."}'
    ]
    __import__("asyncio").run(
        service.generate_piece(ctx, opportunity=opportunity, regenerate=False)
    )
    row = DistributionOpportunityRepo(pb).get(opportunity["id"])
    assert row["status"] == "scheduled"
    assert row["publishState"] == "scheduled"
    assert row["scheduledAt"] == opportunity["scheduledAt"]


def test_expired_token_blocks_publication_before_calling_the_platform(monkeypatch):
    pb, project, ctx = _setup()
    campaign = _campaign(pb, project)
    conn = _connect(pb, project)
    pb.collection("integrations").update(
        conn["id"],
        {
            "configuration": {
                **conn["configuration"],
                "token_expires_at": pb_dt(now_utc() - dt.timedelta(days=1)),
            }
        },
    )
    opportunity = DistributionOpportunityRepo(pb).update(
        _opportunity(pb, campaign)["id"], {"account": conn["id"]}
    )

    async def never(platform, config, secrets, post):
        raise AssertionError("the platform must not be called with an expired token")

    monkeypatch.setattr("app.services.parasite.adapters.publish", never)
    with pytest.raises(PermanentError):
        __import__("asyncio").run(service.publish_piece(ctx, opportunity=opportunity))
    assert DistributionOpportunityRepo(pb).get(opportunity["id"])["dependency"] == "needs_account"


def test_linkedin_company_page_asks_for_the_organization_scope():
    pb, project, _ctx = _setup()
    personal = service.save_connection(
        pb,
        project_id=project["id"],
        platform_key="linkedin",
        configuration={
            "client_id": "cid",
            "redirect_uri": "https://app.test/auth/parasite/callback",
        },
        secrets={"client_secret": "sec", "access_token": "tok"},
    )
    org = service.save_connection(
        pb,
        project_id=project["id"],
        platform_key="linkedin",
        configuration={
            "client_id": "cid",
            "account_urn": "urn:li:organization:42",
            "redirect_uri": "https://app.test/auth/parasite/callback",
        },
        secrets={"client_secret": "sec"},
    )
    personal_url = service.linkedin_authorize_url(
        pb, pb.collection("integrations").get_one(personal["id"]), request_base="https://app.test"
    )
    org_url = service.linkedin_authorize_url(
        pb, pb.collection("integrations").get_one(org["id"]), request_base="https://app.test"
    )
    assert "w_organization_social" not in personal_url
    assert "w_organization_social" in org_url
