"""Deterministic refresh opportunities from Search Console evidence.

Every number here comes from ingested Search Console rows; the expected-CTR
table is an **internal heuristic**, never Google's data, and is labelled that
way in the evidence payload. Thresholds are project settings with documented
defaults. No LLM decides whether an opportunity exists.
"""

from __future__ import annotations

import datetime as dt
import html as _html
import re
from collections import defaultdict
from typing import Any
from urllib.parse import urlsplit

from app.repositories.articles import ArticleRepo
from app.repositories.jobs import pb_dt
from app.repositories.projects import ProjectSettingsRepo
from app.repositories.search_console import OpportunityRepo, SearchPerformanceRepo

# Internal heuristic only: rough CTR by top-10 position. Used solely to decide
# whether a page is *far* below the norm, never shown as a Google metric.
CTR_BENCHMARK: tuple[tuple[int, float], ...] = (
    (1, 0.25),
    (2, 0.15),
    (3, 0.11),
    (4, 0.08),
    (5, 0.06),
    (6, 0.05),
    (7, 0.04),
    (8, 0.035),
    (9, 0.03),
    (10, 0.025),
)

_TAG_RE = re.compile(r"<[^>]+>")


def benchmark_ctr(position: float) -> float:
    """Expected CTR at a position — an internal heuristic, not Google data."""
    if position <= 0:
        return 0.0
    for limit, value in CTR_BENCHMARK:
        if position <= limit:
            return value
    return 0.01


def page_key(url: str) -> str:
    """Trailing-slash/host-case-insensitive page identity."""
    raw = (url or "").strip()
    if not raw:
        return ""
    parsed = urlsplit(raw if "://" in raw else f"https://{raw}")
    host = parsed.netloc.lower()
    path = parsed.path or "/"
    return f"{host}{path}".rstrip("/")


def _day(value: Any) -> str:
    return str(value or "")[:10]


def _pb_day(value: dt.date) -> str:
    return pb_dt(dt.datetime(value.year, value.month, value.day, tzinfo=dt.UTC))


def _title_and_h2s(article: dict[str, Any]) -> str:
    html = str(article.get("finalHtml") or "")
    headings = " ".join(
        _html.unescape(_TAG_RE.sub(" ", match))
        for match in re.findall(r"<h2\b[^>]*>(.*?)</h2>", html, re.DOTALL | re.IGNORECASE)
    )
    return f"{article.get('title') or ''} {headings}".casefold()


def _query_present(query: str, haystack: str) -> bool:
    normalized = re.sub(r"\s+", " ", query or "").strip().casefold()
    if not normalized:
        return True
    return normalized in re.sub(r"\s+", " ", haystack)


def _aggregate(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
    totals: dict[str, dict[str, float]] = defaultdict(
        lambda: {"clicks": 0.0, "impressions": 0.0, "position_weighted": 0.0}
    )
    for row in rows:
        key = page_key(str(row.get("page") or ""))
        if not key:
            continue
        clicks = float(row.get("clicks") or 0)
        impressions = float(row.get("impressions") or 0)
        position = float(row.get("position") or 0)
        bucket = totals[key]
        bucket["clicks"] += clicks
        bucket["impressions"] += impressions
        bucket["position_weighted"] += position * impressions
    out: dict[str, dict[str, float]] = {}
    for key, bucket in totals.items():
        impressions = bucket["impressions"]
        clicks = bucket["clicks"]
        out[key] = {
            "clicks": clicks,
            "impressions": impressions,
            "ctr": (clicks / impressions) if impressions else 0.0,
            "position": (bucket["position_weighted"] / impressions) if impressions else 0.0,
        }
    return out


def _article_map(pb: Any, project_id: str) -> dict[str, dict[str, Any]]:
    rows = ArticleRepo(pb).list_all(
        filter=f'project="{project_id}" && status="published"',
        fields="id,title,finalHtml,wordpressUrl,wordpressPostId",
    )
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = page_key(str(row.get("wordpressUrl") or ""))
        if key:
            out[key] = row
    return out


def _severity(impressions: float, *, high_at: float = 1000.0) -> str:
    return "high" if impressions >= high_at else "medium"


def detect_opportunities(
    pb: Any,
    project_id: str,
    period_start: dt.date,
    period_end: dt.date,
) -> dict[str, int]:
    """Create/refresh opportunities for one ingestion window.

    Returns a count per kind. Safe to run repeatedly: the unique
    `(article, kind, periodEnd)` key means the same evidence updates a row
    instead of duplicating it, and a dismissed row stays dismissed.
    """
    settings = ProjectSettingsRepo(pb).get_for_project(project_id)
    config = dict(settings.get("opportunities") or {})
    ctr_gap_impressions = float(config.get("ctrGapImpressions", 100))
    ctr_gap_position = float(config.get("ctrGapPosition", 10))
    striking_impressions = float(config.get("strikingImpressions", 50))
    striking_clicks = float(config.get("strikingClicks", 1))
    mismatch_impressions = float(config.get("queryMismatchImpressions", 30))
    decay_ratio = float(config.get("decayClicksRatio", 0.7))
    decay_tolerance = float(config.get("decayImpressionsTolerance", 0.2))
    decay_min_clicks = float(config.get("decayMinClicks", 10))
    cannibal_position = float(config.get("cannibalizationPosition", 20))

    perf_repo = SearchPerformanceRepo(pb)
    current_rows = perf_repo.list_for_project(
        project_id, start=_pb_day(period_start), end=_pb_day(period_end)
    )
    prior_start = period_start - dt.timedelta(days=28)
    prior_end = period_start - dt.timedelta(days=1)
    prior_rows = perf_repo.list_for_project(
        project_id, start=_pb_day(prior_start), end=_pb_day(prior_end)
    )
    current = _aggregate(current_rows)
    prior = _aggregate(prior_rows)
    articles = _article_map(pb, project_id)
    if not articles:
        return {}

    from app.repositories.search_console import SearchQueryRepo

    query_repo = SearchQueryRepo(pb)
    query_rows = query_repo.list_all(
        filter=(
            f'project="{project_id}" && windowStart>="{_pb_day(period_start)}" '
            f'&& windowEnd<="{_pb_day(period_end)}"'
        ),
        sort="-impressions",
    )
    queries_by_page: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in query_rows:
        key = page_key(str(row.get("page") or ""))
        if key:
            queries_by_page[key].append(row)

    opportunities = OpportunityRepo(pb)
    counts: dict[str, int] = defaultdict(int)
    period_start_text = period_start.isoformat()
    period_end_text = period_end.isoformat()

    def record(
        article: dict[str, Any],
        kind: str,
        severity: str,
        evidence: dict[str, Any],
        proposed: dict[str, Any],
    ) -> None:
        opportunities.upsert_open(
            project=project_id,
            article=str(article["id"]),
            kind=kind,
            severity=severity,
            evidence={**evidence, "period": {"start": period_start_text, "end": period_end_text}},
            period_start=period_start_text,
            period_end=period_end_text,
            proposed_change=proposed,
        )
        counts[kind] += 1

    for key, metrics in current.items():
        article = articles.get(key)
        if not article:
            continue
        impressions = metrics["impressions"]
        clicks = metrics["clicks"]
        position = metrics["position"]
        ctr = metrics["ctr"]
        page_queries = queries_by_page.get(key, [])
        top_query = page_queries[0] if page_queries else {}
        evidence = {
            "page": article.get("wordpressUrl") or key,
            "clicks": round(clicks, 2),
            "impressions": round(impressions, 2),
            "ctr": round(ctr, 4),
            "position": round(position, 2),
        }

        if (
            impressions >= ctr_gap_impressions
            and 0 < position <= ctr_gap_position
            and ctr < 0.5 * benchmark_ctr(position)
        ):
            benchmark = benchmark_ctr(position)
            record(
                article,
                "ctr_gap",
                _severity(impressions, high_at=ctr_gap_impressions * 4),
                {
                    **evidence,
                    "benchmarkCtr": benchmark,
                    "benchmarkNote": "internal heuristic, not Google data",
                    "topQuery": str(top_query.get("query") or ""),
                },
                {
                    "action": "rewrite_metadata",
                    "targets": ["title", "metaDescription"],
                    "topQuery": str(top_query.get("query") or ""),
                },
            )

        if (
            4 <= position <= 15
            and impressions >= striking_impressions
            and clicks <= striking_clicks
        ):
            record(
                article,
                "striking_distance",
                "high" if position <= 8 and impressions >= striking_impressions * 4 else "medium",
                {**evidence, "topQuery": str(top_query.get("query") or "")},
                {
                    "action": "add_section",
                    "query": str(top_query.get("query") or ""),
                    "reason": "ranks near the first page but earns almost no clicks",
                },
            )

        haystack = _title_and_h2s(article)
        for query_row in page_queries:
            query = str(query_row.get("query") or "")
            if not query or float(query_row.get("impressions") or 0) < mismatch_impressions:
                continue
            if _query_present(query, haystack):
                continue
            record(
                article,
                "query_mismatch",
                "medium",
                {
                    **evidence,
                    "query": query,
                    "queryImpressions": round(float(query_row.get("impressions") or 0), 2),
                    "queryClicks": round(float(query_row.get("clicks") or 0), 2),
                    "queryPosition": round(float(query_row.get("position") or 0), 2),
                },
                {
                    "action": "new_section",
                    "query": query,
                    "reason": "a real query earns impressions but the page never names it",
                },
            )
            break  # one mismatch per page per period is enough to act on

        before = prior.get(key)
        if before and before["clicks"] >= decay_min_clicks:
            click_ratio = clicks / before["clicks"] if before["clicks"] else 1.0
            impression_drift = (
                abs(impressions - before["impressions"]) / before["impressions"]
                if before["impressions"]
                else 1.0
            )
            if click_ratio <= decay_ratio and impression_drift <= decay_tolerance:
                record(
                    article,
                    "decay",
                    "high" if click_ratio <= decay_ratio * 0.7 else "medium",
                    {
                        **evidence,
                        "priorClicks": round(before["clicks"], 2),
                        "priorImpressions": round(before["impressions"], 2),
                        "clickRatio": round(click_ratio, 3),
                        "impressionDrift": round(impression_drift, 3),
                    },
                    {
                        "action": "refresh_sections",
                        "reason": "clicks fell while impressions held steady",
                    },
                )

    # Cannibalisation: one query, two or more of our own pages in the top 20.
    by_query: dict[str, list[tuple[str, dict[str, Any], dict[str, Any]]]] = defaultdict(list)
    for key, rows in queries_by_page.items():
        article = articles.get(key)
        if not article:
            continue
        for row in rows:
            query = str(row.get("query") or "").strip()
            position = float(row.get("position") or 0)
            if query and 0 < position <= cannibal_position:
                by_query[query.casefold()].append((key, row, article))
    for query, entries in by_query.items():
        pages = {entry[0] for entry in entries}
        if len(pages) < 2:
            continue
        competitors = sorted(
            {str(entry[1].get("page") or "") for entry in entries if entry[1].get("page")}
        )
        for key, row, article in entries:
            record(
                article,
                "cannibalization",
                "medium",
                {
                    "page": row.get("page") or key,
                    "query": row.get("query") or query,
                    "queryImpressions": round(float(row.get("impressions") or 0), 2),
                    "queryClicks": round(float(row.get("clicks") or 0), 2),
                    "queryPosition": round(float(row.get("position") or 0), 2),
                    "competitors": competitors,
                },
                {
                    "action": "merge_or_differentiate",
                    "query": row.get("query") or query,
                    "competitors": competitors,
                },
            )

    return dict(counts)
