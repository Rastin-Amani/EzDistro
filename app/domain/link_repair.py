"""Deterministic internal-link repair planner + applier (pure, no I/O).

What this fixes, and what it refuses to fix:

- Moves a link that only lives in the trailing "Related" block into an existing
  sentence that already names the target. The matched phrase is wrapped
  verbatim — no prose is invented, rewritten or reordered.
- Unwraps links that are provably wrong without changing a character of text:
  confirmed 404s, duplicate targets, heading links, over-density.
- Reports, but never auto-applies, the cases that need a human or an LLM:
  "click here" anchors, wrong targets, unknown internal URLs, external
  citations and targets whose sentence does not exist (R8).

The plan is computed against absolute offsets, and re-running it on its own
output must produce zero operations. Tests assert that idempotency.
"""

from __future__ import annotations

import html as _html
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from app.domain.link_audit import (
    Anchor,
    AuditOptions,
    AuditResult,
    LinkTarget,
    audit,
    link_phrases,
    normalize_href,
    paragraph_similarity,
    phrase_hit,
    site_host,
    text_segments,
    visible_text,
)

# Code defaults, overridable per project (the audit job reads project settings).
MAX_LINKS_PER_PARAGRAPH = 1
MAX_LINKS_PER_ARTICLE = 4
MIN_PARAGRAPH_CHARS = 80
KEEP_RELATED_MAX = 3

AUTO_UNWRAP_CODES = {"R5", "R7", "R10", "R11"}


@dataclass(frozen=True)
class RepairOptions:
    max_per_paragraph: int = MAX_LINKS_PER_PARAGRAPH
    max_per_article: int = MAX_LINKS_PER_ARTICLE
    min_paragraph_chars: int = MIN_PARAGRAPH_CHARS
    keep_related_max: int = KEEP_RELATED_MAX


@dataclass
class RepairPlan:
    operations: list[dict[str, Any]] = field(default_factory=list)
    issues: list[dict[str, Any]] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)
    checked_links: int = 0
    placed_links: int = 0
    inline_links: int = 0
    related_links: int = 0
    coverage_before: bool = False
    coverage_after: bool = False
    needs_review: bool = False
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "operations": self.operations,
            "issues": self.issues,
            "counts": self.counts,
            "checkedLinks": self.checked_links,
            "placedLinks": self.placed_links,
            "inlineLinks": self.inline_links,
            "relatedLinks": self.related_links,
            "coverageBefore": self.coverage_before,
            "coverageAfter": self.coverage_after,
            "needsReview": self.needs_review,
            "reason": self.reason,
        }


def plan_repairs(
    html: str,
    inventory: Iterable[LinkTarget] = (),
    targets: Iterable[LinkTarget] = (),
    *,
    soft_targets: Iterable[LinkTarget] = (),
    article_url: str = "",
    dead_urls: Iterable[str] = (),
    options: RepairOptions | None = None,
) -> RepairPlan:
    """Compute text-preserving link operations for one article body."""
    options = options or RepairOptions()
    inventory = list(inventory)
    dead = frozenset(normalize_href(url, article_url) for url in dead_urls)
    audit_result = audit(
        html,
        article_url=article_url,
        inventory=inventory,
        outline_links=targets,
        options=AuditOptions(
            dead_urls=dead,
            max_links_per_paragraph=options.max_per_paragraph,
            max_links_per_article=options.max_per_article,
        ),
    )
    operations: list[dict[str, Any]] = []
    needs_review = audit_result.needs_review
    base_url = article_url

    by_url: dict[str, LinkTarget] = {}
    for target in inventory:
        key = normalize_href(target.url, base_url)
        if key:
            by_url.setdefault(key, target)

    # ---- resolve targets that need a link -------------------------------- #
    related_anchors = [anchor for anchor in audit_result.anchors if anchor.in_related]
    # A target can also be linked from a body list or blockquote. That copy is
    # not contextual, so it must not satisfy placement, but it does make a
    # second copy in the Related block a duplicate the read-back would reject.
    body_hrefs = {
        normalize_href(anchor.href, base_url)
        for anchor in audit_result.anchors
        if not anchor.in_related
    }
    wanted: list[tuple[LinkTarget, str]] = []  # (target, preferred href)
    seen: set[str] = set()
    for anchor in related_anchors:
        key = normalize_href(anchor.href, base_url)
        if not key or key in dead or key in body_hrefs or key in seen:
            continue
        target = by_url.get(key) or LinkTarget(
            url=anchor.href, title=anchor.text, keyword=anchor.text
        )
        wanted.append((target, anchor.href))
        seen.add(key)
    for target in targets:
        key = normalize_href(target.url, base_url)
        if not key or key in dead or key in body_hrefs or key in seen:
            continue
        wanted.append((target, target.url))
        seen.add(key)
    # Soft targets are suggestions (lexical candidates): place when the prose
    # already names them, never report them as a missing promised link.
    for target in soft_targets:
        key = normalize_href(target.url, base_url)
        if not key or key in dead or key in body_hrefs or key in seen:
            continue
        wanted.append((target, target.url))
        seen.add(key)

    # ---- place links in existing paragraphs ------------------------------- #
    used_paragraphs: set[int] = set()
    placed_hrefs: set[str] = set()
    slots = max(0, int(options.max_per_article) - audit_result.inline_links)
    for target, href in wanted:
        if slots <= 0:
            break
        match = _best_paragraph(html, audit_result, target, used_paragraphs, options)
        if match is None:
            continue
        paragraph_index, start, end, raw = match
        operations.append(
            {
                "op": "wrap",
                "href": _html.escape(href, quote=True),
                "anchor": raw,
                "paragraphIndex": paragraph_index,
                "from": start,
                "to": end,
            }
        )
        used_paragraphs.add(paragraph_index)
        placed_hrefs.add(normalize_href(href, base_url))
        slots -= 1

    # ---- resolve the Related block --------------------------------------- #
    block_ops, block_review = _plan_related_block(
        html,
        audit_result,
        related_anchors,
        placed_hrefs | body_hrefs,
        dead,
        base_url,
        options,
    )
    operations.extend(block_ops)
    needs_review = needs_review or block_review

    # ---- deterministic unwraps ------------------------------------------- #
    seen_spans: set[tuple[int, int]] = set()
    for issue in audit_result.issues:
        if issue.code not in AUTO_UNWRAP_CODES:
            continue
        if issue.start <= 0 and issue.end <= 0:
            continue
        span = (issue.start, issue.end)
        if span in seen_spans:
            continue
        # Related-block links are handled (kept or removed) by the block op.
        related = any(
            anchor.start == issue.start and anchor.in_related for anchor in related_anchors
        )
        if related:
            continue
        seen_spans.add(span)
        operations.append(
            {
                "op": "unwrap",
                "href": issue.href,
                "anchor": issue.anchor,
                "start": issue.start,
                "end": issue.end,
                "innerStart": issue.inner_start,
                "innerEnd": issue.inner_end,
                "reason": issue.code,
            }
        )

    operations.sort(key=lambda op: int(op.get("from", op.get("start", 0))))
    coverage_after = bool(audit_result.inline_links + len(placed_hrefs))
    return RepairPlan(
        operations=operations,
        issues=[issue.to_dict() for issue in audit_result.issues],
        counts=dict(audit_result.counts),
        checked_links=len(audit_result.anchors),
        placed_links=len(placed_hrefs),
        inline_links=audit_result.inline_links,
        related_links=audit_result.related_links,
        coverage_before=audit_result.contextual,
        coverage_after=coverage_after,
        needs_review=needs_review,
        reason="" if operations else "no safe text-preserving repair",
    )


def _best_paragraph(
    html: str,
    audit_result: AuditResult,
    target: LinkTarget,
    used: set[int],
    options: RepairOptions,
) -> tuple[int, int, int, str] | None:
    phrases = link_phrases(target.keyword, target.title)
    if not phrases:
        return None
    internal_in_paragraph = {
        anchor.paragraph_index
        for anchor in audit_result.anchors
        if anchor.paragraph_index >= 0
        and not anchor.in_related
        and anchor.href
        and _is_internal(anchor.href, audit_result.article_url)
    }
    consumed: list[tuple[int, int, float, str, int, int]] = []
    for index, (start, end) in enumerate(audit_result.paragraphs):
        if index in used or index in internal_in_paragraph:
            continue
        paragraph = html[start:end]
        if len(visible_text(paragraph)) < options.min_paragraph_chars:
            continue
        for segment_start, segment_end in text_segments(html, start, end):
            if _inside_any_anchor(audit_result, segment_start, segment_end):
                continue
            segment = html[segment_start:segment_end]
            hit = phrase_hit(segment, phrases)
            if hit is None:
                continue
            offset_start, offset_end, raw = hit
            consumed.append(
                (
                    offset_end - offset_start,
                    index,
                    paragraph_similarity(target, paragraph),
                    raw,
                    segment_start + offset_start,
                    segment_start + offset_end,
                )
            )
            break
    if not consumed:
        return None
    # Longest phrase first, then earliest paragraph, then best lexical match.
    consumed.sort(key=lambda item: (-item[0], item[1], -item[2]))
    _, index, _, raw, start, end = consumed[0]
    return index, start, end, raw


def _inside_any_anchor(result: AuditResult, start: int, end: int) -> bool:
    return any(anchor.start < end and anchor.end > start for anchor in result.anchors)


def _is_internal(href: str, article_url: str) -> bool:
    from app.domain.link_audit import is_internal_href

    return is_internal_href(href, site_host(article_url))


def _plan_related_block(
    html: str,
    result: AuditResult,
    related_anchors: list[Anchor],
    resolved: set[str],
    dead: frozenset[str],
    base_url: str,
    options: RepairOptions,
) -> tuple[list[dict[str, Any]], bool]:
    if not related_anchors:
        return [], False
    # The scan knows the exact block span; re-scan it cheaply from the result's
    # own anchors (kept on the audit result for callers).
    from app.domain.link_audit import scan

    parsed = scan(html)
    start, end = parsed.related_start, parsed.related_end
    if start is None or end is None:
        return [], False

    leftovers: list[Anchor] = []
    dropped = 0
    kept_keys: set[str] = set()
    for anchor in related_anchors:
        key = normalize_href(anchor.href, base_url)
        if key and key in dead:
            dropped += 1
            continue
        if key and key in resolved:
            dropped += 1
            continue
        if key in kept_keys:
            dropped += 1
            continue
        kept_keys.add(key)
        leftovers.append(anchor)

    kept = leftovers[: max(0, int(options.keep_related_max))]
    needs_review = bool(leftovers)
    if not dropped and len(kept) == len(leftovers):
        return [], False

    if not kept:
        return [{"op": "remove_related_block", "start": start, "end": end}], needs_review

    heading = _html.escape(parsed.related_heading or "Related")
    items = [_related_item_html(html, anchor, base_url) for anchor in kept]
    replacement = f"<h2>{heading}</h2>\n<ul>{''.join(items)}</ul>"
    return [
        {
            "op": "replace_related",
            "start": start,
            "end": end,
            "html": replacement,
        }
    ], needs_review


def _related_item_html(html: str, anchor: Anchor, base_url: str) -> str:
    del base_url
    if anchor.li_start >= 0 and anchor.li_end > anchor.li_start:
        return html[anchor.li_start : anchor.li_end]
    href = _html.escape(anchor.href, quote=True)
    text = _html.escape(anchor.text)
    return f'<li><a href="{href}">{text}</a></li>'


def apply_repairs(html: str, plan: RepairPlan | list[dict[str, Any]]) -> str:
    """Apply a plan's operations. Overlapping (stale) operations are skipped."""
    operations = plan.operations if isinstance(plan, RepairPlan) else list(plan)
    output = html or ""
    lowest = len(output) + 1
    for op in sorted(
        operations,
        key=lambda item: int(item.get("start", item.get("from", 0))),
        reverse=True,
    ):
        kind = str(op.get("op") or "")
        if kind == "wrap":
            start = int(op.get("from") or 0)
            end = int(op.get("to") or 0)
        else:
            start = int(op.get("start") or 0)
            end = int(op.get("end") or 0)
        if start < 0 or end < start or end > len(output) or end > lowest:
            continue
        if kind == "wrap":
            wrapper = f'<a href="{op.get("href") or ""}">{output[start:end]}</a>'
            output = output[:start] + wrapper + output[end:]
        elif kind == "unwrap":
            inner_start = int(op.get("innerStart") or 0)
            inner_end = int(op.get("innerEnd") or 0)
            if not (start <= inner_start <= inner_end <= end):
                continue
            output = output[:start] + output[inner_start:inner_end] + output[end:]
        elif kind in ("remove_related_block", "replace_related"):
            replacement = str(op.get("html") or "") if kind == "replace_related" else ""
            output = output[:start] + replacement + output[end:]
        else:
            continue
        lowest = start
    return output


def plan_is_empty(plan: RepairPlan) -> bool:
    return not plan.operations


def _demo() -> None:
    target = LinkTarget(
        url="https://site.test/gym-software", title="Gym software", keyword="gym software"
    )
    html = (
        "<h1>Title</h1>"
        "<p>Intro paragraph that is long enough to host an internal link about gym software for "
        "every modern club that wants to grow.</p>"
        '<h2>Related</h2><ul><li><a href="https://site.test/gym-software">gym software</a></li></ul>'
    )
    plan = plan_repairs(html, [target], article_url="https://site.test/post")
    assert plan.placed_links == 1
    repaired = apply_repairs(html, plan)
    assert '<a href="https://site.test/gym-software">gym software</a>' in repaired
    assert "<h2>Related</h2>" not in repaired
    second = plan_repairs(repaired, [target], article_url="https://site.test/post")
    assert second.operations == [], second.operations
    print("link_repair ok")


if __name__ == "__main__":
    _demo()
