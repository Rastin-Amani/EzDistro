"""Search Console performance / query rows and refresh opportunities."""

from __future__ import annotations

from typing import Any

from app.repositories.base import BaseRepo


class SearchPerformanceRepo(BaseRepo):
    collection = "search_performance"

    def upsert_day(
        self,
        *,
        project: str,
        page: str,
        date: str,
        clicks: float,
        impressions: float,
        ctr: float,
        position: float,
    ) -> dict[str, Any]:
        existing = self.first(filter=f'project="{project}" && page="{page}" && date="{date}"')
        payload = {
            "project": project,
            "page": page,
            "date": date,
            "clicks": clicks,
            "impressions": impressions,
            "ctr": ctr,
            "position": position,
        }
        return self.update(existing["id"], payload) if existing else super().create(payload)

    def list_for_page(
        self, project_id: str, page: str, *, start: str = "", end: str = ""
    ) -> list[dict[str, Any]]:
        filter = f'project="{project_id}" && page="{page}"'
        if start:
            filter += f' && date >= "{start}"'
        if end:
            filter += f' && date <= "{end}"'
        return self.list_records(filter=filter, sort="date", per_page=500)

    def list_for_project(
        self, project_id: str, *, start: str = "", end: str = ""
    ) -> list[dict[str, Any]]:
        filter = f'project="{project_id}"'
        if start:
            filter += f' && date >= "{start}"'
        if end:
            filter += f' && date <= "{end}"'
        return self.list_all(filter=filter, sort="date")

    def delete_before(self, project_id: str, cutoff: str) -> int:
        return self.delete_matching(filter=f'project="{project_id}" && date < "{cutoff}"')


class SearchQueryRepo(BaseRepo):
    collection = "search_queries"

    def upsert_window(
        self,
        *,
        project: str,
        page: str,
        query: str,
        window_start: str,
        window_end: str,
        clicks: float,
        impressions: float,
        ctr: float,
        position: float,
    ) -> dict[str, Any]:
        escape = query.replace('"', '\\"')
        existing = self.first(
            filter=(
                f'project="{project}" && page="{page}" && query="{escape}" '
                f'&& windowStart="{window_start}" && windowEnd="{window_end}"'
            )
        )
        payload = {
            "project": project,
            "page": page,
            "query": query,
            "windowStart": window_start,
            "windowEnd": window_end,
            "clicks": clicks,
            "impressions": impressions,
            "ctr": ctr,
            "position": position,
        }
        return self.update(existing["id"], payload) if existing else super().create(payload)

    def list_for_page(
        self, project_id: str, page: str, *, window_end: str = "", per_page: int = 100
    ) -> list[dict[str, Any]]:
        filter = f'project="{project_id}" && page="{page}"'
        if window_end:
            filter += f' && windowEnd="{window_end}"'
        return self.list_records(filter=filter, sort="-impressions", per_page=per_page)

    def delete_before(self, project_id: str, cutoff: str) -> int:
        return self.delete_matching(filter=f'project="{project_id}" && windowEnd < "{cutoff}"')


class OpportunityRepo(BaseRepo):
    collection = "refresh_opportunities"

    def upsert_open(
        self,
        *,
        project: str,
        article: str,
        kind: str,
        severity: str,
        evidence: dict[str, Any],
        period_start: str,
        period_end: str,
        proposed_change: dict[str, Any],
    ) -> dict[str, Any] | None:
        existing = self.first(
            filter=f'article="{article}" && kind="{kind}" && periodEnd="{period_end}"'
        )
        if existing:
            # A dismissed opportunity stays dismissed for the same period; the
            # evidence can still be refreshed without reopening the decision.
            return self.update(
                existing["id"],
                {"evidence": evidence, "severity": severity, "proposedChange": proposed_change},
            )
        return super().create(
            {
                "project": project,
                "article": article,
                "kind": kind,
                "severity": severity,
                "evidence": evidence,
                "status": "open",
                "periodStart": period_start,
                "periodEnd": period_end,
                "proposedChange": proposed_change,
            }
        )

    def list_for_project(
        self, project_id: str, *, status: str = "", per_page: int = 100
    ) -> list[dict[str, Any]]:
        filter = f'project="{project_id}"'
        if status:
            filter += f' && status="{status}"'
        return self.list_records(filter=filter, sort="-created", per_page=per_page)

    def count_open(self, project_id: str) -> int:
        return self.count(filter=f'project="{project_id}" && status="open"')

    def set_status(self, opportunity_id: str, status: str) -> dict[str, Any]:
        return self.update(opportunity_id, {"status": status})
