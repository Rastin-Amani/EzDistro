"""Search Console ingestion job (`ingest_search_console`).

Window: the last 28 complete days, ending today−3 (the API lags 2–3 days).
Two queries: daily page totals and the top queries per page. Rows are upserted
on their natural keys; nothing is estimated or invented. When the row cap is
reached the run says so in its log instead of silently dropping the tail.
"""

from __future__ import annotations

import contextlib
import datetime as dt
from collections import defaultdict
from typing import Any

import httpx
from structlog import get_logger

from app.jobs.context import JobContext
from app.jobs.handlers import register_job
from app.providers.base import PermanentError
from app.repositories.integrations import IntegrationRepo
from app.repositories.jobs import now_utc, pb_dt
from app.repositories.projects import ProjectSettingsRepo
from app.repositories.search_console import SearchPerformanceRepo, SearchQueryRepo
from app.services import search_console as sc

logger = get_logger(__name__)

WINDOW_DAYS = 28
API_LAG_DAYS = 3
ROW_LIMIT = 25_000
MAX_ROWS_PER_RUN = 100_000
TOP_QUERIES_PER_PAGE = 20
RETENTION_DAYS = 395


def _pb_day(value: dt.date) -> str:
    return pb_dt(dt.datetime(value.year, value.month, value.day, tzinfo=dt.UTC))


def window_for(today: dt.date | None = None) -> tuple[dt.date, dt.date]:
    end = (today or dt.date.today()) - dt.timedelta(days=API_LAG_DAYS)
    return end - dt.timedelta(days=WINDOW_DAYS - 1), end


async def _fetch_all(
    ctx: JobContext,
    client: Any,
    site_url: str,
    start: dt.date,
    end: dt.date,
    dimensions: list[str],
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    start_row = 0
    while start_row < MAX_ROWS_PER_RUN:
        batch = await client.search_analytics(
            site_url,
            start_date=start.isoformat(),
            end_date=end.isoformat(),
            dimensions=dimensions,
            row_limit=ROW_LIMIT,
            start_row=start_row,
        )
        page_rows = list(batch.get("rows") or [])
        rows.extend(page_rows)
        if len(rows) >= MAX_ROWS_PER_RUN:
            rows = rows[:MAX_ROWS_PER_RUN]
            ctx.warning(
                "Search Console returned more rows than this run accepts",
                {
                    "cap": MAX_ROWS_PER_RUN,
                    "dimensions": dimensions,
                    "note": "the tail is not silently treated as zero",
                },
            )
            break
        if len(page_rows) < ROW_LIMIT:
            break
        start_row += ROW_LIMIT
    return rows


def _metric(row: dict[str, Any], name: str) -> float:
    try:
        return float(row.get(name) or 0)
    except (TypeError, ValueError):
        return 0.0


@register_job("ingest_search_console")
async def handle_ingest_search_console(ctx: JobContext) -> dict[str, Any]:
    project_id = ctx.project_id
    integration = IntegrationRepo(ctx.pb).get_active(project_id, sc.SEARCH_CONSOLE_CATEGORY)
    if not integration:
        raise ValueError(
            "Search Console is not connected for this project — add the connection, then sync."
        )
    site_url = sc.property_for(ctx.pb, project_id)
    if not site_url:
        raise ValueError(
            "Search Console has no property selected — pick one on the Opportunities tab."
        )

    client = sc.client_for_project(ctx.pb, project_id)
    start, end = window_for()
    if ctx.payload().get("start") and ctx.payload().get("end"):
        # Explicit backfill/repair window; the UI never sends this.
        start = dt.date.fromisoformat(str(ctx.payload()["start"]))
        end = dt.date.fromisoformat(str(ctx.payload()["end"]))

    perf = SearchPerformanceRepo(ctx.pb)
    queries = SearchQueryRepo(ctx.pb)
    stored = 0
    try:
        ctx.stage_started("search_console", f"Reading {start.isoformat()} → {end.isoformat()}")
        daily_rows = await _fetch_all(ctx, client, site_url, start, end, ["date", "page"])
        for row in daily_rows:
            keys = row.get("keys") or []
            if len(keys) < 2:
                continue
            day = str(keys[0] or "")[:10]
            page = str(keys[1] or "")
            if not day or not page:
                continue
            perf.upsert_day(
                project=project_id,
                page=page,
                date=_pb_day(dt.date.fromisoformat(day)),
                clicks=_metric(row, "clicks"),
                impressions=_metric(row, "impressions"),
                ctr=_metric(row, "ctr"),
                position=_metric(row, "position"),
            )
            stored += 1
        ctx.progress(40, stage="search_console", message=f"{stored} daily page rows")

        query_rows = await _fetch_all(ctx, client, site_url, start, end, ["page", "query"])
        by_page: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in query_rows:
            keys = row.get("keys") or []
            if len(keys) < 2:
                continue
            page, query = str(keys[0] or ""), str(keys[1] or "")
            if page and query:
                by_page[page].append(row)
        query_count = 0
        for page, rows in by_page.items():
            rows.sort(key=lambda item: _metric(item, "impressions"), reverse=True)
            for row in rows[:TOP_QUERIES_PER_PAGE]:
                keys = row.get("keys") or []
                queries.upsert_window(
                    project=project_id,
                    page=page,
                    query=str(keys[1]),
                    window_start=_pb_day(start),
                    window_end=_pb_day(end),
                    clicks=_metric(row, "clicks"),
                    impressions=_metric(row, "impressions"),
                    ctr=_metric(row, "ctr"),
                    position=_metric(row, "position"),
                )
                query_count += 1
        ctx.progress(75, stage="search_console", message=f"{query_count} top queries")
    except (PermanentError, httpx.HTTPError, ValueError) as exc:
        message = str(exc)[:500]
        _remember_sync(ctx, project_id, rows=stored, error=message)
        with contextlib.suppress(Exception):
            IntegrationRepo(ctx.pb).mark_health(str(integration["id"]), "unhealthy", now_utc())
        raise
    finally:
        await client.aclose()

    # Retention: 13 months of daily rows is more than any refresh decision needs.
    cutoff = (dt.date.today() - dt.timedelta(days=RETENTION_DAYS)).isoformat()
    perf.delete_before(project_id, f"{cutoff} 00:00:00.000Z")
    queries.delete_before(project_id, f"{cutoff} 00:00:00.000Z")

    _remember_sync(ctx, project_id, rows=stored + query_count, error="")
    with contextlib.suppress(Exception):
        IntegrationRepo(ctx.pb).mark_health(str(integration["id"]), "healthy", now_utc())

    from app.services.opportunities import detect_opportunities

    counts = detect_opportunities(ctx.pb, project_id, start, end)
    ctx.progress(100, stage="done", message="Search Console sync finished")
    ctx.info(
        "Search Console sync finished",
        {
            "window": f"{start.isoformat()}..{end.isoformat()}",
            "rows": stored + query_count,
            "opportunities": counts,
        },
    )
    logger.info(
        "search_console.sync_finished",
        project_id=project_id,
        window_end=end.isoformat(),
        rows=stored + query_count,
        opportunities=counts,
    )
    return {
        "rows": stored + query_count,
        "windowStart": start.isoformat(),
        "windowEnd": end.isoformat(),
        "opportunities": counts,
    }


def _remember_sync(ctx: JobContext, project_id: str, *, rows: int, error: str) -> None:
    repo = ProjectSettingsRepo(ctx.pb)
    current = repo.get_for_project(project_id)
    state = dict(current.get("searchConsole") or {})
    state.update(
        {
            "lastSyncAt": pb_dt(now_utc()),
            "lastError": error,
            "rows": int(rows),
        }
    )
    if not state.get("property"):
        state["property"] = sc.property_for(ctx.pb, project_id)
    repo.upsert(project_id, {"searchConsole": state})
