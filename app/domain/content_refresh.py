"""Content-refresh splicing — only the sections the model touched change.

The article body is a sequence of `<h2>…</h2>` blocks. A refresh proposal names
a section by its outline `key` (or its heading): the block for that heading is
replaced, a genuinely new section is inserted before the trailing Related list,
and every byte outside those blocks stays exactly as it was. No re-serialising,
no reformatting, no wholesale rewrite.
"""

from __future__ import annotations

import html as _html
import re
from dataclasses import dataclass, field
from typing import Any

from app.domain.link_audit import normalize_href, visible_text
from app.domain.sanitize import sanitize_html

_H2_RE = re.compile(r"<h2\b[^>]*>(.*?)</h2>", re.IGNORECASE | re.DOTALL)
_RELATED_RE = re.compile(
    r"<h2\b[^>]*>\s*(?:related(?:\s+(?:articles?|posts?|reading))?|further reading|"
    r"read\s+(?:next|more)|you\s+may\s+also\s+like|see\s+also)\s*</h2>",
    re.IGNORECASE,
)
_WS_RE = re.compile(r"\s+")
_EXTERNAL_RE = re.compile(r"""<a\b[^>]*\bhref\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


@dataclass
class SectionBlock:
    heading: str
    start: int  # offset of the opening <h2>
    body_start: int  # offset after </h2>
    end: int  # offset of the next <h2> or related/end


@dataclass
class RefreshApply:
    html: str
    changed_headings: list[str] = field(default_factory=list)
    added_headings: list[str] = field(default_factory=list)
    missing_keys: list[str] = field(default_factory=list)


def _norm(text: str) -> str:
    return _WS_RE.sub(" ", _html.unescape(text or "")).strip().casefold()


def _related_start(html: str) -> int:
    match = _RELATED_RE.search(html)
    return match.start() if match else len(html)


def section_blocks(html: str) -> list[SectionBlock]:
    """Top-level H2 blocks, in order. Nested H2s are not expected in articles."""
    boundary = _related_start(html)
    headings = [
        (match.start(), match.end(), visible_text(match.group(1)))
        for match in _H2_RE.finditer(html)
        if match.start() < boundary
    ]
    blocks: list[SectionBlock] = []
    for index, (start, body_start, heading) in enumerate(headings):
        end = headings[index + 1][0] if index + 1 < len(headings) else boundary
        blocks.append(SectionBlock(heading=heading, start=start, body_start=body_start, end=end))
    return blocks


def external_hrefs(html: str) -> set[str]:
    return {
        normalize_href(match.group(1))
        for match in _EXTERNAL_RE.finditer(html or "")
        if normalize_href(match.group(1)).startswith(("http://", "https://"))
    }


def apply_refresh(
    html: str,
    changes: list[dict[str, Any]],
    *,
    key_to_heading: dict[str, str] | None = None,
) -> RefreshApply:
    """Splice validated section changes into the body.

    `changes` entries: `{key, heading, html}`. A change whose key/heading
    matches an existing section replaces it; anything else is appended as a new
    section at the end (before the Related list). Sanitization happens here as
    the last line of defence, even if the caller already sanitized.
    """
    key_to_heading = key_to_heading or {}
    result = RefreshApply(html=html or "")
    if not result.html or not changes:
        return result

    for change in changes:
        key = str(change.get("key") or "").strip()
        heading = str(change.get("heading") or "").strip()
        content = sanitize_html(str(change.get("html") or ""))
        if not content:
            result.missing_keys.append(key)
            continue
        # Refresh input is article body HTML, never a full document.
        content = re.sub(r"</?(?:html|body)[^>]*>", "", content, flags=re.IGNORECASE).strip()
        target = key_to_heading.get(key) or heading
        if not target:
            result.missing_keys.append(key)
            continue

        blocks = section_blocks(result.html)
        current = next((b for b in blocks if _norm(b.heading) == _norm(target)), None)
        if current is None:
            # A new section: keep the Related list trailing.
            boundary = _related_start(result.html)
            block = f"<h2>{_html.escape(heading or target)}</h2>\n{content}\n"
            before = result.html[:boundary].rstrip()
            after = result.html[boundary:].lstrip()
            result.html = (before + "\n" + block + (("\n" + after) if after else "")).strip()
            result.added_headings.append(heading or target)
            continue

        new_heading = heading or current.heading
        replacement = f"<h2>{_html.escape(new_heading)}</h2>\n{content}\n"
        result.html = (
            result.html[: current.start] + replacement + result.html[current.end :]
        ).strip()
        result.changed_headings.append(current.heading)

    return result


def word_count(html: str) -> int:
    return len(visible_text(html).split())
