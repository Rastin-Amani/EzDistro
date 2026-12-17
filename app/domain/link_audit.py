"""Read-only internal-link audit (pure, no I/O).

The audit parses ``finalHtml`` once with an offset-preserving tag scanner — not
a DOM re-serialise — so bytes, entities and non-ASCII anchors stay untouched.
It classifies every anchor with the rule codes from the implementation plan
(R1…R11) and reports the only number worth optimising: contextual coverage,
i.e. how many articles carry an internal link inside a paragraph.

Nothing in this module writes. ``plan_repairs`` in ``link_repair`` consumes the
same scan, which keeps audit and repair from ever disagreeing about a document.
"""

from __future__ import annotations

import html as _html
import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Any
from urllib.parse import urljoin, urlsplit, urlunsplit

from app.domain.keywords import content_tokens, similarity

# Headings that are really a taxonomy dump, not prose (Gutenberg has the same
# special case in ``app/domain/gutenberg.py``).
RELATED_RE = re.compile(
    r"^(related(\s+(articles?|posts?|reading))?|further reading|read (next|more)|"
    r"you might also like|see also)\b",
    re.IGNORECASE,
)

VOID_TAGS = {
    "area",
    "base",
    "br",
    "col",
    "embed",
    "hr",
    "img",
    "input",
    "link",
    "meta",
    "param",
    "source",
    "track",
    "wbr",
}
HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
BLOCK_TEXT_TAGS = ("p", "figcaption")

# A target phrase must be specific enough to read as an anchor, never a random
# two-word fragment that happens to occur in unrelated prose.
MIN_PHRASE_WORDS = 2
MIN_PHRASE_CHARS = 8

ATTR_RE = re.compile(
    r"""([:\w-]+)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s>]+))""",
    re.UNICODE,
)
TAG_NAME_RE = re.compile(r"^</?\s*([a-zA-Z][\w:-]*)", re.UNICODE)
TAG_TEXT_RE = re.compile(r"<[^>]+>", re.DOTALL)
WS_RE = re.compile(r"\s+")

CODE_LABELS = {
    "R1": "related_block",
    "R2": "inline_ok",
    "R3": "anchor_mismatch",
    "R4": "wrong_target",
    "R5": "dead_internal",
    "R6": "unknown_internal",
    "R7": "duplicate_href",
    "R8": "orphan_target",
    "R9": "external_in_place",
    "R10": "density",
    "R11": "heading_link",
}


# ---------------------------------------------------------------------------
# Data model
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class LinkTarget:
    """One page a link may point at (the published inventory)."""

    url: str
    title: str = ""
    keyword: str = ""
    post_id: int = 0


@dataclass(frozen=True)
class Anchor:
    href: str
    text: str
    start: int
    end: int
    inner_start: int
    inner_end: int
    paragraph_index: int = -1
    paragraph_start: int = 0
    paragraph_end: int = 0
    ancestors: tuple[str, ...] = ()
    in_heading: bool = False
    in_related: bool = False
    li_start: int = -1
    li_end: int = -1


@dataclass(frozen=True)
class LinkIssue:
    code: str
    href: str
    anchor: str
    message: str
    start: int = 0
    end: int = 0
    inner_start: int = 0
    inner_end: int = 0
    paragraph_index: int = -1
    suggested_href: str = ""

    @property
    def kind(self) -> str:
        return CODE_LABELS.get(self.code, self.code)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "kind": self.kind,
            "href": self.href,
            "anchor": self.anchor,
            "message": self.message,
            "start": self.start,
            "end": self.end,
            "innerStart": self.inner_start,
            "innerEnd": self.inner_end,
            "paragraphIndex": self.paragraph_index,
            "suggestedHref": self.suggested_href,
        }


@dataclass
class AuditResult:
    article_url: str = ""
    anchors: list[Anchor] = field(default_factory=list)
    issues: list[LinkIssue] = field(default_factory=list)
    paragraphs: list[tuple[int, int]] = field(default_factory=list)
    inline_links: int = 0
    related_links: int = 0
    contextual: bool = False
    inventory: list[LinkTarget] = field(default_factory=list)
    missing_targets: list[LinkTarget] = field(default_factory=list)
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def issue_count(self) -> int:
        return len([issue for issue in self.issues if issue.code != "R2"])

    @property
    def needs_review(self) -> bool:
        return any(issue.code in {"R3", "R4", "R8", "R9", "R6"} for issue in self.issues) or bool(
            self.missing_targets
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "articleUrl": self.article_url,
            "anchors": [
                {
                    "href": anchor.href,
                    "text": anchor.text,
                    "start": anchor.start,
                    "end": anchor.end,
                    "paragraphIndex": anchor.paragraph_index,
                    "inRelated": anchor.in_related,
                    "inHeading": anchor.in_heading,
                }
                for anchor in self.anchors
            ],
            "issues": [issue.to_dict() for issue in self.issues],
            "inlineLinks": self.inline_links,
            "relatedLinks": self.related_links,
            "contextual": self.contextual,
            "counts": dict(self.counts),
        }


# ---------------------------------------------------------------------------
# Small pure helpers shared with the repair engine
# ---------------------------------------------------------------------------
def visible_text(html: str) -> str:
    """Readable text of a fragment, entity-decoded and whitespace-normalised."""
    return WS_RE.sub(" ", _html.unescape(TAG_TEXT_RE.sub(" ", html or ""))).strip()


def normalize_href(href: str, base_url: str = "") -> str:
    """Canonical comparison key: no query, fragment or trailing slash."""
    raw = _html.unescape(str(href or "")).strip()
    if not raw or raw.startswith("#"):
        return ""
    if base_url:
        raw = urljoin(base_url, raw)
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    netloc = parts.netloc.lower()
    path = parts.path.rstrip("/") or "/"
    if not scheme and not netloc:
        # Relative path that could not be joined (no site URL configured).
        return path
    return urlunsplit((scheme, netloc, path, "", ""))


def site_host(url: str) -> str:
    try:
        return urlsplit(url or "").netloc.lower()
    except ValueError:
        return ""


def is_internal_href(href: str, host: str) -> bool:
    raw = _html.unescape(str(href or "")).strip()
    if not raw or raw.startswith(("#", "mailto:", "tel:", "javascript:")):
        return False
    if raw.startswith(("/", "./", "../")):
        return True
    return bool(host) and site_host(raw) == host


def link_phrases(keyword: str, title: str) -> list[str]:
    """Anchors to look for, most specific first.

    A long-tail keyword ("how to automate content creation with ai") almost
    never appears verbatim in another article, so matching only the full keyword
    and title is why most inbound-link jobs linked nothing. The keyword's word
    runs still appear ("automate content creation"), so those are tried too —
    longest run first, and never a run shorter than 8 characters.

    Lives in the domain layer so both audit/repair and the existing inbound
    link builder use the exact same phrase set.
    """
    bases = [keyword, title.split("|", 1)[-1] if "|" in title else title]
    phrases: list[str] = []
    for base in bases:
        base = (base or "").strip()
        if base and base not in phrases:
            phrases.append(base)
        words = content_tokens(base)
        for size in (4, 3, 2):
            for start in range(len(words) - size + 1):
                phrase = " ".join(words[start : start + size])
                if len(phrase) >= MIN_PHRASE_CHARS and phrase not in phrases:
                    phrases.append(phrase)
    return [phrase for phrase in phrases if _specific_enough(phrase)]


def _specific_enough(phrase: str) -> bool:
    words = content_tokens(phrase)
    return len(words) >= MIN_PHRASE_WORDS and len(phrase) >= MIN_PHRASE_CHARS


def target_for_href(
    href: str, inventory: Iterable[LinkTarget], *, base_url: str = ""
) -> LinkTarget | None:
    key = normalize_href(href, base_url)
    if not key:
        return None
    for target in inventory:
        if normalize_href(target.url, base_url) == key:
            return target
    return None


def anchor_key(text: str) -> str:
    return " ".join(content_tokens(text))


# ---------------------------------------------------------------------------
# Scanner
# ---------------------------------------------------------------------------
@dataclass
class _Element:
    tag: str
    start: int
    content_start: int
    end: int
    content_end: int
    ancestors: tuple[str, ...]
    li_start: int = -1
    li_end: int = -1


@dataclass
class _Scan:
    html: str
    elements: list[_Element]
    anchors: list[Anchor]
    paragraphs: list[tuple[int, int]]
    related_start: int | None = None
    related_end: int | None = None
    related_heading: str = ""
    related_items: list[tuple[int, int]] = field(default_factory=list)


def _iter_tags(html: str) -> Iterable[tuple[int, int, str]]:
    """Yield (start, end, raw_tag) with quote-aware ``>`` handling."""
    i = 0
    length = len(html)
    while i < length:
        lt = html.find("<", i)
        if lt < 0:
            return
        if html.startswith("<!--", lt):
            close = html.find("-->", lt + 4)
            if close < 0:
                return
            i = close + 3
            continue
        j = lt + 1
        quote = ""
        while j < length:
            char = html[j]
            if quote:
                if char == quote:
                    quote = ""
            elif char in "\"'":
                quote = char
            elif char == ">":
                break
            j += 1
        if j >= length:
            return
        yield lt, j + 1, html[lt : j + 1]
        i = j + 1


def _attrs(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for match in ATTR_RE.finditer(raw):
        value = match.group(2) or match.group(3) or match.group(4) or ""
        out[match.group(1).lower()] = _html.unescape(value)
    return out


def scan(html: str) -> _Scan:
    """Offset-preserving tokenisation of article HTML (tolerant of bad markup)."""
    html = html or ""
    elements: list[_Element] = []
    stack: list[int] = []
    paragraphs: list[tuple[int, int]] = []
    paragraph_stack: list[tuple[int, int]] = []
    open_anchors: list[int] = []
    anchors: list[Anchor] = []

    for start, end, raw in _iter_tags(html):
        name_match = TAG_NAME_RE.match(raw)
        if not name_match:
            continue
        tag = name_match.group(1).lower()
        closing = raw.startswith("</")
        self_closing = raw.rstrip().endswith("/>")

        if closing:
            index = -1
            while stack:
                candidate = stack.pop()
                if elements[candidate].tag == tag:
                    index = candidate
                    break
                elements[candidate].end = end
                elements[candidate].content_end = start
            if tag in BLOCK_TEXT_TAGS and paragraph_stack:
                element_index, paragraph_index = paragraph_stack.pop()
                paragraphs[paragraph_index] = (elements[element_index].content_start, start)
            if tag == "a" and open_anchors:
                anchor_index = open_anchors.pop()
                element = elements[anchor_index]
                element.end = end
                element.content_end = start
                anchors.append(
                    _make_anchor(
                        html,
                        element,
                        paragraph_index=_paragraph_for(elements, paragraphs, element.start),
                        paragraphs=paragraphs,
                        heading=_had_heading(element.ancestors),
                    )
                )
            elif index >= 0:
                elements[index].end = end
                elements[index].content_end = start
            continue

        element = _Element(
            tag=tag,
            start=start,
            content_start=end,
            end=end if (self_closing or tag in VOID_TAGS) else len(html),
            content_end=end if (self_closing or tag in VOID_TAGS) else len(html),
            ancestors=tuple(elements[i].tag for i in stack),
            li_start=_nearest_li(elements, stack)[0],
            li_end=_nearest_li(elements, stack)[1],
        )
        index = len(elements)
        elements.append(element)

        if tag in BLOCK_TEXT_TAGS and not self_closing:
            paragraph_stack.append((index, len(paragraphs)))
            paragraphs.append((end, len(html)))
        if tag == "a" and not self_closing:
            open_anchors.append(index)
        if tag not in VOID_TAGS and not self_closing:
            stack.append(index)

    # Close anything the document left open; never drop a link because of it.
    for index in reversed(stack):
        elements[index].end = len(html)
        elements[index].content_end = len(html)
    for anchor_index in open_anchors:
        element = elements[anchor_index]
        element.end = len(html)
        element.content_end = len(html)
        anchors.append(
            _make_anchor(
                html,
                element,
                paragraph_index=_paragraph_for(elements, paragraphs, element.start),
                paragraphs=paragraphs,
                heading=_had_heading(element.ancestors),
            )
        )
    anchors.sort(key=lambda a: a.start)

    for i, anchor in enumerate(anchors):
        li_start, li_end = _enclosing_li(elements, anchor.start)
        if li_start != anchor.li_start or li_end != anchor.li_end:
            anchors[i] = replace(anchor, li_start=li_start, li_end=li_end)

    result = _Scan(html=html, elements=elements, anchors=anchors, paragraphs=paragraphs)
    _mark_related(result)
    return result


def _nearest_li(elements: list[_Element], stack: list[int]) -> tuple[int, int]:
    for index in reversed(stack):
        element = elements[index]
        if element.tag == "li":
            return element.start, element.end
    return -1, -1


def _enclosing_li(elements: list[_Element], offset: int) -> tuple[int, int]:
    for element in elements:
        if element.tag == "li" and element.start <= offset < element.end:
            return element.start, element.end
    return -1, -1


def _had_heading(ancestors: tuple[str, ...]) -> bool:
    return any(tag in HEADING_TAGS or tag == "figcaption" for tag in ancestors)


def _paragraph_for(elements: list[_Element], paragraphs: list[tuple[int, int]], offset: int) -> int:
    del elements
    for index, (start, end) in enumerate(paragraphs):
        if start <= offset < end:
            return index
    return -1


def _make_anchor(
    html: str,
    element: _Element,
    *,
    paragraph_index: int,
    paragraphs: list[tuple[int, int]],
    heading: bool,
) -> Anchor:
    inner = html[element.content_start : element.content_end]
    text = visible_text(inner)
    paragraph_start, paragraph_end = (
        paragraphs[paragraph_index] if 0 <= paragraph_index < len(paragraphs) else (0, 0)
    )
    href = _attrs(html[element.start : element.content_start]).get("href", "")
    return Anchor(
        href=href,
        text=text,
        start=element.start,
        end=element.end,
        inner_start=element.content_start,
        inner_end=element.content_end,
        paragraph_index=paragraph_index,
        paragraph_start=paragraph_start,
        paragraph_end=paragraph_end,
        ancestors=element.ancestors,
        in_heading=heading,
        li_start=element.li_start,
        li_end=element.li_end,
    )


def _mark_related(result: _Scan) -> None:
    """Locate the trailing Related heading + its list (if present)."""
    headings = [
        element
        for element in result.elements
        if element.tag in HEADING_TAGS and element.content_end > element.content_start
    ]
    chosen: _Element | None = None
    chosen_list: _Element | None = None
    for heading in headings:
        text = visible_text(result.html[heading.content_start : heading.content_end])
        if not RELATED_RE.match(text):
            continue
        between = result.html[heading.end :]
        match = re.match(r"\s*<(ul|ol)\b", between, re.IGNORECASE)
        if not match:
            continue
        list_start = (
            heading.end + match.start() + (len(match.group(0)) - len(match.group(0).lstrip()))
        )
        # Find the element whose start is that list tag.
        list_element = next(
            (
                element
                for element in result.elements
                if element.tag in ("ul", "ol") and element.start == list_start
            ),
            None,
        )
        if list_element is None:
            list_element = next(
                (
                    element
                    for element in result.elements
                    if element.tag in ("ul", "ol") and element.start >= heading.end
                ),
                None,
            )
        if list_element is None:
            continue
        chosen = heading
        chosen_list = list_element
    if chosen is None or chosen_list is None:
        return
    result.related_start = chosen.start
    result.related_end = chosen_list.end
    result.related_heading = visible_text(result.html[chosen.content_start : chosen.content_end])
    result.related_items = [
        (element.start, element.end)
        for element in result.elements
        if element.tag == "li"
        and element.start >= chosen_list.start
        and element.end <= chosen_list.end
    ]
    related: list[Anchor] = []
    for anchor in result.anchors:
        if chosen.start <= anchor.start and anchor.end <= chosen_list.end:
            related.append(
                Anchor(
                    **{
                        **anchor.__dict__,
                        "in_related": True,
                    }
                )
            )
    # Replace the originals; appending flagged copies would leave every Related
    # anchor in the list twice and make duplicate-href checks lie.
    related_starts = {anchor.start for anchor in related}
    result.anchors = [a for a in result.anchors if a.start not in related_starts] + related
    result.anchors.sort(key=lambda a: a.start)


# ---------------------------------------------------------------------------
# Classification
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class AuditOptions:
    dead_urls: frozenset[str] = frozenset()
    max_links_per_paragraph: int = 1
    max_links_per_article: int = 4


def _inventory_index(
    inventory: Iterable[LinkTarget], base_url: str
) -> tuple[dict[str, LinkTarget], dict[str, LinkTarget]]:
    by_url: dict[str, LinkTarget] = {}
    by_phrase: dict[str, LinkTarget] = {}
    for target in inventory:
        key = normalize_href(target.url, base_url)
        if key:
            by_url.setdefault(key, target)
        for phrase in (target.keyword, target.title, target.title.split("|", 1)[-1]):
            phrase_key = anchor_key(phrase)
            if phrase_key:
                by_phrase.setdefault(phrase_key, target)
    return by_url, by_phrase


def _anchor_tokens(text: str) -> set[str]:
    return set(content_tokens(text))


def _target_tokens(target: LinkTarget) -> set[str]:
    return set(content_tokens(f"{target.keyword} {target.title}"))


def _overlap(anchor: str, target: LinkTarget) -> int:
    return len(_anchor_tokens(anchor) & _target_tokens(target))


def audit(
    html: str,
    *,
    article_url: str = "",
    inventory: Iterable[LinkTarget] = (),
    outline_links: Iterable[LinkTarget] = (),
    options: AuditOptions | None = None,
) -> AuditResult:
    """Classify every anchor and report actionable issues + coverage."""
    options = options or AuditOptions()
    result = AuditResult(article_url=article_url, inventory=list(inventory))
    parsed = scan(html)
    result.anchors = parsed.anchors
    result.paragraphs = parsed.paragraphs
    host = site_host(article_url)
    by_url, by_phrase = _inventory_index(result.inventory, article_url)

    internal_inline = [
        anchor
        for anchor in parsed.anchors
        if _is_internal(anchor.href, host) and anchor.paragraph_index >= 0 and not anchor.in_related
    ]
    result.inline_links = len(internal_inline)
    result.related_links = len([anchor for anchor in parsed.anchors if anchor.in_related])
    result.contextual = bool(internal_inline)

    seen_href: dict[str, Anchor] = {}
    # The canonical occurrence is the one that best reads as a link: an inline
    # paragraph anchor beats a heading or a Related-list copy. Otherwise a
    # heading link seen first would make the good body link look like the dup.
    canonical_order = sorted(
        parsed.anchors,
        key=lambda a: (
            a.in_heading,
            a.in_related,
            a.paragraph_index < 0,
            a.start,
        ),
    )
    for anchor in canonical_order:
        key = normalize_href(anchor.href, article_url)
        if key and key not in seen_href:
            seen_href[key] = anchor

    # Density is ranked: per paragraph keep the strongest anchor, and the
    # article keeps at most `max_links_per_article` inline internal links.
    per_paragraph: dict[int, list[Anchor]] = {}
    for anchor in internal_inline:
        per_paragraph.setdefault(anchor.paragraph_index, []).append(anchor)
    density_drop: set[int] = set()
    kept_inline: list[Anchor] = []
    for anchors in per_paragraph.values():
        ranked = sorted(
            anchors,
            key=lambda a: (
                -_overlap(
                    a.text, by_url.get(normalize_href(a.href, article_url), LinkTarget(a.href))
                ),
                a.start,
            ),
        )
        keep = max(1, int(options.max_links_per_paragraph))
        kept = ranked[:keep]
        kept_inline.extend(kept)
        for anchor in ranked[keep:]:
            density_drop.add(anchor.start)
    if len(kept_inline) > max(0, int(options.max_links_per_article)):
        ranked_article = sorted(
            kept_inline,
            key=lambda a: (
                _overlap(
                    a.text, by_url.get(normalize_href(a.href, article_url), LinkTarget(a.href))
                ),
                -len(a.text),
                -a.start,
            ),
        )
        for anchor in ranked_article[: len(kept_inline) - int(options.max_links_per_article)]:
            density_drop.add(anchor.start)

    dead_keys = {normalize_href(url, article_url) for url in options.dead_urls}
    internal_hrefs = {
        normalize_href(anchor.href, article_url)
        for anchor in parsed.anchors
        if _is_internal(anchor.href, host)
    }

    for anchor in parsed.anchors:
        key = normalize_href(anchor.href, article_url)
        internal = _is_internal(anchor.href, host)
        target = by_url.get(key) if internal else None
        phrase_target = by_phrase.get(anchor_key(anchor.text))
        code = ""
        message = ""
        suggested = ""

        if (
            internal
            and phrase_target is not None
            and key
            and normalize_href(phrase_target.url, article_url) != key
        ):
            code = "R4"
            message = (
                f'Anchor "{anchor.text}" names "{phrase_target.title}", '
                f"but the link points elsewhere."
            )
            suggested = phrase_target.url
        elif anchor.in_heading:
            code = "R11"
            message = "Link sits in a heading or caption; it belongs in the body text."
        elif internal and key in dead_keys:
            code = "R5"
            message = "Internal target returned 404 — the link is dead."
        elif internal and target is None:
            code = "R6"
            message = "Internal URL is not in the published inventory (not confirmed dead)."
        elif not internal and phrase_target is not None:
            code = "R9"
            message = (
                f'External citation uses the anchor of an internal page ("{phrase_target.title}").'
            )
            suggested = phrase_target.url
        elif (
            anchor.paragraph_index >= 0
            and target is not None
            and _overlap(anchor.text, target) == 0
        ):
            code = "R3"
            message = (
                f'Anchor "{anchor.text}" shares no meaningful word with '
                f'"{target.keyword or target.title}".'
            )
        elif anchor.in_related:
            code = "R1"
            message = "Link sits in the trailing Related block instead of the article body."
        elif key and key in internal_hrefs and seen_href.get(key) is not anchor:
            code = "R7"
            message = "Same target is linked more than once."
        elif anchor.start in density_drop:
            code = "R10"
            message = (
                "Link density: more than one internal link in the paragraph or four per article."
            )
        elif anchor.paragraph_index >= 0 and target is not None:
            code = "R2"
            message = "Contextual internal link."
        else:
            # Internal link in a block that is not prose (a list), or a normal
            # external citation: not an audit issue.
            code = ""

        if code:
            result.issues.append(
                LinkIssue(
                    code=code,
                    href=anchor.href,
                    anchor=anchor.text,
                    message=message,
                    start=anchor.start,
                    end=anchor.end,
                    inner_start=anchor.inner_start,
                    inner_end=anchor.inner_end,
                    paragraph_index=anchor.paragraph_index,
                    suggested_href=suggested,
                )
            )

    # R8: a related/outline target whose phrase never appears in any paragraph
    # cannot be placed without rewriting prose — it is reported, never invented.
    paragraph_text = " ".join(visible_text(html[start:end]) for start, end in parsed.paragraphs)
    seen_targets: set[str] = set()
    for anchor in parsed.anchors:
        if not anchor.in_related:
            continue
        key = normalize_href(anchor.href, article_url)
        if key in seen_targets:
            continue
        seen_targets.add(key)
        if key in dead_keys:
            continue
        target = by_url.get(key) or LinkTarget(
            url=anchor.href, title=anchor.text, keyword=anchor.text
        )
        if not _phrase_present(paragraph_text, target):
            result.issues.append(
                LinkIssue(
                    code="R8",
                    href=link_target_href(target),
                    anchor=anchor.text,
                    message="No sentence mentions this target yet; placing it needs a reviewed rewrite.",
                    suggested_href=link_target_href(target),
                )
            )
    linked_inline = {
        normalize_href(anchor.href, article_url)
        for anchor in parsed.anchors
        if not anchor.in_related
    }
    for target in outline_links:
        key = normalize_href(link_target_href(target), article_url)
        if not key or key in linked_inline or key in seen_targets:
            continue
        seen_targets.add(key)
        if not _phrase_present(paragraph_text, target):
            result.missing_targets.append(target)
            result.issues.append(
                LinkIssue(
                    code="R8",
                    href=link_target_href(target),
                    anchor=target.keyword or target.title,
                    message="Outline link is missing from the body; no sentence mentions the target.",
                    suggested_href=link_target_href(target),
                )
            )

    counts: dict[str, int] = {}
    for issue in result.issues:
        counts[issue.kind] = counts.get(issue.kind, 0) + 1
    counts["total"] = result.issue_count
    result.counts = counts
    return result


def link_target_href(target: LinkTarget) -> str:
    """The URL field to write into HTML (LinkTarget may carry it in ``url``)."""
    return target.url


def _is_internal(href: str, host: str) -> bool:
    return is_internal_href(href, host)


def _phrase_present(text: str, target: LinkTarget) -> bool:
    for phrase in link_phrases(target.keyword, target.title) or [target.title]:
        if phrase and re.search(rf"\b{re.escape(phrase)}\b", text, re.IGNORECASE):
            return True
    return False


def phrase_hit(segment: str, phrases: list[str]) -> tuple[int, int, str] | None:
    """First whole-word occurrence of any phrase, longest phrase first."""
    for phrase in sorted(phrases, key=len, reverse=True):
        if not phrase.strip():
            continue
        match = re.search(rf"\b{re.escape(phrase)}\b", segment, re.IGNORECASE)
        if match:
            return match.start(), match.end(), match.group(0)
    return None


def text_segments(html: str, start: int, end: int) -> list[tuple[int, int]]:
    """Text-node ranges inside [start, end) — tags and comments excluded."""
    fragment = html[start:end]
    out: list[tuple[int, int]] = []
    position = 0
    for tag_start, tag_end, _ in _iter_tags(fragment):
        if tag_start > position:
            out.append((start + position, start + tag_start))
        position = tag_end
    if position < len(fragment):
        out.append((start + position, start + len(fragment)))
    return out


def paragraph_similarity(target: LinkTarget, paragraph_html: str) -> float:
    return similarity(f"{target.keyword} {target.title}", visible_text(paragraph_html))
