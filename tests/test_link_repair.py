"""Deterministic link repair: plan, apply, idempotency and safety rails."""

from __future__ import annotations

from app.domain.link_audit import LinkTarget, visible_text
from app.domain.link_repair import (
    RepairOptions,
    apply_repairs,
    plan_repairs,
)

TARGET = LinkTarget(
    url="https://site.test/gym-software",
    title="Gym software guide",
    keyword="gym software",
)
PARAGRAPH = (
    "This paragraph is long enough to host a link and it already mentions gym "
    "software in a natural sentence for readers."
)
ARTICLE = "https://site.test/post"


def test_moves_a_related_link_into_an_existing_sentence():
    html = (
        f"<h1>T</h1><p>{PARAGRAPH}</p>"
        "<h2>Related</h2><ul><li>"
        '<a href="https://site.test/gym-software">gym software</a></li></ul>'
    )
    plan = plan_repairs(html, [TARGET], article_url=ARTICLE)
    assert plan.placed_links == 1
    assert plan.coverage_after is True

    repaired = apply_repairs(html, plan)
    assert '<a href="https://site.test/gym-software">gym software</a>' in repaired
    assert "<h2>Related</h2>" not in repaired
    # Only markup was added: the sentence survives and the Related copy leaves.
    assert PARAGRAPH in visible_text(repaired)
    assert repaired.count("<a ") == 1


def test_repair_is_idempotent():
    html = (
        f"<p>{PARAGRAPH}</p>"
        "<h2>Related</h2><ul><li>"
        '<a href="https://site.test/gym-software">gym software</a></li></ul>'
    )
    first = plan_repairs(html, [TARGET], article_url=ARTICLE)
    repaired = apply_repairs(html, first)
    second = plan_repairs(repaired, [TARGET], article_url=ARTICLE)
    assert second.operations == []
    assert apply_repairs(repaired, second) == repaired


def test_confirmed_404_link_is_unwrapped_without_touching_text():
    html = (
        '<p>Read the <a href="https://site.test/gone">gym software</a> page for '
        "more details about running a club.</p>"
    )
    plan = plan_repairs(html, [], article_url=ARTICLE, dead_urls=["https://site.test/gone"])
    assert [op["op"] for op in plan.operations] == ["unwrap"]
    repaired = apply_repairs(html, plan)
    assert "Read the gym software page for more details about running a club." in repaired
    assert "<a " not in repaired


def test_heading_and_duplicate_links_are_unwrapped():
    html = (
        '<h2><a href="https://site.test/gym-software">gym software</a></h2>'
        '<p><a href="https://site.test/gym-software">gym software</a> paragraph.</p>'
        '<p>Another <a href="https://site.test/gym-software">gym software</a> mention.</p>'
    )
    plan = plan_repairs(html, [TARGET], article_url=ARTICLE)
    repaired = apply_repairs(html, plan)
    assert "<h2>gym software</h2>" in repaired
    assert repaired.count("<a ") == 1


def test_per_article_cap_stops_extra_wraps():
    names = ("alpha software", "beta software", "gamma software")
    targets = [
        LinkTarget(url=f"https://site.test/{name.split()[0]}", title=name, keyword=name)
        for name in names
    ]
    html = (
        f"<p>{PARAGRAPH}</p>"
        "<p>A long paragraph about alpha software that every club should consider "
        "when comparing tools for the team.</p>"
        "<p>A long paragraph about beta software that every club should consider "
        "when comparing tools for the team.</p>"
        "<p>A long paragraph about gamma software that every club should consider "
        "when comparing tools for the team.</p>"
    )
    plan = plan_repairs(
        html,
        targets,
        targets,
        article_url=ARTICLE,
        options=RepairOptions(max_per_paragraph=1, max_per_article=2, min_paragraph_chars=40),
    )
    assert plan.placed_links == 2
    repaired = apply_repairs(html, plan)
    assert repaired.count("<a ") == 2


def test_related_block_is_trimmed_to_three_leftovers_and_flagged():
    targets = [
        LinkTarget(url=f"https://site.test/t{i}", title=f"Target {i}", keyword=f"target {i}")
        for i in range(5)
    ]
    items = "".join(f'<li><a href="{target.url}">{target.keyword}</a></li>' for target in targets)
    html = (
        "<p>This article never names any of those pages at all in its prose, "
        "which is exactly the case a human must review.</p>"
        "<h2>Related</h2><ul>" + items + "</ul>"
    )
    plan = plan_repairs(html, targets, article_url=ARTICLE)
    assert plan.needs_review is True
    assert [op["op"] for op in plan.operations] == ["replace_related"]
    repaired = apply_repairs(html, plan)
    assert repaired.count("<li>") == 3


def test_related_block_is_removed_when_every_link_was_placed():
    html = (
        f"<p>{PARAGRAPH}</p>"
        "<h2>Related</h2><ul><li>"
        '<a href="https://site.test/gym-software">gym software</a></li></ul>'
    )
    plan = plan_repairs(html, [TARGET], article_url=ARTICLE)
    assert any(op["op"] == "remove_related_block" for op in plan.operations)
    assert plan.needs_review is False


def test_a_link_whose_sentence_does_not_exist_is_never_invented():
    html = "<p>This article is about swimming pools and says nothing else at all.</p>"
    plan = plan_repairs(html, [TARGET], [TARGET], article_url=ARTICLE)
    assert plan.operations == []
    assert plan.needs_review is True


def test_entities_and_non_ascii_anchors_are_wrapped_without_mangling_bytes():
    target = LinkTarget(
        url="https://site.test/uber-uns",
        title="Über uns",
        keyword="Über uns",
    )
    html = (
        "<p>Mehr über das Team: Über uns und die &amp; Mission stehen in diesem "
        "langen Absatz, der genug Text für die Platzierungsregel hat.</p>"
    )
    plan = plan_repairs(html, [target], [target], article_url=ARTICLE)
    repaired = apply_repairs(html, plan)
    assert 'href="https://site.test/uber-uns"' in repaired
    assert "&amp;" in repaired  # the entity was not decoded into a bare &


def test_a_phrase_inside_an_existing_anchor_is_never_nested():
    html = (
        '<p>Read <a href="https://other.test">gym software</a> and this long '
        "sentence has no other place for the target phrase.</p>"
    )
    plan = plan_repairs(html, [TARGET], [TARGET], article_url=ARTICLE)
    assert plan.operations == []
    repaired = apply_repairs(html, plan)
    assert repaired == html


def test_placement_only_uses_paragraphs_never_lists_or_headings():
    html = (
        "<ul><li>gym software in a list item</li></ul>"
        "<h2>gym software</h2>"
        "<p>A different paragraph without the target phrase.</p>"
    )
    plan = plan_repairs(html, [TARGET], [TARGET], article_url=ARTICLE)
    assert plan.operations == []


def test_placement_pass_is_idempotent_and_keeps_one_related_block():
    from app.domain.article_html import build_article_with_links, place_internal_links

    links = [
        {
            "title": "Unrelated target",
            "url": "https://site.test/x",
            "anchor_text": "quantum banana",
        }
    ]
    html, review = build_article_with_links(
        title="T",
        sections=[
            {
                "heading": "H",
                "content": (
                    "<p>This paragraph talks about something else entirely and is "
                    "long enough to be a candidate.</p>"
                ),
            }
        ],
        internal_links=links,
    )
    assert review is True
    assert html.count("<h2>Related</h2>") == 1

    # assemble_article runs the same pass after QA; it must rebuild, not stack.
    html2, review2 = place_internal_links(html, links)
    assert review2 is True
    assert html2.count("<h2>Related</h2>") == 1


def test_placement_does_not_delete_a_genuine_related_section():
    from app.domain.article_html import place_internal_links

    html = (
        "<h1>T</h1><p>Nothing relevant is mentioned in this sentence at all, "
        "which makes the target impossible to place.</p>"
        '<h2>Related</h2><ul><li><a href="https://site.test/other">Other</a></li></ul>'
    )
    placed, _review = place_internal_links(
        html,
        [
            {
                "title": "Unrelated target",
                "url": "https://site.test/x",
                "anchor_text": "quantum banana",
            }
        ],
    )
    assert 'href="https://site.test/other"' in placed


def test_related_copy_is_dropped_when_the_target_is_already_linked_in_the_body():
    # A list link is not contextual, but a second copy in Related would still be
    # a duplicate href — and read-back verification rejects duplicates.
    html = (
        f"<h1>T</h1><p>{PARAGRAPH}</p>"
        '<ul><li><a href="https://site.test/gym-software">Gym software</a></li></ul>'
        "<h2>Related</h2><ul><li>"
        '<a href="https://site.test/gym-software">gym software</a></li></ul>'
    )
    plan = plan_repairs(html, [TARGET], article_url=ARTICLE)
    assert any(op["op"] == "remove_related_block" for op in plan.operations)

    repaired = apply_repairs(html, plan)
    assert repaired.count('href="https://site.test/gym-software"') == 1
    assert "<h2>Related</h2>" not in repaired
    assert plan_repairs(repaired, [TARGET], article_url=ARTICLE).operations == []
