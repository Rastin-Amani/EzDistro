"""`link_fixes` repository — one row per article per repair attempt (history kept)."""

from __future__ import annotations

from typing import Any

from app.repositories.base import BaseRepo

LINK_FIX_STATUSES = (
    "planned",
    "applied",
    "verified",
    "unverified",
    "rolled_back",
    "skipped",
)


class LinkFixRepo(BaseRepo):
    collection = "link_fixes"

    def create(
        self,
        *,
        project: str,
        article: str,
        status: str = "planned",
        reason: str = "",
        plan: dict[str, Any] | None = None,
        before_hash: str = "",
        before_revision: int = 0,
        checked_links: int = 0,
        placed_links: int = 0,
    ) -> dict[str, Any]:
        if status not in LINK_FIX_STATUSES:
            raise ValueError(f"invalid link fix status: {status}")
        return super().create(
            {
                "project": project,
                "article": article,
                "status": status,
                "reason": reason,
                "plan": plan or {},
                "beforeHash": before_hash,
                "beforeRevision": before_revision,
                "checkedLinks": checked_links,
                "placedLinks": placed_links,
            }
        )

    def set_status(self, fix_id: str, status: str, **extra: Any) -> dict[str, Any]:
        if status not in LINK_FIX_STATUSES:
            raise ValueError(f"invalid link fix status: {status}")
        return self.update(fix_id, {"status": status, **extra})

    def list_for_project(
        self, project_id: str, *, status: str = "", page: int = 1, per_page: int = 25
    ) -> list[dict[str, Any]]:
        filter = f'project="{project_id}"'
        if status:
            filter += f' && status="{status}"'
        return self.list_records(filter=filter, sort="-created", page=page, per_page=per_page)

    def list_for_article(self, article_id: str, *, per_page: int = 20) -> list[dict[str, Any]]:
        return self.list_records(
            filter=f'article="{article_id}"', sort="-created", per_page=per_page
        )

    def latest_for_article(self, article_id: str) -> dict[str, Any] | None:
        return self.first(filter=f'article="{article_id}"', sort="-created")

    def count_status(self, project_id: str, status: str) -> int:
        return self.count(filter=f'project="{project_id}" && status="{status}"')
