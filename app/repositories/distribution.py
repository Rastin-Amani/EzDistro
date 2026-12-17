"""Distribution campaigns and their opportunities (external publishing work).

Two collections only: a campaign is the unit of intent ("promote this article
as a technical tutorial"), and each opportunity is one destination + one
writing package. Drafts are deliberately *not* WordPress articles: a forum
answer or an editorial pitch has a different shape and different rules.
"""

from __future__ import annotations

from typing import Any

from app.repositories.base import BaseRepo


def _q(value: Any) -> str:
    text = str(value)
    for char in ("\r\n", "\r", "\n", "\t"):
        text = text.replace(char, " ")
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _status_filter(statuses: tuple[str, ...] | list[str] | None) -> str:
    values = [status for status in (statuses or ()) if status]
    if not values:
        return ""
    if len(values) == 1:
        return f"status={_q(values[0])}"
    return "(" + " || ".join(f"status={_q(status)}" for status in values) + ")"


class DistributionCampaignRepo(BaseRepo):
    collection = "distribution_campaigns"

    def create_campaign(
        self,
        *,
        project: str,
        source_type: str,
        title: str,
        source_article: str = "",
        source_topic: str = "",
        goal: str = "",
        recommendation: dict[str, Any] | None = None,
        created_by: str = "",
        scope_type: str = "",
        scope_value: str = "",
        scope_url: str = "",
        mode: str = "",
        cadence_days: int = 0,
    ) -> dict[str, Any]:
        return super().create(
            {
                "project": project,
                "sourceType": source_type,
                "sourceArticle": source_article,
                "sourceTopic": source_topic,
                "title": title,
                "goal": goal,
                "status": "active",
                "scopeType": scope_type,
                "scopeValue": scope_value,
                "scopeUrl": scope_url,
                "mode": mode or "review_first",
                "cadenceDays": cadence_days,
                "targetPages": [],
                "linkStrategy": {},
                "coverage": {},
                "plan": {},
                "recommendation": recommendation or {},
                "summary": {},
                "createdBy": created_by,
            }
        )

    def list_for_project(
        self, project_id: str, *, status: str = "", per_page: int = 50, fields: str = ""
    ) -> list[dict[str, Any]]:
        filters = [f"project={_q(project_id)}"]
        if status:
            filters.append(f"status={_q(status)}")
        return self.list_records(
            filter=" && ".join(filters), sort="-created", per_page=per_page, fields=fields
        )

    def for_source(
        self, project_id: str, *, article_id: str = "", topic_id: str = ""
    ) -> list[dict[str, Any]]:
        filters = [f"project={_q(project_id)}"]
        if article_id:
            filters.append(f"sourceArticle={_q(article_id)}")
        if topic_id:
            filters.append(f"sourceTopic={_q(topic_id)}")
        return self.list_records(filter=" && ".join(filters), sort="-created", per_page=50)

    def all_active(self) -> list[dict[str, Any]]:
        """Every active campaign, paged: the tick must not miss one."""
        return self.list_all(filter=f"status={_q('active')}", sort="-created")


class DistributionOpportunityRepo(BaseRepo):
    collection = "distribution_opportunities"

    _DEFAULTS: dict[str, Any] = {
        "status": "suggested",
        "fit": "needs_research",
        "benefit": "referral_traffic",
        "dependency": "none",
        "provisional": True,
        "evidence": [],
        "link": {},
        "links": [],
        "claims": [],
        "draftHistory": [],
        "draftVersion": 0,
        "draftEdited": False,
        "sourceStale": False,
        "publishState": "idle",
        "attemptCount": 0,
        "linkDensity": 0,
        "priority": 0,
    }

    def create_opportunity(self, data: dict[str, Any]) -> dict[str, Any]:
        return super().create({**self._DEFAULTS, **data})

    def list_for_campaign(
        self,
        campaign_id: str,
        *,
        statuses: tuple[str, ...] | list[str] | None = None,
        per_page: int = 200,
    ) -> list[dict[str, Any]]:
        filters = [f"campaign={_q(campaign_id)}"]
        status = _status_filter(statuses)
        if status:
            filters.append(status)
        return self.list_records(filter=" && ".join(filters), sort="created", per_page=per_page)

    def all_for_campaign(self, campaign_id: str) -> list[dict[str, Any]]:
        """Every piece in a campaign, paged — plans/coverage must not be capped."""
        return self.list_all(filter=f"campaign={_q(campaign_id)}", sort="created")

    def list_for_project(
        self,
        project_id: str,
        *,
        statuses: tuple[str, ...] | list[str] | None = None,
        per_page: int = 100,
        fields: str = "",
    ) -> list[dict[str, Any]]:
        filters = [f"project={_q(project_id)}"]
        status = _status_filter(statuses)
        if status:
            filters.append(status)
        return self.list_records(
            filter=" && ".join(filters), sort="-updated", per_page=per_page, fields=fields
        )

    def for_source(
        self,
        project_id: str,
        *,
        article_id: str = "",
        topic_id: str = "",
        statuses: tuple[str, ...] | list[str] | None = None,
    ) -> list[dict[str, Any]]:
        filters = [f"project={_q(project_id)}"]
        if article_id:
            filters.append(
                f"(sourceArticle={_q(article_id)} || campaign.sourceArticle={_q(article_id)})"
            )
        elif topic_id:
            filters.append(f"sourceTopic={_q(topic_id)}")
        status = _status_filter(statuses)
        if status:
            filters.append(status)
        return self.list_records(filter=" && ".join(filters), sort="-created", per_page=200)

    def by_fingerprint(self, project_id: str, value: str) -> dict[str, Any] | None:
        return self.first(filter=f"project={_q(project_id)} && fingerprint={_q(value)}")

    def count_status(self, project_id: str, status: str) -> int:
        return self.count(filter=f"project={_q(project_id)} && status={_q(status)}")
