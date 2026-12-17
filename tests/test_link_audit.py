"""Read-only internal-link audit: scanner, rule codes and coverage."""

from __future__ import annotations

from app.domain.link_audit import (
    AuditOptions,
    LinkTarget,
    audit,
    is_internal_href,
    normalize_href,
    scan,
    visible_text,
)

TARGET = LinkTarget(
    url="https://site.test/gym-software",
    title="Gym software guide",
    keyword="gym software",
    post_id=7,
)


def _codes(result) -> dict[str, list[str]]:
    codes: dict[str, list[str]] = {}
    for issue in result.issues:
        codes.setdefault(issue.code, []).append(issue.anchor)
    return codes


def test_inline_internal_link_is_contextual():
    html = (
        "<h1>T</h1>"
        '<p>This long paragraph explains why <a href="https://site.test/gym-software">'
        "gym software</a> matters for every club that wants to grow.</p>"
    )
    result = audit(html, article_url="https://site.test/post", inventory=[TARGET])
    assert result.inline_links == 1
    assert result.contextual is True
    assert result.issue_count == 0
    assert result.anchors[0].paragraph_index == 0


def test_related_block_link_is_reported_as_r1_not_coverage():
    html = (
        "<h1>T</h1>"
        "<p>A normal paragraph with no links at all.</p>"
        "<h2>Related articles</h2>"
        '<ul><li><a href="https://site.test/gym-software">gym software</a></li></ul>'
    )
    result = audit(html, article_url="https://site.test/post", inventory=[TARGET])
    assert result.inline_links == 0
    assert result.related_links == 1
    assert result.contextual is False
    assert "R1" in _codes(result)


def test_anchor_without_shared_words_is_flagged_as_r3():
    html = (
        '<p><a href="https://site.test/gym-software">click here</a> is a long enough '
        "paragraph that satisfies the minimum length rule.</p>"
    )
    result = audit(html, article_url="https://site.test/post", inventory=[TARGET])
    assert "R3" in _codes(result)


def test_anchor_naming_another_page_is_r4():
    other = LinkTarget(url="https://site.test/pool", title="Pool guide", keyword="pool guide")
    html = (
        '<p>Read the <a href="https://site.test/pool">gym software</a> review in this '
        "long enough paragraph for the rule engine.</p>"
    )
    result = audit(html, article_url="https://site.test/post", inventory=[TARGET, other])
    codes = _codes(result)
    assert "R4" in codes
    issue = next(issue for issue in result.issues if issue.code == "R4")
    assert issue.suggested_href == TARGET.url


def test_missing_internal_target_is_r6_until_confirmed_dead():
    html = (
        '<p>Old <a href="https://site.test/gone">gym software</a> page still linked from '
        "this paragraph that is long enough.</p>"
    )
    unknown = audit(html, article_url="https://site.test/post")
    assert "R6" in _codes(unknown)

    confirmed = audit(
        html,
        article_url="https://site.test/post",
        options=AuditOptions(dead_urls=frozenset({"https://site.test/gone"})),
    )
    assert "R5" in _codes(confirmed)
    assert "R6" not in _codes(confirmed)


def test_duplicate_target_is_r7():
    html = (
        '<p>First <a href="https://site.test/gym-software">gym software</a> paragraph.</p>'
        '<p>Second <a href="https://site.test/gym-software">gym software</a> paragraph.</p>'
    )
    result = audit(html, article_url="https://site.test/post", inventory=[TARGET])
    assert "R7" in _codes(result)


def test_heading_link_is_r11():
    html = (
        '<h2><a href="https://site.test/gym-software">gym software</a></h2>'
        "<p>Body paragraph without links.</p>"
    )
    result = audit(html, article_url="https://site.test/post", inventory=[TARGET])
    assert "R11" in _codes(result)


def test_external_citation_with_an_internal_anchor_is_r9():
    html = '<p>Source: <a href="https://other.test/report">gym software</a> survey.</p>'
    result = audit(html, article_url="https://site.test/post", inventory=[TARGET])
    assert "R9" in _codes(result)


def test_missing_outline_target_without_a_sentence_is_r8_and_not_placed():
    html = "<p>This article talks about swimming pools and nothing else at all.</p>"
    result = audit(
        html,
        article_url="https://site.test/post",
        inventory=[TARGET],
        outline_links=[TARGET],
    )
    assert "R8" in _codes(result)
    assert result.missing_targets == [TARGET]


def test_density_keeps_the_better_anchor():
    good = LinkTarget(url="https://site.test/good", title="Gym software", keyword="gym software")
    html = (
        '<p><a href="https://site.test/good">gym software</a> and '
        '<a href="https://site.test/other">other</a> in one paragraph.</p>'
    )
    other = LinkTarget(url="https://site.test/other", title="Other", keyword="other")
    result = audit(
        html,
        article_url="https://site.test/post",
        inventory=[good, other],
        options=AuditOptions(max_links_per_paragraph=1, max_links_per_article=4),
    )
    assert "R10" in _codes(result)
    assert _codes(result)["R10"] == ["other"]


def test_href_normalisation_ignores_query_fragment_and_trailing_slash():
    assert normalize_href("https://Site.test/a/?utm=1#x") == "https://site.test/a"
    assert is_internal_href("/about", "site.test")
    assert is_internal_href("https://site.test/a", "site.test")
    assert not is_internal_href("https://other.test/a", "site.test")


def test_visible_text_decodes_entities_and_drops_markup():
    assert visible_text("<p>Gym&nbsp;software &amp; more</p>") == "Gym software & more"


def test_a_related_anchor_is_scanned_once_and_flagged_in_related():
    html = (
        "<p>Body text.</p><h2>Related</h2><ul><li>"
        '<a href="https://site.test/gym-software">gym software</a></li></ul>'
    )
    parsed = scan(html)
    assert len(parsed.anchors) == 1
    assert parsed.anchors[0].in_related is True
