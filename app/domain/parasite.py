"""Parasite domain: scope-first external promotion.

Parasite answers one question continuously: *what should this website publish
elsewhere next, why would that audience care, and which of our pages should the
reader visit?* It is the scope-first successor of the Distribution workspace:

- a campaign promotes a website, product, service or section — not one article;
- the planner owns target pages, platforms, formats and the publishing schedule;
- every piece carries a campaign-wide link plan (primary + supporting pages);
- publication is automatic where a connected platform API supports the format
  and stays a prepared draft (manual) everywhere else.

Facts first: catalog constraints are editorial research shipped in code; a
community or publication is never invented, and a missing research source makes
recommendations provisional instead of making them up.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import urlparse

from app.domain.distribution import normalize_url

SCOPE_TYPES = ("website", "product", "service", "section")
SCOPE_LABELS = {
    "website": "The whole website",
    "product": "A product",
    "service": "A service",
    "section": "A section of the website",
}
MODES = ("review_first", "automatic")
MODE_LABELS = {
    "review_first": "Review first",
    "automatic": "Automatic",
}

# Campaign status set (the legacy values stay valid on existing rows).
CAMPAIGN_STATUSES = ("active", "paused", "completed", "archived")

# Opportunity lifecycle. `scheduled`/`publishing`/`failed` are Parasite
# additions; `suggested`…`dismissed` are kept so old rows keep working.
STATUSES = (
    "suggested",
    "preparing",
    "ready",
    "scheduled",
    "publishing",
    "published",
    "failed",
    "dismissed",
)
OPEN_STATUSES = ("suggested", "preparing", "ready", "scheduled", "publishing", "failed")

PUBLISH_STATES = ("idle", "scheduled", "publishing", "published", "failed", "uncertain")
PAGE_KINDS = (
    "product",
    "service",
    "feature",
    "pricing",
    "comparison",
    "alternative",
    "use_case",
    "resource",
    "blog",
    "home",
    "other",
)
PAGE_KIND_LABELS = {
    "product": "Product",
    "service": "Service",
    "feature": "Feature",
    "pricing": "Pricing",
    "comparison": "Comparison",
    "alternative": "Alternative",
    "use_case": "Use case",
    "resource": "Resource",
    "blog": "Blog",
    "home": "Home",
    "other": "Other",
}
PAGE_SOURCES = ("sitemap", "internal_link", "wordpress", "article", "topic", "manual")
PAGE_STATUSES = ("published", "draft", "planned")

# How strongly each page kind deserves external promotion. Commercial and
# evaluation pages first; a blog archive is useful context, rarely the target.
PAGE_WEIGHTS = {
    "product": 1.0,
    "service": 0.98,
    "pricing": 0.95,
    "comparison": 0.92,
    "alternative": 0.9,
    "feature": 0.86,
    "use_case": 0.82,
    "resource": 0.7,
    "home": 0.6,
    "blog": 0.55,
    "other": 0.45,
}

LINK_PLACEHOLDER = "[[LINK]]"
_LINK_TOKEN = re.compile(r"\[\[LINK(?::(\d+))?\]\]")

_KIND_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("pricing", re.compile(r"pricing|plans?\b|cost|price")),
    ("comparison", re.compile(r"compare|comparison|vs\b|versus")),
    ("alternative", re.compile(r"alternatives?|competitors?")),
    ("feature", re.compile(r"features?\b|capabilit")),
    ("use_case", re.compile(r"use-cases?|solutions?|for-[a-z0-9-]+")),
    ("product", re.compile(r"products?\b|shop|store")),
    ("service", re.compile(r"services?\b|consult|agency")),
    ("resource", re.compile(r"resources?|guides?|templates?|tools?|downloads?")),
    ("blog", re.compile(r"blog|articles?|posts?|news|insights")),
)
_BLOG_PATH = re.compile(r"/(blog|articles?|posts?|news|insights)(/|$)")


def classify_page(url: str, title: str = "") -> str:
    """Best-effort page kind from the URL path (and title as a weak signal).

    Deterministic and conservative: an unclassifiable page is `other`, never a
    guess that would distort target-page selection.
    """
    path = (urlparse(url).path or "/").strip("/").lower()
    if not path:
        return "home"
    text = f"{path} {title.lower()}"
    for kind, pattern in _KIND_PATTERNS:
        if pattern.search(text):
            return kind
    if _BLOG_PATH.search("/" + path):
        return "blog"
    return "other"


def page_weight(kind: str) -> float:
    return PAGE_WEIGHTS.get(kind, 0.45)


def page_fingerprint(url: str) -> str:
    return hashlib.sha1(str(url).encode("utf-8")).hexdigest()[:40]  # noqa: S324 - key, not security


def primary_link_index() -> int:
    return 1


def link_token(index: int) -> str:
    return LINK_PLACEHOLDER if index <= 1 else f"[[LINK:{index}]]"


def normalize_links(raw: Any) -> list[dict[str, Any]]:
    """Normalize a planner/writer link list; order is preserved and stable."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for position, item in enumerate(list(raw or []), start=1):
        if isinstance(item, str):
            item = {"url": item}
        if not isinstance(item, dict):
            continue
        url = normalize_url(item.get("url"))
        anchor = str(item.get("anchor") or item.get("anchor_text") or "").strip()[:500]
        key = url or f"{anchor}:{position}"
        if key in seen:
            continue
        seen.add(key)
        include = item.get("include")
        out.append(
            {
                "index": len(out) + 1,
                "kind": "primary" if not out else str(item.get("kind") or "supporting"),
                "url": url,
                "anchor": anchor,
                "placement": str(item.get("placement") or "").strip()[:2000],
                "reason": str(item.get("reason") or "").strip()[:2000],
                "fallback": str(
                    item.get("fallback") or "Publish the contribution without this link."
                ).strip()[:2000],
                "pageId": str(item.get("pageId") or item.get("page_id") or ""),
                "label": str(item.get("label") or item.get("title") or "").strip()[:300],
                "include": include if isinstance(include, bool) else True,
                "resolved": bool(url),
                "pending": bool(url) is False,
                "reachable": item.get("reachable"),
            }
        )
    return out


def link_snippet(links: list[dict[str, Any]] | None) -> str:
    lines: list[str] = []
    for link in links or []:
        if not link.get("include", True):
            continue
        anchor = str(link.get("anchor") or "").strip()
        if not anchor:
            continue
        url = normalize_url(link.get("url"))
        lines.append(f"[{anchor}]({url})" if url else anchor)
    return "\n".join(lines)


def render_body(body: str, links: list[dict[str, Any]] | None) -> str:
    """Replace every link token in a draft.

    A resolved link becomes a Markdown link; an unresolved one becomes its
    anchor text, so a future URL is never written into publish-ready copy.
    """
    text = str(body or "")
    rows = list(links or [])

    def _replacement(match: re.Match[str]) -> str:
        index = int(match.group(1) or 1)
        if index < 1 or index > len(rows):
            return ""
        link = rows[index - 1]
        anchor = str(link.get("anchor") or "").strip()
        url = normalize_url(link.get("url"))
        if link.get("include", True) is False:
            return anchor
        return f"[{anchor}]({url})" if url and anchor else anchor

    text = _LINK_TOKEN.sub(_replacement, text)
    return text.strip()


def tokens_in(body: str) -> list[int]:
    return [int(match.group(1) or 1) for match in _LINK_TOKEN.finditer(body or "")]


def ensure_tokens(body: str, links: list[dict[str, Any]]) -> str:
    """Append missing link tokens so every planned link has a place in the copy."""
    text = str(body or "")
    present = set(tokens_in(text))
    missing = [
        link_token(int(link.get("index") or position))
        for position, link in enumerate(links, start=1)
        if link.get("include", True) and int(link.get("index") or position) not in present
    ]
    if missing:
        text = f"{text.rstrip()}\n\n" + "\n\n".join(missing)
    return text


def primary_url(links: list[dict[str, Any]] | None) -> str:
    for link in links or []:
        if link.get("include", True) and normalize_url(link.get("url")):
            return normalize_url(link.get("url"))
    return ""


def link_labels(links: list[dict[str, Any]] | None) -> str:
    return ", ".join(
        str(link.get("label") or link.get("anchor") or link.get("url") or "")
        for link in links or []
        if link.get("include", True)
    )


def fingerprint(
    *,
    project: str,
    campaign: str,
    platform_key: str,
    destination_name: str = "",
    destination_url: str = "",
    target_page: str = "",
    query: str = "",
) -> str:
    name = " ".join(str(destination_name or "").strip().lower().split())
    if not name:
        name = urlparse(normalize_url(destination_url)).netloc.lower().removeprefix("www.")
    normalized_query = " ".join(str(query or "").strip().lower().split())
    raw = (
        f"{project}|{campaign}|{platform_key}|{name or 'default'}|{target_page}|{normalized_query}"
    )
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()  # noqa: S324 - dedupe key, not security


def coverage(pages: list[dict[str, Any]], opportunities: list[dict[str, Any]]) -> dict[str, Any]:
    """Campaign-wide destination coverage, computed from real records only."""
    published: dict[str, int] = {}
    planned: dict[str, int] = {}
    for opportunity in opportunities:
        status = str(opportunity.get("status") or "")
        for link in list(opportunity.get("links") or []):
            url = normalize_url(link.get("url"))
            if not url or not link.get("include", True):
                continue
            if status == "published":
                published[url] = published.get(url, 0) + 1
            elif status != "dismissed":
                planned[url] = planned.get(url, 0) + 1

    supported: list[dict[str, Any]] = []
    upcoming: list[dict[str, Any]] = []
    under_covered: list[dict[str, Any]] = []
    unsuitable: list[dict[str, Any]] = []
    for page in pages:
        url = normalize_url(page.get("url"))
        if not url:
            continue
        row = {
            "url": url,
            "title": page.get("title") or url,
            "kind": page.get("kind") or "other",
            "publishedPieces": published.get(url, 0),
            "plannedPieces": planned.get(url, 0),
        }
        if not page.get("suitable", True):
            row["reason"] = page.get("reason") or "Not a useful link destination."
            unsuitable.append(row)
        elif published.get(url):
            supported.append(row)
        elif planned.get(url):
            upcoming.append(row)
        else:
            under_covered.append(row)
    return {
        "supported": supported,
        "upcoming": upcoming,
        "underCovered": under_covered,
        "unsuitable": unsuitable,
        "totals": {
            "pages": len(pages),
            "supported": len(supported),
            "upcoming": len(upcoming),
            "underCovered": len(under_covered),
            "unsuitable": len(unsuitable),
        },
    }


def scope_label(scope_type: str, scope_value: str) -> str:
    if scope_type == "website" or not str(scope_value or "").strip():
        return "The whole website"
    return f"{SCOPE_LABELS.get(scope_type, 'Scope')}: {str(scope_value).strip()}"[:300]


def account_capability(platform: Any, account: dict[str, Any] | None) -> dict[str, Any]:
    """What an account can actually do, from catalog + stored account type.

    `automatic` is true only for a connected account and a format the platform's
    documented API supports. Everything else stays an explicit manual step.
    """
    auto_formats = list(getattr(platform, "auto_formats", ()) or ())
    formats = list(getattr(platform, "formats", ()) or ())
    connected = bool(account and account.get("id") and account.get("enabled", True))
    return {
        "connected": connected,
        "automatic": connected and bool(auto_formats),
        "autoFormats": auto_formats if connected else [],
        "manualFormats": [fmt for fmt in formats if fmt not in auto_formats],
        "formats": formats,
        "apiVersion": getattr(platform, "api_version", ""),
        "apiSunset": getattr(platform, "api_sunset", ""),
        "costPerPost": getattr(platform, "cost_per_post", 0.0),
        "costPerPostWithLink": getattr(platform, "cost_per_post_with_link", 0.0),
        "canonicalSupport": getattr(platform, "canonical_support", False),
        "verification": getattr(platform, "verification", "none"),
        "policyNote": getattr(platform, "policy_note", ""),
        "linkOptIn": bool(getattr(platform, "link_opt_in", False)),
        "autoOptIn": bool(getattr(platform, "auto_opt_in", False)),
    }
