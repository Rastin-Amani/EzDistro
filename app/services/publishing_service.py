"""Publishing pipeline (job handler "publish_article").

Safe, idempotent WordPress publishing:

- BEFORE creating a post, the article's stored WordPress post ID is checked:
  when it exists → UPDATE the existing post (content refresh, never a
  duplicate); only when absent → CREATE.
- Every attempt is recorded in append-only `publishing_runs` with a request
  ID, attempt number, WordPress post ID, URL, HTTP response status, and
  timestamps; failures are recorded there too.
- Publishing is only possible from `approved` (or a `failed` retry when no
  successful publish exists).
- `unpublish` safely sets the post to private (WP has no true unpublish).
"""

from __future__ import annotations

import re
import time
import uuid
from html.parser import HTMLParser
from typing import Any

import httpx

from app.domain.article_html import slugify
from app.jobs.context import JobContext
from app.jobs.handlers import register_job
from app.providers.base import ProviderError, TransientError
from app.repositories.articles import ArticleRepo
from app.repositories.jobs import JobRepo
from app.repositories.publishing_runs import PublishingRunRepo
from app.repositories.topics import TopicRepo

PUBLISH_ACTIONS = ("publish", "update", "unpublish")

# WordPress themes render the post title as their own <h1>; drop the
# article's leading <h1> (added by build_article_html) so the published
# page has exactly one header instead of a duplicated one.
_LEADING_H1 = re.compile(r"^\s*<h1[^>]*>.*?</h1>\s*", re.DOTALL)


def strip_leading_h1(html: str) -> str:
    return _LEADING_H1.sub("", html, count=1)


def _images_still_queued(ctx: JobContext, article_id: str) -> bool:
    """True while this article still has image work in the queue.

    Waiting here is what makes "every article has images" hold: the assembler
    queues image planning and publishing at the same moment, so without this
    the post could go live before a single image exists.
    """
    return (
        JobRepo(ctx.pb).first(
            filter=(
                f'entityId="{article_id}"'
                ' && (status="pending" || status="retrying" || status="running")'
                ' && (type="plan_article_images" || type="generate_cover_image"'
                ' || type="generate_interior_image" || type="optimize_article_image"'
                ' || type="publish_article_image")'
            )
        )
        is not None
    )


@register_job("publish_article")
async def handle_publish_article(ctx: JobContext) -> dict[str, Any]:
    article_id = (ctx.payload().get("articleId") or "").strip()
    action = (ctx.payload().get("action") or "publish").strip()
    if not article_id:
        raise ValueError("publish_article payload is missing articleId")
    if action not in PUBLISH_ACTIONS:
        raise ValueError(f"unknown publish action: {action}")

    articles = ArticleRepo(ctx.pb)
    runs = PublishingRunRepo(ctx.pb)

    article = articles.get(article_id)
    if not article:
        raise ValueError(f"article not found: {article_id}")

    if action == "unpublish":
        return await _unpublish(ctx, articles, runs, article, article_id)

    # Workflow gate: publishing requires approval. A retry is allowed for a job
    # that already started (crash recovery) or for a post that is already live
    # (its idempotent update can never create a second post).
    status = article.get("status")
    allowed = (
        (status == "published" and action == "update")  # refreshing a live post
        or status == "approved"
        or status == "failed"  # retry of a first publish, or a failed refresh
        or (
            status == "publishing"
            and (
                runs.already_published(article_id)
                or runs.first(filter=f'article="{article_id}" && job="{ctx.job_id}"')
            )
        )
    )
    if not allowed:
        raise ProviderError(
            "article is not approved for publishing (current state: %s)" % (status or "?"),
            retryable=False,
            details={
                "article": article_id,
                "required_state": "approved",
                "current_state": status,
            },
        )

    html = article.get("finalHtml") or ""
    if not html:
        raise ValueError("article has no content — run the writer first")

    # The assembler queues the image plan (and the publish job) together, so a
    # fast publish would race ahead of image generation and ship a post with no
    # images at all. Wait while this article's image jobs are still running;
    # a *failed* cover still blocks below, per the "no image, no publish" rule.
    #
    # This check sits before the article status and the publishing_runs
    # bookkeeping on purpose: waiting is not a publish attempt. Doing it inside
    # the try block wrote a FAILED publishing run and flipped the article to
    # `failed` on every 30-second poll, so the runs list filled with failures
    # that never happened.
    if _images_still_queued(ctx, article_id):
        raise TransientError(
            "waiting for the article images before publishing",
            {"retry_after_seconds": 30, "article": article_id},
        )

    # WP renders the post title itself — avoid the duplicated <h1>.
    html = strip_leading_h1(html)

    mode = ctx.config.publishing["mode"]
    request_id = uuid.uuid4().hex[:16]
    was_published = article.get("status") == "published"
    articles.set_status(article_id, "publishing")
    record = runs.start(
        project=ctx.project_id,
        article=article_id,
        job=ctx.job_id,
        mode=mode,
        request_id=request_id,
        attempt=runs.next_attempt(article_id),
    )

    ctx.stage_started("publishing", ("Sending to WordPress…"))
    ctx.progress(20, stage="publishing", message=("Sending to WordPress…"))
    try:
        publisher = ctx.registry.get_publisher_provider(ctx.config.project, ctx.config.settings)

        # Images: pre-publish validation, idempotent WP media upload, placeholder
        # resolution. Missing cover blocks publishing unless the user explicitly
        # overrides (publishWithoutCover=true in the job payload).
        from app.services.images import apply_images_to_html

        # The assembler queues the image plan (and the publish job) together, so
        # a fast publish would race ahead of image generation and ship a post
        # with no images at all — that wait already happened above, before any
        # publish state was written.
        html, featured_media_id = await apply_images_to_html(
            ctx,
            article,
            html,
            publisher,
            allow_missing_cover=bool(ctx.payload().get("publishWithoutCover")),
        )
        # Convert to Gutenberg blocks so tables, quotes, images and the Related
        # list obey the WordPress theme instead of rendering as raw text.
        from app.domain.gutenberg import to_gutenberg_blocks

        html = to_gutenberg_blocks(html)

        # WordPress category: reuse the one chosen at assembly, extend the
        # site's taxonomy when it does not exist yet. Never fatal — a taxonomy
        # problem must not cost an article.
        from app.services.wp_categories import resolve_category

        category_id, category_name = await resolve_category(
            ctx, article=article, publisher=publisher
        )
        categories = [category_id] if category_id else None

        # Multilingual: one project per locale. Polylang takes the language on
        # create; translation groups are linked through the mu-plugin.
        multilingual = ctx.config.settings.get("multilingual") or {}
        polylang = str(multilingual.get("stack") or "") == "polylang"
        wp_lang = str(article.get("wpLang") or "").strip() if polylang else ""
        translation_of = 0
        source_id = str(article.get("translationOf") or "")
        if polylang and wp_lang and source_id:
            source = articles.get(source_id)
            translation_of = int((source or {}).get("wordpressPostId") or 0)

        existing_wp_id = int(article.get("wordpressPostId") or 0)
        if existing_wp_id:
            duplicate = articles.first(
                filter=(
                    f'project="{ctx.project_id}" && wordpressPostId={existing_wp_id}'
                    f' && id!="{article_id}"'
                )
            )
            if duplicate:
                raise ProviderError(
                    "another article already targets this WordPress post; reconcile before publishing",
                    retryable=False,
                    details={
                        "article": article_id,
                        "wordpressPostId": existing_wp_id,
                        "otherArticle": str(duplicate.get("id") or ""),
                    },
                )
            # Safe publishing: UPDATE the existing post instead of creating a duplicate.
            result = await publisher.update_post(
                existing_wp_id,
                title=article.get("title") or ("Untitled"),
                html=html,
                status=mode,
                slug=article.get("slug") or slugify(article.get("title") or "post"),
                excerpt=article.get("metaDescription") or "",
                categories=categories,
            )
            ctx.info(
                "wordpress post updated (no duplicate created)",
                {"postId": existing_wp_id, "requestId": request_id},
            )
        else:
            slug = article.get("slug") or slugify(article.get("title") or "post")
            # Two articles may be generated for the same keyword/title. WordPress
            # would suffix the second slug, but the local row would keep the
            # colliding slug — and crash recovery (`find_post_by_slug`) would
            # later adopt the FIRST article's post and overwrite it. Make the
            # local slug unique before any WordPress lookup or create.
            base_slug = slug
            suffix = 1
            while articles.first(
                filter=(f'project="{ctx.project_id}" && slug="{slug}" && id!="{article_id}"')
            ):
                suffix += 1
                slug = f"{base_slug}-{suffix}"
            if slug != (article.get("slug") or ""):
                articles.update(article_id, {"slug": slug})
                article["slug"] = slug

            # Crash-recovery: a previous attempt may have created the post but
            # died BEFORE the post id was stored. Find it by the article slug
            # (WP REST `slug` filter) and UPDATE it instead of duplicating —
            # but never adopt a post another local article already owns.
            orphan = None
            find = getattr(publisher, "find_post_by_slug", None)
            if find is not None:
                try:
                    orphan = await find(slug)
                except Exception:
                    orphan = None
            if orphan is not None and orphan.id:
                owner = articles.first(
                    filter=(
                        f'project="{ctx.project_id}" && wordpressPostId={int(orphan.id)}'
                        f' && id!="{article_id}"'
                    )
                )
                if owner is not None:
                    orphan = None
            if orphan is not None and orphan.id:
                result = await publisher.update_post(
                    orphan.id,
                    title=article.get("title") or ("Untitled"),
                    html=html,
                    status=mode,
                    slug=slug,
                    excerpt=article.get("metaDescription") or "",
                    categories=categories,
                )
                ctx.info(
                    "orphaned post recovered via meta (updated, no duplicate)",
                    {"postId": orphan.id, "requestId": request_id},
                )
                existing_wp_id = orphan.id
            else:
                result = await publisher.create_post(
                    title=article.get("title") or ("Untitled"),
                    html=html,
                    status=mode,
                    slug=slug,
                    meta={"ezdistro_article_id": article_id, "ezdistro_request_id": request_id},
                    excerpt=article.get("metaDescription") or "",
                    categories=categories,
                    lang=wp_lang,
                )
                if polylang and wp_lang:
                    await _link_translation(
                        ctx,
                        article=article,
                        article_id=article_id,
                        post_id=result.post_id,
                        lang=wp_lang,
                        translation_of=translation_of,
                        publisher=publisher,
                    )
        if featured_media_id:
            # cover image → WP featured image (drives og:image in the theme)
            await publisher.set_featured_media(result.post_id, featured_media_id)
    except Exception as exc:
        runs.mark_failed(
            record["id"], {"type": type(exc).__name__, "message": str(exc), "requestId": request_id}
        )
        # A failed REFRESH must not demote a live post: the article is still
        # published, and "failed" used to also block every later update.
        articles.set_status(article_id, "published" if was_published else "failed")
        raise

    if polylang and wp_lang:
        await _verify_hreflang(
            ctx,
            article_id=article_id,
            url=str(result.link or article.get("wordpressUrl") or ""),
            articles=articles,
        )

    # Link repair write-back verification: a write is not done until it is read
    # back. A mismatch is recorded on the fix row and must never fail the job.
    fix_id = str(ctx.payload().get("fixId") or "")
    if fix_id:
        try:
            from app.services.link_repair import verify_fix_after_push

            await verify_fix_after_push(
                ctx,
                article=article,
                fix_id=fix_id,
                post_id=result.post_id,
                local_html=html,
                publisher=publisher,
            )
        except Exception as exc:
            ctx.warning(
                "link read-back verification crashed",
                {"fix": fix_id, "error": f"{type(exc).__name__}: {exc}"[:300]},
            )

    rollback_id = str(ctx.payload().get("rollbackFixId") or "")
    if rollback_id:
        try:
            from app.services.link_repair import verify_rollback_after_push

            await verify_rollback_after_push(
                ctx,
                fix_id=rollback_id,
                post_id=result.post_id,
                local_html=html,
                publisher=publisher,
            )
        except Exception as exc:
            ctx.warning(
                "rollback read-back verification crashed",
                {"fix": rollback_id, "error": f"{type(exc).__name__}: {exc}"[:300]},
            )

    opportunity_id = str(ctx.payload().get("opportunityId") or "")
    if opportunity_id:
        try:
            from app.services.content_refresh import verify_refresh_after_push

            await verify_refresh_after_push(
                ctx,
                opportunity_id=opportunity_id,
                article=article,
                post_id=result.post_id,
                publisher=publisher,
            )
        except Exception as exc:
            ctx.warning(
                "content refresh read-back verification crashed",
                {"opportunity": opportunity_id, "error": f"{type(exc).__name__}: {exc}"[:300]},
            )

    runs.mark_published(
        record["id"],
        result.post_id,
        result.link,
        response_metadata={
            "requestId": request_id,
            "responseStatus": result.status_code,
            "mode": mode,
            "link": result.link,
        },
    )
    articles.mark_published(article_id, result.post_id, result.link)
    if category_id:
        articles.update(
            article_id,
            {
                "wordpressCategoryId": category_id,
                **({"wordpressCategory": category_name} if category_name else {}),
            },
        )
    topic = article.get("topicId")
    if topic:
        TopicRepo(ctx.pb).set_status(topic, "published")

    # Make the live post available to retrieval immediately: enqueue a
    # per-document reindex of the WordPress post (idempotent by content hash).
    # Draft-mode pushes are skipped — draft content must not enter the corpus.
    if mode == "publish":
        # Tell the search engines the page is live (IndexNow: Bing, Yandex,
        # Naver, Seznam, Yep). Google is not on IndexNow — the Index Now tab
        # links to Search Console for that. A separate job, so a slow engine
        # can never hold up or fail the publish itself.
        from app.services import search_engines

        try:
            search_engines.queue(
                ctx.pb,
                project=ctx.project_id,
                urls=[result.link],
                source=(
                    search_engines.SOURCE_UPDATE if was_published else search_engines.SOURCE_PUBLISH
                ),
                article=article_id,
            )
        except Exception as exc:
            # The article IS live: bookkeeping for a search-engine ping must
            # never turn a successful publish into a failed job.
            ctx.warning(f"could not queue the IndexNow submission: {exc}", {"article": article_id})

        JobRepo(ctx.pb).create(
            project=ctx.project_id,
            type="index_document",
            payload={"sourceId": str(result.post_id), "force": False},
            idempotency_key=(
                f"index:document:{ctx.project_id}:{result.post_id}:{int(time.time())}"
            ),
            max_attempts=3,
            entity_type="article",
            entity_id=article_id,
        )
        # Inbound link building: now that this page exists (and is indexed), the
        # pages most related to it can link to it. Text-preserving, no LLM.
        JobRepo(ctx.pb).create(
            project=ctx.project_id,
            type="build_internal_links",
            payload={"articleId": article_id},
            idempotency_key=f"links:inbound:{article_id}:{int(time.time())}",
            max_attempts=3,
            entity_type="article",
            entity_id=article_id,
        )
        # Distribution workspace: point pending link recommendations at the real
        # URL, flag stale drafts on an update, and optionally recommend a
        # campaign on first publish. Separate job — never delays this publish.
        JobRepo(ctx.pb).create(
            project=ctx.project_id,
            type="distribution_sync",
            payload={"articleId": article_id, "event": "update" if was_published else "publish"},
            idempotency_key=f"distribution:sync:{article_id}:{int(time.time())}",
            max_attempts=2,
            entity_type="article",
            entity_id=article_id,
        )

    ctx.stage_completed("publishing", ("Article updated on WordPress"))
    ctx.progress(100, stage="done", message=("Article updated on WordPress"))
    ctx.info(
        "wordpress publish finished",
        {
            "postId": result.post_id,
            "url": result.link,
            "requestId": request_id,
            "updated": bool(existing_wp_id),
        },
    )
    return {
        "articleId": article_id,
        "postId": result.post_id,
        "url": result.link,
        "requestId": request_id,
        "updated": bool(existing_wp_id),
    }


async def _unpublish(
    ctx: JobContext,
    articles: ArticleRepo,
    runs: PublishingRunRepo,
    article: dict[str, Any],
    article_id: str,
) -> dict[str, Any]:
    """Safely unpublish: set the WP post to private (reversible)."""
    wp_id = int(article.get("wordpressPostId") or 0)
    if not wp_id:
        raise ProviderError(
            "article has no WordPress post to unpublish",
            retryable=False,
            details={"article": article_id},
        )
    request_id = uuid.uuid4().hex[:16]
    record = runs.start(
        project=ctx.project_id,
        article=article_id,
        job=ctx.job_id,
        mode="unpublish",
        request_id=request_id,
        attempt=runs.next_attempt(article_id),
    )
    publisher = ctx.registry.get_publisher_provider(ctx.config.project, ctx.config.settings)
    try:
        result = await publisher.unpublish_post(wp_id)
    except Exception as exc:
        runs.mark_failed(
            record["id"], {"type": type(exc).__name__, "message": str(exc), "requestId": request_id}
        )
        raise
    runs.mark_unpublished(
        record["id"], {"requestId": request_id, "responseStatus": result.status_code}
    )
    ctx.info("wordpress post unpublished (private)", {"postId": wp_id, "requestId": request_id})
    return {"articleId": article_id, "postId": wp_id, "requestId": request_id, "unpublished": True}


# ---------------------------------------------------------------------------
# Multilingual (Polylang)
# ---------------------------------------------------------------------------
class _HreflangProbe(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.alternates: list[dict[str, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "link":
            return
        values = {key.lower(): (value or "") for key, value in attrs}
        if "alternate" in values.get("rel", "").lower().split() and values.get("hreflang"):
            self.alternates.append(values)


async def _link_translation(
    ctx: JobContext,
    *,
    article: dict[str, Any],
    article_id: str,
    post_id: int,
    lang: str,
    translation_of: int,
    publisher: Any,
) -> None:
    """Link the new post into the source post's Polylang translation group."""
    if not translation_of:
        ArticleRepo(ctx.pb).update(article_id, {"hreflangStatus": "unverifiable"})
        ctx.warning("translation source has no WordPress post id yet")
        return
    linker = getattr(publisher, "link_translation", None)
    if linker is None:
        ArticleRepo(ctx.pb).update(article_id, {"hreflangStatus": "unverifiable"})
        ctx.warning("publisher cannot link translations")
        return
    try:
        await linker(post_id, lang=lang, translation_of=translation_of)
    except Exception as exc:  # noqa: BLE001 - never fail the article over linking
        ArticleRepo(ctx.pb).update(article_id, {"hreflangStatus": "unverifiable"})
        ctx.warning(
            "translation link failed — install the EzDistro Polylang mu-plugin",
            {"article": article_id, "error": f"{type(exc).__name__}: {exc}"[:300]},
        )
        return
    ctx.info(
        "translation linked",
        {"article": article_id, "lang": lang, "translationOf": translation_of},
    )


async def _verify_hreflang(
    ctx: JobContext, *, article_id: str, url: str, articles: ArticleRepo
) -> None:
    """A language variant is not multilingual until the page advertises hreflang."""
    from app.domain.validation import UnsafeUrlError, validate_url

    status = "unverifiable"
    try:
        validate_url(url)
    except UnsafeUrlError:
        url = ""
    if url:
        try:
            async with httpx.AsyncClient(
                timeout=10.0,
                headers={"User-Agent": "EzDistro-Hreflang-Verify/1.0"},
                follow_redirects=True,
            ) as client:
                response = await client.get(url)
            if response.status_code < 400:
                probe = _HreflangProbe()
                try:
                    probe.feed(response.text[:2_000_000])
                except Exception:  # noqa: BLE001
                    probe.alternates = []
                status = "verified" if probe.alternates else "missing"
        except httpx.HTTPError:
            status = "unverifiable"
    articles.update(article_id, {"hreflangStatus": status})
    if status == "missing":
        ctx.warning(
            "published page has no hreflang alternates — check Polylang and the mu-plugin",
            {"article": article_id, "url": url},
        )
