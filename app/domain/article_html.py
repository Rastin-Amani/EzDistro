"""Article assembly — deterministic, clean semantic HTML.

The assembler:
- preserves section ordering
- generates H2 headings (deduplicated — no repeated heading text, including
  headings the model echoed inside a section body)
- sanitizes invalid HTML per section
- removes markdown fences
- normalizes whitespace
- preserves intended internal links (from the outline snapshot)
- NEVER adds arbitrary <br>/<hr> separators
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

from app.domain.chunker import word_count_from_html
from app.domain.sanitize import sanitize_html

_FENCE_RE = re.compile(r"```|~~~", re.MULTILINE)
_WS_RE = re.compile(r"[ \t]+")
_BLANK_RE = re.compile(r"\n{3,}")
_LEADING_HEADING_RE = re.compile(r"^\s*<h([1-6])[^>]*>(.*?)</h\1>", re.IGNORECASE | re.DOTALL)
_H2_RE = re.compile(r"(<h2[^>]*>)(.*?)(</h2>)", re.IGNORECASE | re.DOTALL)
_RELATED_BLOCK_RE = re.compile(
    r"\s*<h2[^>]*>\s*Related\s*</h2>\s*<ul>(.*?)</ul>\s*$",
    re.IGNORECASE | re.DOTALL,
)
_HREF_RE = re.compile(r'href="([^"]+)"', re.IGNORECASE)


def slugify(text: str, fallback: str = "post") -> str:
    """Unicode-aware slug: keep letters/digits, others → '-', lowercase."""
    if not text:
        return fallback
    text = unicodedata.normalize("NFKC", text.strip())
    text = text.replace("\u200c", "-")
    text = re.sub(r"[^\w-]+", "-", text, flags=re.UNICODE)
    text = re.sub(r"-{2,}", "-", text).strip("-")
    return (text or fallback).lower()[:120]


def normalize_article_html(raw: str) -> str:
    """Clean model output: strip fences, wrappers, collapse whitespace."""
    if not raw:
        return ""
    text = _FENCE_RE.sub("", raw)
    text = re.sub(r"<(html|body)[^>]*>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"</(html|body)>", "", text, flags=re.IGNORECASE)
    text = _WS_RE.sub(" ", text)
    text = _BLANK_RE.sub("\n\n", text)
    return text.strip()


def normalize_outline(raw: Any) -> dict[str, Any]:
    """Validate & normalize an LLM outline through pydantic schema validation.

    Never trusts the model: bad section/link entries are dropped, the slug is
    derived deterministically when missing, and the result is a frozen,
    immutable snapshot.
    """
    from app.domain.article_html import slugify as _slugify
    from app.schemas.llm import ArticleOutline

    try:
        outline = ArticleOutline.parse_llm(raw)
    except Exception as exc:
        raise ValueError(f"outline failed schema validation: {exc}") from exc

    slug = outline.slug or _slugify(outline.title)
    return {
        "title": outline.title,
        "slug": slug,
        "meta_description": outline.meta_description,
        "search_intent": outline.search_intent,
        "audience": outline.audience,
        "sections": [
            {
                "heading": s.heading,
                "content_brief": s.content_brief,
                "internal_links": [
                    {"title": link.title, "url": link.url, "anchor_text": link.anchor_text}
                    for link in s.internal_links
                ],
                "key": s.key or f"section-{i + 1}",
                "purpose": s.purpose,
                "reader_question": s.reader_question,
                "required_points": list(s.required_points),
                "entities": list(s.entities),
                "evidence": list(s.evidence),
            }
            for i, s in enumerate(outline.sections)
        ],
    }


def build_article_html(
    *,
    title: str,
    slug: str = "",
    sections: list[dict[str, str]],  # [{"heading", "content"}] in order
    internal_links: list[dict[str, str]] | None = None,  # [{"title","url","anchor_text"}]
    intro_paragraph: str = "",
    sanitize: bool = True,
) -> str:
    """Assemble the final article (h1 + optional intro + deduped h2 sections).

    Returns clean semantic HTML: <h1>, <p>, <h2>, <ul>, <a>. No decorative
    separators are added.

    ``sanitize`` defaults to True (safe for untrusted section content). Callers
    that pass already-sanitized content (e.g. the assembler, which receives
    section HTML sanitized when each section completed) should pass False to
    avoid re-sanitizing trusted data.
    """
    html, _needs_review = build_article_with_links(
        title=title,
        slug=slug,
        sections=sections,
        internal_links=internal_links,
        intro_paragraph=intro_paragraph,
        sanitize=sanitize,
    )
    return html


def build_article_with_links(
    *,
    title: str,
    slug: str = "",
    sections: list[dict[str, str]],
    internal_links: list[dict[str, str]] | None = None,
    intro_paragraph: str = "",
    sanitize: bool = True,
) -> tuple[str, bool]:
    """Assemble the article and place outline links inside existing sentences.

    The old assembler always appended a dump of every outline link under
    ``<h2>Related</h2>``; Google treats those as boilerplate and readers skip
    them. Links are now placed by the same deterministic planner the repair
    job uses. A link whose sentence does not exist cannot be placed without
    inventing prose, so at most three leftovers stay in a trailing list and the
    article is flagged for review instead of pretending it succeeded.
    """
    parts: list[str] = []
    parts.append(f"<h1>{_escape(title)}</h1>")
    if intro_paragraph and intro_paragraph.strip():
        parts.append(f"<p>{_escape(intro_paragraph.strip())}</p>")

    used_headings: dict[str, int] = {}
    for i, section in enumerate(sections, start=1):
        heading = normalize_article_html(section.get("heading") or "")
        if not heading:
            heading = f"Section {i}"
        raw = normalize_article_html(section.get("content") or "")
        content = sanitize_html(raw) if sanitize else raw
        # Models often echo the section heading as the first block of the body.
        # We render that heading ourselves, so keeping it prints the same <h2>
        # twice — and the article validator rejects the whole article
        # (`duplicate_heading`), a deterministic failure no retry can fix.
        content = _strip_repeated_leading_heading(content, heading)
        heading = _dedupe_heading(heading, used_headings)
        if not content:
            continue
        parts.append(f"<h2>{_escape(heading)}</h2>")
        parts.append(content)

    html = _dedupe_h2("\n".join(parts))
    return place_internal_links(html, internal_links or [])


def place_internal_links(html: str, internal_links: list[dict[str, str]]) -> tuple[str, bool]:
    """Place outline links inline; demote at most three leftovers + flag review."""
    from app.domain.link_audit import LinkTarget, normalize_href
    from app.domain.link_repair import apply_repairs, plan_repairs

    links = _valid_internal_links(internal_links)
    if not html or not links:
        return html, False

    target_hrefs = {normalize_href(link["url"]) for link in links}
    # A second placement pass (assemble → QA repair) must not stack a second
    # Related block; strip the one this function previously appended.
    html = _strip_own_related(html, target_hrefs)

    targets = [
        LinkTarget(
            url=link["url"],
            title=link["title"],
            keyword=link.get("anchor_text") or link["title"],
        )
        for link in links
    ]
    plan = plan_repairs(html, targets, targets)
    placed = apply_repairs(html, plan) if plan.operations else html
    placed_hrefs = {normalize_href(target.url) for target in targets}

    from app.domain.link_audit import audit

    after = audit(placed, inventory=targets)
    inline = {
        normalize_href(anchor.href)
        for anchor in after.anchors
        if anchor.paragraph_index >= 0 and not anchor.in_related
    }
    leftovers = [
        link
        for link in links
        if normalize_href(link["url"]) in placed_hrefs and normalize_href(link["url"]) not in inline
    ]
    if not leftovers:
        return placed, False

    keep = leftovers[:3]
    items = "".join(
        f'<li><a href="{_escape(link["url"])}" target="_blank" rel="noopener">'
        f"{_escape(link.get('anchor_text') or link['title'])}</a></li>"
        for link in keep
    )
    placed = f"{placed}\n<h2>Related</h2>\n<ul>{items}</ul>"
    return placed, True


def _strip_own_related(html: str, target_hrefs: set[str]) -> str:
    """Remove only the trailing Related block this assembler created.

    It is ours when every anchor targets a planned link; a genuine Related
    section pointing at other articles is left alone.
    """
    from app.domain.link_audit import normalize_href

    match = _RELATED_BLOCK_RE.search(html)
    if not match:
        return html
    hrefs = {normalize_href(value) for value in _HREF_RE.findall(match.group(1))}
    if hrefs and hrefs <= target_hrefs:
        return html[: match.start()]
    return html


def _heading_key(text: str) -> str:
    # Same normalization as ArticleValidator's duplicate-heading check: strip
    # tags, trim, lowercase. Dedupe is only a guarantee if the keys agree.
    return re.sub(r"<[^>]+>", "", text).strip().lower()


def _strip_repeated_leading_heading(content: str, heading: str) -> str:
    """Drop an opening heading in the body that repeats the section heading."""
    leading = _LEADING_HEADING_RE.match(content)
    if leading and _heading_key(leading.group(2)) == _heading_key(heading):
        return content[leading.end() :].lstrip()
    return content


def _dedupe_h2(html: str) -> str:
    """Guarantee unique H2 text in the final article.

    Section headings are already deduplicated when they are emitted; this pass
    covers H2s the model wrote *inside* section bodies (two sections can repeat
    the same subheading). Suffixes match `_dedupe_heading`'s `(2)` convention.
    """
    used: dict[str, int] = {}

    def replace(match: re.Match[str]) -> str:
        text = match.group(2)
        key = _heading_key(text)
        if not key:
            return match.group(0)
        count = used.get(key, 0) + 1
        used[key] = count
        if count == 1:
            return match.group(0)
        return f"{match.group(1)}{text} ({count}){match.group(3)}"

    return _H2_RE.sub(replace, html)


def _dedupe_heading(heading: str, used: dict[str, int]) -> str:
    key = heading.strip().lower()
    count = used.get(key, 0) + 1
    used[key] = count
    if count > 1:
        return f"{heading} ({count})"
    return heading


def _valid_internal_links(links: list[dict[str, str]]) -> list[dict[str, str]]:
    """Keep only valid, deduplicated internal links."""
    seen: set[str] = set()
    out: list[dict[str, str]] = []
    for link in links:
        url = str(link.get("url") or "").strip()
        if not url.startswith(("http://", "https://", "/")):
            continue
        key = url.rstrip("/")
        if key in seen:
            continue
        seen.add(key)
        out.append(
            {
                "title": str(link.get("title") or ""),
                "url": url,
                "anchor_text": str(link.get("anchor_text") or link.get("title") or ""),
            }
        )
    return out


def _escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def article_word_count(html: str) -> int:
    return word_count_from_html(html)
