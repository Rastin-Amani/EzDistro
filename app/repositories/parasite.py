"""Parasite page inventory + campaign queries.

Pages are observed facts (sitemap, internal links, WordPress, published
articles). Opportunities keep the existing distribution collections; Parasite
adds target-page, link-plan and publishing fields to them.
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.repositories.base import BaseRepo
from app.repositories.distribution import (
    DistributionCampaignRepo,
    DistributionOpportunityRepo,
    _q,
)


def _fingerprint(url: str) -> str:
    return hashlib.sha1(str(url).encode("utf-8")).hexdigest()[:40]  # noqa: S324 - key


class ParasitePageRepo(BaseRepo):
    collection = "parasite_pages"

    def upsert_page(self, data: dict[str, Any]) -> dict[str, Any]:
        url = str(data.get("url") or "").strip()
        if not url:
            raise ValueError("page url is required")
        project = str(data.get("project") or "")
        fingerprint = _fingerprint(url)
        existing = self.first(filter=f"project={_q(project)} && fingerprint={_q(fingerprint)}")
        payload = {
            "project": project,
            "url": url,
            "title": str(data.get("title") or "")[:500],
            "kind": data.get("kind") or "other",
            "source": data.get("source") or "sitemap",
            "pageStatus": data.get("pageStatus") or "published",
            "weight": float(data.get("weight") or 0),
            "suitable": bool(data.get("suitable", True)),
            "reason": str(data.get("reason") or "")[:4000],
            "summary": str(data.get("summary") or "")[:8000],
            "metadata": data.get("metadata") or {},
            "fingerprint": fingerprint,
            "lastSeenAt": data.get("lastSeenAt") or "",
        }
        if existing:
            # Never erase a manual "unsuitable" decision or a researched summary
            # with a thinner fetch from a later run.
            if existing.get("suitable") is False and "suitable" not in data:
                payload.pop("suitable", None)
            self.update(existing["id"], payload)
            return self.get(existing["id"]) or payload
        return super().create(payload)

    def list_for_project(
        self, project_id: str, *, per_page: int = 500, kind: str = "", fields: str = ""
    ) -> list[dict[str, Any]]:
        filters = [f"project={_q(project_id)}"]
        if kind:
            filters.append(f"kind={_q(kind)}")
        return self.list_all(
            filter=" && ".join(filters), sort="-weight", per_page=per_page, fields=fields
        )

    def get_by_url(self, project_id: str, url: str) -> dict[str, Any] | None:
        return self.first(filter=f"project={_q(project_id)} && fingerprint={_q(_fingerprint(url))}")

    def count_for_project(self, project_id: str, *, filter: str = "") -> int:
        base = f"project={_q(project_id)}"
        return self.count(filter=f"{base} && ({filter})" if filter else base)


def campaigns_for_scope(
    repo: DistributionCampaignRepo, project_id: str, scope_type: str, scope_value: str
) -> list[dict[str, Any]]:
    rows = repo.list_all(filter=f"project={_q(project_id)}", sort="-created")
    value = str(scope_value or "").strip().lower()
    return [
        row
        for row in rows
        if str(row.get("scopeType") or "") == scope_type
        and (str(row.get("scopeValue") or "").strip().lower() == value)
    ]


def due_opportunities(
    repo: DistributionOpportunityRepo, project_id: str, *, now: str, limit: int = 50
) -> list[dict[str, Any]]:
    return repo.list_records(
        filter=(
            f"project={_q(project_id)} && status={_q('scheduled')} "
            f'&& scheduledAt != "" && scheduledAt <= {_q(now)}'
        ),
        sort="scheduledAt",
        per_page=limit,
    )


def stale_publishing(
    repo: DistributionOpportunityRepo, project_id: str, *, before: str
) -> list[dict[str, Any]]:
    """Pieces stuck in `publishing` past the lease — outcome is unknown."""
    return repo.list_records(
        filter=(
            f"project={_q(project_id)} && publishState={_q('publishing')} "
            f'&& lastAttemptAt != "" && lastAttemptAt <= {_q(before)}'
        ),
        sort="lastAttemptAt",
        per_page=50,
    )
