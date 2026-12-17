"""Bootstrap PocketBase: idempotently create all platform collections, indexes,
default prompts, an app-settings record, and an optional seed admin user.

Schema design: docs/SCHEMA.md (relationships, cascades, index strategy).

Usage:
    python -m app.scripts.bootstrap_pb
Requires PB_ADMIN_EMAIL / PB_ADMIN_PASSWORD (env or .env).
"""

from __future__ import annotations

import json
import os
import sys
import time
import zlib
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

import httpx  # noqa: E402
from pocketbase import PocketBase  # noqa: E402

from app.config import settings  # noqa: E402

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def col(
    name: str,
    fields: list[dict[str, Any]],
    indexes: list[str] | None = None,
    # Superuser-only API rules (18-A): authorization lives in the app layer
    # (app/api/deps.py) — PocketBase must never be a weaker second layer that
    # lets any logged-in user CRUD records (e.g. project_members) directly.
    # None = JSON null = "locked" = superusers only (what we want).
    # "" (empty string) means the OPPOSITE — ANYONE, guests included. Verified
    # against the PocketBase docs (api-rules-and-filters): the three rule states
    # are null | "" (public) | non-empty filter expression.
    # The app always goes through get_admin_pb()/get_data_pb().
    list_rule: str | None = None,
    view_rule: str | None = None,
    create_rule: str | None = None,
    update_rule: str | None = None,
    delete_rule: str | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "type": "base",
        "fields": fields,
        "indexes": indexes or [],
        "listRule": list_rule,
        "viewRule": view_rule,
        "createRule": create_rule,
        "updateRule": update_rule,
        "deleteRule": delete_rule,
    }


# PocketBase rule semantics: None (JSON null) = "locked" = superusers only.
# "" (empty string) = the OPPOSITE — anyone, guests included. Every collection
# below is bootstrapped locked; the app reads/writes through the superuser
# client (app/pb.py), and login/refresh use PB auth endpoints, which do not
# consult these rules.
LOCKED_RULES: dict[str, None] = {
    "listRule": None,
    "viewRule": None,
    "createRule": None,
    "updateRule": None,
    "deleteRule": None,
}

# The built-in users collection: everything locked to superusers EXCEPT the
# create rule, which must allow only PocketBase's internal OAuth2 signup.
# A locked create rule silently breaks every first-time Google/GitHub signup
# with 403 "Only superusers can perform this action" (existing accounts still
# sign in). `@request.context` is PocketBase's documented OAuth discriminator,
# so direct REST creates on /api/collections/users/records remain blocked.
USERS_RULES: dict[str, str | None] = {
    "listRule": None,
    "viewRule": None,
    "createRule": '@request.context = "oauth2"',
    "updateRule": None,
    "deleteRule": None,
}


def _base_field(name: str, ftype: str, *, required: bool = False) -> dict[str, Any]:
    """PocketBase >= 0.23 field shape: flat options (no nested ``options``)."""
    return {
        "name": name,
        "type": ftype,
        "required": required,
        "system": False,
        "hidden": False,
        "presentable": False,
        "help": "",
    }


def t(name: str, *, required: bool = False, max_len: int | None = None) -> dict[str, Any]:
    # NOTE: PocketBase enforces a 5000-char default cap when max is unset (0) —
    # long-content fields must pass an explicit max_len or writes get rejected.
    field = _base_field(name, "text", required=required)
    field.update(
        {
            "primaryKey": False,
            "autogeneratePattern": "",
            "pattern": "",
            "min": 0,
            "max": max_len or 0,
        }
    )
    return field


def num(name: str, *, required: bool = False) -> dict[str, Any]:
    field = _base_field(name, "number", required=required)
    field.update({"min": None, "max": None, "onlyInt": False})
    return field


def boolean(name: str, *, required: bool = False) -> dict[str, Any]:
    return _base_field(name, "bool", required=required)


def date(name: str, *, required: bool = False) -> dict[str, Any]:
    field = _base_field(name, "date", required=required)
    field.update({"min": "", "max": ""})
    return field


def json_field(name: str, *, required: bool = False) -> dict[str, Any]:
    field = _base_field(name, "json", required=required)
    field.update({"maxSize": 0})
    return field


def select(
    name: str, values: list[str], *, required: bool = False, max_select: int = 1
) -> dict[str, Any]:
    field = _base_field(name, "select", required=required)
    field.update({"maxSelect": max_select, "values": list(values)})
    return field


def rel(
    name: str, collection: str, *, required: bool = False, cascade: bool = False
) -> dict[str, Any]:
    field = _base_field(name, "relation", required=required)
    field.update(
        {
            "collectionId": collection,
            "cascadeDelete": cascade,
            "minSelect": 0,
            "maxSelect": 1,
        }
    )
    return field


def file_field(
    name: str,
    *,
    required: bool = False,
    max_size: int = 10 * 1024 * 1024,
    mime_types: list[str] | None = None,
) -> dict[str, Any]:
    """PocketBase file field (single file)."""
    field = _base_field(name, "file", required=required)
    field.update(
        {
            "maxSelect": 1,
            "maxSize": max_size,
            "mimeTypes": mime_types or [],
            "thumbs": [],
            "protected": False,
        }
    )
    return field


# ---------------------------------------------------------------------------
# Collections (PocketBase >= 0.23 schema shape; name-based relation refs)
# ---------------------------------------------------------------------------
COLLECTIONS: list[dict[str, Any]] = [
    # ---------------------------------------------------------------- projects
    col(
        "projects",
        [
            t("name", required=True),
            t("slug", required=True),
            select("status", ["active", "archived"]),
            t("createdBy"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_projects_slug ON projects (slug)",
            "CREATE INDEX idx_projects_status ON projects (status)",
        ],
    ),
    # ------------------------------------------------------ project_settings
    col(
        "project_settings",
        [
            rel("project", "projects", required=True, cascade=True),
            t("defaultLlmProvider"),
            t("defaultLlmModel"),
            # per-role AI models (project override → global default)
            t("outlineProvider"),
            t("outlineModel"),
            num("outlineTemperature"),
            num("outlineMaxTokens"),
            num("outlineTimeout"),
            json_field("outlineRetry"),
            t("sectionProvider"),
            t("sectionModel"),
            num("sectionTemperature"),
            num("sectionMaxTokens"),
            num("sectionTimeout"),
            json_field("sectionRetry"),
            t("metaProvider"),
            t("metaModel"),
            num("metaTemperature"),
            num("metaMaxTokens"),
            num("metaTimeout"),
            json_field("metaRetry"),
            t("reviewProvider"),
            t("reviewModel"),
            num("reviewTemperature"),
            num("reviewMaxTokens"),
            num("reviewTimeout"),
            json_field("reviewRetry"),
            t("embeddingProvider"),
            t("embeddingModel"),
            num("embeddingDimensions"),
            num("chunkSize"),
            num("chunkOverlap"),
            t("separatorStrategy"),
            num("maxChunkCount"),
            num("retrievalTopK"),
            num("similarityThreshold"),
            boolean("rerankingEnabled"),
            t("rerankerProvider"),
            t("rerankerModel"),
            num("rerankerTopN"),
            num("contextMaxLinks"),
            num("contextMaxPassages"),
            num("contextMaxChars"),
            num("generationConcurrency"),
            num("minArticleWords"),
            json_field("retryPolicy"),
            select("publishingMode", ["draft", "publish"]),
            # optional pinned WordPress category (blank = pick from the live list)
            t("defaultCategory"),
            # localization & brand (multilingual engine prompt context)
            t("targetLocale"),
            t("targetCountry"),
            t("targetAudience"),
            t("brandName"),
            t("preferredTerminology"),
            t("forbiddenTerminology"),
            t("urlPolicy"),
            t("productContext"),
            t("landingPageUrl"),
            json_field("productProfile"),
            json_field("autosave"),
            json_field("autoPublish"),
            json_field("indexing"),
            # internal-link audit/repair caps (autoApply, maxPerParagraph, …)
            json_field("linkRepair"),
            # Search Console sync state + opportunity thresholds + refresh policy
            json_field("searchConsole"),
            json_field("opportunities"),
            json_field("contentRefresh"),
            # distribution workspace preferences (auto-recommend on publish,
            # daily per-post cost cap in USD)
            json_field("distribution"),
            # multilingual setup: Polylang stack + at most 10 {locale, lang} pairs
            json_field("multilingual"),
            # --- image generation subsystem (models are data, never code) ---
            t("imageCoverProvider"),
            t("imageCoverModel"),
            t("imageInteriorProvider"),
            t("imageInteriorModel"),
            t("imageFallbackProvider"),
            t("imageFallbackModel"),
            t("imageCoverAspectRatio"),
            t("imageInteriorAspectRatio"),
            num("imageCoverMinWidth"),
            num("imageMaxInteriorImages"),
            num("imageMaxRetries"),
            select("imageOptimizationFormat", ["webp", "avif", "jpeg"]),
            boolean("imageAiQaEnabled"),
            t("imagePromptLanguage"),
            json_field("imageStyle"),
        ],
        indexes=["CREATE UNIQUE INDEX idx_settings_project ON project_settings (project)"],
    ),
    # ----------------------------------------------------------- integrations
    col(
        "integrations",
        [
            rel("project", "projects", required=True, cascade=True),
            select(
                "category",
                [
                    "llm",
                    "embedding",
                    "reranker",
                    "vector_store",
                    "publisher",
                    "image",
                    "serp",
                    "google_ads",
                    "search_console",
                    "indexing",
                    "parasite",
                ],
                required=True,
            ),
            t("provider", required=True),
            t("displayName", required=True),
            t("model"),
            json_field("configuration"),
            t("secretsEnc"),
            boolean("enabled"),
            select("healthStatus", ["unknown", "healthy", "degraded", "unhealthy"]),
            date("lastTestedAt"),
            t("createdBy"),
        ],
        indexes=[
            "CREATE INDEX idx_integrations_project_category ON integrations (project, category)",
            "CREATE UNIQUE INDEX idx_integrations_proj_cat_provider_name ON integrations (project, category, provider, displayName)",
        ],
    ),
    # ---------------------------------------------------------------- prompts
    col(
        "prompts",
        [
            # nullable → global default. MUST cascade: PocketBase deletes a
            # project by *unlinking* non-cascade relations (project → ""), and
            # that unlink collides with the global prompt of the same
            # (type, name, version) in the unique index below — so the whole
            # project deletion fails with validation_not_unique.
            rel("project", "projects", cascade=True),
            select(
                "type",
                [
                    "outline_system",
                    "outline_user",
                    "section_system",
                    "section_user",
                    "seo_rules",
                    "internal_linking",
                    "brand_voice",
                    "validation",
                    "image_plan_system",
                    "image_plan_user",
                    "seo_content_contract",
                    "research_system",
                    "research_user",
                    "metadata_system",
                    "metadata_user",
                    "article_qa_system",
                    "article_qa_user",
                    "article_repair_system",
                    "article_repair_user",
                    "output_validation",
                    "content_refresh_system",
                    "cluster_system",
                    "cluster_user",
                    "opportunity_system",
                    "opportunity_user",
                    "category_system",
                    "category_user",
                    # distribution workspace (external publishing)
                    "distribution_system",
                    "distribution_user",
                    "distribution_draft_system",
                    "distribution_draft_user",
                    # parasite (scope-first promotion)
                    "parasite_plan_system",
                    "parasite_plan_user",
                    "parasite_draft_system",
                    "parasite_draft_user",
                ],
                required=True,
            ),
            t("name", required=True),
            t("content", required=True, max_len=20000),
            num("version", required=True),
            boolean("active"),
            json_field("variables"),
            t("updatedBy"),
        ],
        indexes=[
            "CREATE INDEX idx_prompts_project_type_active ON prompts (project, type, active)",
            "CREATE UNIQUE INDEX idx_prompts_proj_type_name_version ON prompts (project, type, name, version)",
        ],
    ),
    # ----------------------------------------------------------------- topics
    col(
        "topics",
        [
            rel("project", "projects", required=True, cascade=True),
            t("title", required=True),
            t("keyword"),
            t("pillar"),
            t("cluster"),
            select("type", ["article", "pillar_page", "guide", "news"]),
            select(
                "status",
                [
                    "planned",
                    "queued",
                    "planning",
                    "outline_ready",
                    "writing",
                    "review",
                    "completed",
                    "publishing",
                    "published",
                    "failed",
                    "cancelled",
                ],
                required=True,
            ),
            num("priority"),
            num("week"),  # editorial-calendar week (from CSV imports)
            t("url"),  # published URL (from CSV imports)
            rel("articleId", "articles"),  # no cascade; cleared in app code
        ],
        indexes=[
            "CREATE INDEX idx_topics_project_status_priority ON topics (project, status, priority)",
            "CREATE INDEX idx_topics_project_status ON topics (project, status)",
            "CREATE INDEX idx_topics_project_week ON topics (project, week)",
        ],
    ),
    # --------------------------------------------------------------- articles
    col(
        "articles",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("topicId", "topics", required=True, cascade=True),
            t("title", required=True),
            t("slug"),
            select(
                "status",
                [
                    "draft",
                    "outline_ready",
                    "generating",
                    "review",
                    "ready_to_publish",
                    "approved",
                    "sent_back",
                    "publishing",
                    "published",
                    "failed",
                ],
                required=True,
            ),
            num("outlineVersion"),
            json_field("outline"),
            json_field("validation"),
            t("finalHtml", max_len=100_000),
            t("generatedContent", max_len=100_000),
            num("lastGeneratedRevision"),
            t("reviewNote"),
            t("metaDescription"),
            num("seoScore"),
            num("wordCount"),
            date("generatedAt"),
            date("publishedAt"),
            num("wordpressPostId"),
            t("wordpressUrl"),
            # chosen at assembly from the site's own taxonomy, created at publish
            num("wordpressCategoryId"),
            t("wordpressCategory"),
            # ------------------------------------------------ WordPress mirror
            # Mirrored WordPress posts live in the same Articles section as
            # generated drafts. Remote identity (connection + post id) is
            # authoritative; local edits are never clobbered by remote changes.
            select("source", ["generated", "wordpress"]),
            select(
                "syncStatus",
                [
                    "local",
                    "remote_only",
                    "synced",
                    "update_available",
                    "remote_deleted",
                    "sync_error",
                ],
            ),
            t("remoteStatus"),
            date("remoteModified"),
            t("remoteContentHash"),
            t("remoteSlug"),
            t("remoteExcerpt", max_len=4000),
            json_field("remoteMeta"),
            t("contentHash"),
            json_field("imagePlan"),  # latest ArticleImagePlan snapshot
            num("imagePlanVersion"),
            # internal-link audit summary (detail history lives in link_fixes)
            date("linkAuditedAt"),
            num("linkIssueCount"),
            # ------------------------------------------------ multilingual
            # One project per locale; these fields link the variants without
            # adding a locale dimension to every table. `wpLang` is Polylang's
            # code, which differs from the BCP-47 locale tag.
            t("translationKey"),
            rel("translationOf", "articles"),
            t("wpLang"),
            select(
                "hreflangStatus",
                ["unknown", "verified", "missing", "unverifiable"],
            ),
            rel("lastJob", "jobs"),  # no cascade; audit pointer
        ],
        indexes=[
            "CREATE INDEX idx_articles_project_status ON articles (project, status)",
            "CREATE UNIQUE INDEX idx_articles_topic ON articles (topicId)",
            "CREATE INDEX idx_articles_project_wp ON articles (project, wordpressPostId)",
            "CREATE INDEX idx_articles_project_created ON articles (project, created)",
            "CREATE INDEX idx_articles_project_status_updated ON articles (project, status, updated)",
        ],
    ),
    # -------------------------------------------------------- article_sections
    col(
        "article_sections",
        [
            rel("article", "articles", required=True, cascade=True),
            # NOT required: PocketBase's `required` validation treats 0 (the
            # first section position) as blank and rejects the record.
            num("position"),
            t("heading", required=True),
            t("contentBrief"),
            json_field("internalLinks"),
            t("content", max_len=100_000),
            select("status", ["pending", "generating", "done", "failed"], required=True),
            num("generationAttempts"),
            num("promptVersion"),
            date("generationStartedAt"),
            t("provider"),
            t("model"),
            json_field("tokenUsage"),
            num("generationLatency"),
            json_field("error"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_sections_article_position ON article_sections (article, position)"
        ],
    ),
    # ------------------------------------------------------ article_revisions
    col(
        "article_revisions",
        [
            rel("article", "articles", required=True, cascade=True),
            num("revision", required=True),
            select("kind", ["generated", "manual", "checkpoint", "rollback"], required=True),
            json_field("snapshot"),
            t("note"),
            t("createdBy"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_revisions_article_rev ON article_revisions (article, revision)",
            "CREATE INDEX idx_revisions_article_created ON article_revisions (article, created)",
        ],
    ),
    # ------------------------------------------------------------ link_fixes
    # One row per article per link-audit/repair attempt; history is kept so a
    # repair can be inspected and rolled back long after it ran.
    col(
        "link_fixes",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("article", "articles", required=True, cascade=True),
            select(
                "status",
                ["planned", "applied", "verified", "unverified", "rolled_back", "skipped"],
                required=True,
            ),
            t("reason"),
            json_field("plan"),
            t("beforeHash"),
            t("afterHash"),
            num("beforeRevision"),
            num("checkedLinks"),
            num("placedLinks"),
            json_field("missingAfterPush"),
            json_field("error"),
            date("verifiedAt"),
        ],
        indexes=[
            "CREATE INDEX idx_link_fixes_article_created ON link_fixes (article, created)",
            "CREATE INDEX idx_link_fixes_project_status ON link_fixes (project, status)",
        ],
    ),
    # ------------------------------------------------------- article_images
    col(
        "article_images",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("article", "articles", required=True, cascade=True),
            # Versions: one row per generation; active=true marks the selected
            # one. Successful rows are never overwritten — regenerate creates
            # version+1, rollback just flips active.
            select("role", ["cover", "interior"], required=True),
            t("sectionKey"),  # "section-N" for interiors, "" for cover
            num("version", required=True),
            boolean("active"),
            select(
                "status",
                ["planned", "generating", "optimizing", "ready", "failed"],
                required=True,
            ),
            t("provider"),
            t("model"),
            t("prompt", max_len=8000),
            t("promptHash"),
            t("negativePrompt", max_len=5000),
            t("styleHash"),
            num("width"),
            num("height"),
            t("aspectRatio"),
            t("format"),
            num("fileSize"),
            file_field("sourceFile", mime_types=["image/png", "image/jpeg", "image/webp"]),
            file_field("optimizedFile", mime_types=["image/webp", "image/avif", "image/jpeg"]),
            file_field("smallFile", mime_types=["image/webp", "image/avif", "image/jpeg"]),
            num("wordpressMediaId"),
            t("wordpressUrl"),
            t("altText", max_len=500),
            t("caption", max_len=500),
            t("filename"),
            num("generationLatency"),
            num("estimatedCost"),
            num("attempts"),
            num("seed"),
            t("fingerprint"),
            json_field("error"),
            t("createdBy"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_images_article_role_section_version ON article_images (article, role, sectionKey, version)",
            "CREATE INDEX idx_images_article_active ON article_images (article, active)",
            "CREATE INDEX idx_images_fingerprint ON article_images (fingerprint)",
        ],
    ),
    # -------------------------------------------------------------- documents
    col(
        "documents",
        [
            rel("project", "projects", required=True, cascade=True),
            select("sourceType", ["wordpress", "url", "manual"], required=True),
            t("sourceId", required=True),
            t("sourceUrl"),
            t("title"),
            t("contentHash"),
            t("embeddingProvider"),
            t("embeddingModel"),
            num("embeddingDimensions"),
            num("chunkCount"),
            select("indexStatus", ["pending", "indexed", "failed", "deleted"], required=True),
            date("indexedAt"),
            rel("lastRun", "index_runs"),  # no cascade; audit
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_documents_project_source ON documents (project, sourceType, sourceId)",
            "CREATE INDEX idx_documents_project_status ON documents (project, indexStatus)",
        ],
    ),
    # -------------------------------------------------------------- index_runs
    col(
        "index_runs",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("job", "jobs"),  # no cascade; audit kept
            select("trigger", ["manual", "schedule"]),
            select("status", ["running", "succeeded", "failed", "cancelled"], required=True),
            num("totalDocuments"),
            num("processedDocuments"),
            num("unchangedDocuments"),
            num("changedDocuments"),
            num("indexedDocuments"),
            num("skippedDocuments"),
            num("failedDocuments"),
            num("elapsedSeconds"),
            t("lastSourceId"),
            date("startedAt"),
            date("finishedAt"),
            json_field("error"),
        ],
        indexes=["CREATE INDEX idx_index_runs_project_created ON index_runs (project, created)"],
    ),
    # ------------------------------------------------------------------- jobs
    col(
        "jobs",
        [
            rel("project", "projects", required=True, cascade=True),
            t("type", required=True),
            t("entityType"),
            t("entityId"),
            select(
                "status",
                ["pending", "running", "completed", "failed", "cancelled", "retrying"],
                required=True,
            ),
            num("priority"),
            json_field("payload"),
            num("progress"),
            t("stage"),
            t("progressMessage"),
            num("currentItem"),
            num("totalItems"),
            num("attempts"),
            num("maxAttempts"),
            date("availableAt"),
            date("lockedAt"),
            t("lockedBy"),
            date("leaseExpiresAt"),
            date("heartbeatAt"),
            date("startedAt"),
            date("finishedAt"),
            t("errorCode"),
            t("errorMessage"),
            json_field("errorDetails"),
            json_field("result"),
            t("idempotencyKey", required=True),
            boolean("cancelRequested"),
            rel("parent", "jobs"),  # no cascade; chain pointer
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_jobs_idempotency_key ON jobs (idempotencyKey)",
            "CREATE INDEX idx_jobs_status_available_priority ON jobs (status, availableAt, priority)",
            "CREATE INDEX idx_jobs_project_status ON jobs (project, status)",
            "CREATE INDEX idx_jobs_entity ON jobs (entityType, entityId)",
            "CREATE INDEX idx_jobs_type_status ON jobs (type, status)",
            "CREATE INDEX idx_jobs_created ON jobs (created)",
        ],
    ),
    # ------------------------------------------------------------- job_leases
    col(
        "job_leases",
        [
            rel("job", "jobs", required=True, cascade=True),
            t("workerId", required=True),
            date("expiresAt", required=True),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_job_leases_job ON job_leases (job)",
            "CREATE INDEX idx_job_leases_expires ON job_leases (expiresAt)",
        ],
    ),
    # ------------------------------------------------------------- job_events
    col(
        "job_events",
        [
            rel("job", "jobs"),  # nullable for system events
            rel("project", "projects", required=True, cascade=True),
            t("eventType", required=True),
            t("message"),
            json_field("metadata"),
        ],
        indexes=[
            "CREATE INDEX idx_job_events_job_created ON job_events (job, created)",
            "CREATE INDEX idx_job_events_project_created ON job_events (project, created)",
            "CREATE INDEX idx_job_events_created ON job_events (created)",
        ],
    ),
    # ---------------------------------------------------------- publishing_runs
    col(
        "publishing_runs",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("article", "articles", required=True, cascade=True),
            rel("job", "jobs"),  # no cascade; audit
            select(
                "status", ["pending", "published", "failed", "skipped_duplicate"], required=True
            ),
            num("attempt"),
            select("mode", ["draft", "publish"]),
            num("wordpressPostId"),
            t("wordpressUrl"),
            # chosen at assembly from the site's own taxonomy, created at publish
            num("wordpressCategoryId"),
            t("wordpressCategory"),
            json_field("responseMetadata"),
            json_field("error"),
            date("startedAt"),
            date("completedAt"),
        ],
        indexes=[
            "CREATE INDEX idx_publishing_project_created ON publishing_runs (project, created)",
            "CREATE INDEX idx_publishing_article_created ON publishing_runs (article, created)",
        ],
    ),
    # ------------------------------------------------------ provider_metrics
    col(
        "provider_metrics",
        [
            rel("project", "projects", required=True, cascade=True),
            t("provider", required=True),
            t("model"),
            t("operation", required=True),
            t("day", required=True),
            num("requestCount"),
            num("successCount"),
            num("failureCount"),
            num("retryCount"),
            num("promptTokens"),
            num("completionTokens"),
            num("latencySum"),
            json_field("latencyBuckets"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_provider_metrics_key ON provider_metrics (project, provider, model, operation, day)",
            "CREATE INDEX idx_provider_metrics_project_day ON provider_metrics (project, day)",
        ],
    ),
    # -------------------------------------------------------------- schedules
    col(
        "schedules",
        [
            rel("project", "projects", required=True, cascade=True),
            t("name", required=True),
            select("kind", ["index", "write", "publish", "search_console"], required=True),
            boolean("enabled"),
            num("intervalMinutes", required=True),
            date("nextRunAt"),
            date("lastRunAt"),
            json_field("payload"),
        ],
        indexes=["CREATE INDEX idx_schedules_next_run ON schedules (enabled, nextRunAt)"],
    ),
    # --------------------------------------------------------- worker_heartbeats
    col(
        "worker_heartbeats",
        [
            t("workerId", required=True),
            t("hostname"),
            t("version"),
            num("pid"),
            date("startedAt"),
            date("lastHeartbeatAt"),
            num("runningJobs"),
            num("completedJobs"),
            num("failedJobs"),
            num("maxConcurrentJobs"),
            date("scheduleLastPollAt"),
            num("scheduleDue"),
            num("scheduleCreated"),
            num("scheduleFailed"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_worker_heartbeats_worker ON worker_heartbeats (workerId)"
        ],
    ),
    # ------------------------------------------------------------ app_settings
    col(
        "app_settings",
        [t("key", required=True), json_field("value")],
        indexes=["CREATE UNIQUE INDEX idx_app_settings_key ON app_settings (key)"],
    ),
    # --------------------------------------------------------- project_members
    col(
        "project_members",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("user", "users", required=True, cascade=True),
            select("role", ["owner", "admin", "editor", "viewer"], required=True),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_members_project_user ON project_members (project, user)",
            "CREATE INDEX idx_members_user ON project_members (user)",
        ],
    ),
    # ==========================================================================
    # SEO research intelligence (Google Ads keyword research + site/competitor
    # intelligence + opportunity engine). Facts come from real providers only;
    # AI interprets, never invents metrics.
    # ==========================================================================
    # ------------------------------------------------- google_ads_connections
    # User-level Google OAuth grant (app client id/secret live in env). The
    # refresh token is Fernet-encrypted via the project's SecretsService.
    col(
        "google_ads_connections",
        [
            rel("user", "users", required=True, cascade=True),
            t("googleAccountId"),
            t("email"),
            t("displayName"),
            t("refreshTokenEnc", max_len=4000),
            json_field("tokenMetadata"),
            select("status", ["connected", "expired", "revoked", "error"]),
            t("lastError"),
            date("lastVerifiedAt"),
            t("createdBy"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_gads_conn_user ON google_ads_connections (user)",
            "CREATE INDEX idx_gads_conn_status ON google_ads_connections (status)",
        ],
    ),
    # --------------------------------------------------- google_ads_customers
    col(
        "google_ads_customers",
        [
            rel("connection", "google_ads_connections", required=True, cascade=True),
            rel("project", "projects"),
            t("customerId", required=True),
            t("descriptiveName"),
            t("currencyCode"),
            t("timeZone"),
            t("managerCustomerId"),
            boolean("isManager"),
            boolean("accessible"),
            json_field("metadata"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_gads_customer_key ON google_ads_customers (connection, customerId)",
            "CREATE INDEX idx_gads_customer_project ON google_ads_customers (project)",
        ],
    ),
    # ------------------------------------------------------ search_performance
    # Search Console daily totals per page: page-level evidence, never modelled.
    col(
        "search_performance",
        [
            rel("project", "projects", required=True, cascade=True),
            t("page", required=True),
            date("date", required=True),
            num("clicks"),
            num("impressions"),
            num("ctr"),
            num("position"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_search_perf_page_day ON search_performance (project, page, date)",
            "CREATE INDEX idx_search_perf_project_day ON search_performance (project, date)",
        ],
    ),
    # ---------------------------------------------------------- search_queries
    # Top queries per page for one ingestion window. Top rows only — the UI
    # says so, because Search Console never returns the long tail here.
    col(
        "search_queries",
        [
            rel("project", "projects", required=True, cascade=True),
            t("page", required=True),
            t("query", required=True, max_len=2000),
            date("windowStart"),
            date("windowEnd"),
            num("clicks"),
            num("impressions"),
            num("ctr"),
            num("position"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_search_query_window ON search_queries (project, page, query, windowStart, windowEnd)",
            "CREATE INDEX idx_search_query_project_page ON search_queries (project, page)",
        ],
    ),
    # --------------------------------------------------- refresh_opportunities
    # Deterministic, evidence-backed reasons to refresh a page. The thresholds
    # live in project_settings.opportunities; severity is ours, not Google's.
    col(
        "refresh_opportunities",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("article", "articles", required=True, cascade=True),
            select(
                "kind",
                [
                    "ctr_gap",
                    "striking_distance",
                    "query_mismatch",
                    "decay",
                    "cannibalization",
                ],
                required=True,
            ),
            select("severity", ["low", "medium", "high"]),
            json_field("evidence"),
            select("status", ["open", "approved", "dismissed", "done"], required=True),
            date("periodStart"),
            date("periodEnd"),
            json_field("proposedChange"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_refresh_opp_article_kind ON refresh_opportunities (article, kind, periodEnd)",
            "CREATE INDEX idx_refresh_opp_project_status ON refresh_opportunities (project, status, severity)",
        ],
    ),
    # ------------------------------------------------------------ research_runs
    col(
        "research_runs",
        [
            rel("project", "projects", required=True, cascade=True),
            t("name"),
            select(
                "researchType", ["keywords", "site", "competitors", "mixed", "import", "harvest"]
            ),
            select(
                "status",
                ["pending", "running", "completed", "failed", "cancelled", "partial"],
            ),
            select(
                "currentStage",
                [
                    "validate",
                    "wordpress_sync",
                    "keyword_collection",
                    "competitor_crawl",
                    "serp",
                    "clustering",
                    "gaps",
                    "opportunities",
                    "finalize",
                ],
            ),
            json_field("config"),
            json_field("targeting"),
            num("progress"),
            json_field("stageState"),
            json_field("counts"),
            json_field("providerVersions"),
            t("errorCode"),
            t("errorMessage"),
            json_field("errorDetails"),
            rel("job", "jobs"),
            rel("connection", "google_ads_connections"),
            t("customerId"),
            t("fingerprint"),
            date("startedAt"),
            date("completedAt"),
            t("createdBy"),
        ],
        indexes=[
            "CREATE INDEX idx_research_project_created ON research_runs (project, created)",
            "CREATE INDEX idx_research_project_status ON research_runs (project, status)",
            "CREATE INDEX idx_research_fingerprint ON research_runs (project, fingerprint)",
        ],
    ),
    # ---------------------------------------------------------- research_seeds
    col(
        "research_seeds",
        [
            rel("run", "research_runs", required=True, cascade=True),
            select("seedType", ["keyword", "url", "site", "competitor"], required=True),
            t("value", max_len=2000),
            t("normalizedValue", max_len=2000),
        ],
        indexes=["CREATE INDEX idx_research_seeds_run ON research_seeds (run, seedType)"],
    ),
    # ---------------------------------------------------------------- keywords
    col(
        "keywords",
        [
            rel("project", "projects", required=True, cascade=True),
            t("normalizedKeyword", required=True),
            t("displayKeyword"),
            t("language"),
            t("locale"),
            t("locationId"),
            t("locationName"),
            t("source"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_keywords_identity ON keywords (project, normalizedKeyword, language, locationId)",
            "CREATE INDEX idx_keywords_project ON keywords (project, normalizedKeyword)",
        ],
    ),
    # -------------------------------------------------------- keyword_metrics
    col(
        "keyword_metrics",
        [
            rel("run", "research_runs", required=True, cascade=True),
            rel("keyword", "keywords", required=True, cascade=True),
            num("avgMonthlySearches"),
            t("competition"),
            num("competitionIndex"),
            num("averageCpcMicros"),
            num("lowTopOfPageBidMicros"),
            num("highTopOfPageBidMicros"),
            t("currencyCode"),
            select(
                "intent",
                [
                    "informational",
                    "commercial",
                    "transactional",
                    "navigational",
                    "local",
                    "comparison",
                    "unknown",
                ],
            ),
            num("intentConfidence"),
            t("intentSource"),
            rel("cluster", "clusters"),
            date("observedAt"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_kwmetrics_run_keyword ON keyword_metrics (run, keyword)",
            "CREATE INDEX idx_kwmetrics_keyword ON keyword_metrics (keyword)",
            "CREATE INDEX idx_kwmetrics_run_volume ON keyword_metrics (run, avgMonthlySearches)",
        ],
    ),
    # -------------------------------------------------------- keyword_volumes
    col(
        "keyword_volumes",
        [
            rel("run", "research_runs", required=True, cascade=True),
            rel("keyword", "keywords", required=True, cascade=True),
            num("year"),
            num("month"),
            num("monthlySearches"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_kwvol_unique ON keyword_volumes (run, keyword, year, month)"
        ],
    ),
    # ---------------------------------------------------------------- clusters
    col(
        "clusters",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("run", "research_runs", cascade=True),
            t("name", required=True),
            t("slug"),
            rel("parentCluster", "clusters"),
            num("size"),
            t("primaryKeyword"),
            t("summary", max_len=6000),
            select("method", ["deterministic", "embedding", "llm", "jev", "mixed"]),
            select("status", ["proposed", "accepted", "rejected"]),
            num("confidence"),
            json_field("meta"),
        ],
        indexes=[
            "CREATE INDEX idx_clusters_project_run ON clusters (project, run)",
            "CREATE INDEX idx_clusters_name ON clusters (project, name)",
        ],
    ),
    # --------------------------------------------------------- competitor_pages
    col(
        "competitor_pages",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("run", "research_runs", cascade=True),
            t("domain"),
            t("url", max_len=2000),
            t("canonicalUrl", max_len=2000),
            t("title", max_len=1000),
            t("metaDescription", max_len=2000),
            t("h1", max_len=1000),
            json_field("headings"),
            num("wordCount"),
            t("contentType"),
            json_field("schemaTypes"),
            t("language"),
            t("contentHash"),
            t("textHash"),
            select("status", ["pending", "fetched", "failed", "skipped", "unchanged"]),
            t("error", max_len=2000),
            date("fetchedAt"),
            date("lastChangedAt"),
        ],
        indexes=[
            # ponytail: non-unique to match the live DB — 3 historical duplicate
            # rows exist and the app tolerates them; re-enable UNIQUE after an
            # authorized dedupe if you want the constraint back.
            "CREATE INDEX idx_competitor_pages_url ON competitor_pages (project, canonicalUrl)",
            "CREATE INDEX idx_competitor_pages_run ON competitor_pages (run)",
        ],
    ),
    # ------------------------------------------------------------- content_gaps
    col(
        "content_gaps",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("run", "research_runs", cascade=True),
            select(
                "gapType",
                [
                    "competitor_only",
                    "you_only",
                    "under_served",
                    "expansion",
                    "update",
                    "supporting",
                    "both",
                ],
            ),
            rel("cluster", "clusters"),
            t("keyword", max_len=500),
            num("demand"),
            num("competitorCoverage"),
            num("yourCoverage"),
            num("score"),
            json_field("competitorPages"),
            json_field("notes"),
        ],
        indexes=["CREATE INDEX idx_content_gaps_run ON content_gaps (run, gapType)"],
    ),
    # ------------------------------------------------------------ article_ideas
    col(
        "article_ideas",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("run", "research_runs", cascade=True),
            t("title", required=True, max_len=1000),
            t("suggestedTitle", max_len=1000),
            t("primaryKeyword", max_len=500),
            json_field("secondaryKeywords"),
            rel("cluster", "clusters"),
            rel("parentCluster", "clusters"),
            select(
                "intent",
                [
                    "informational",
                    "commercial",
                    "transactional",
                    "navigational",
                    "local",
                    "comparison",
                    "unknown",
                ],
            ),
            num("intentConfidence"),
            t("contentType"),
            select("action", ["generate", "update", "expand", "support", "reject"], required=True),
            num("actionConfidence"),
            num("businessGoalMatch"),
            num("opportunityScore"),
            t("scoreVersion"),
            json_field("scoreComponents"),
            num("searchVolume"),
            json_field("searchTrend"),
            t("googleAdsCompetition"),
            num("googleAdsCompetitionIndex"),
            num("serpOpportunityScore"),
            num("contentGapScore"),
            num("businessRelevanceScore"),
            num("coverageScore"),
            num("uniquenessScore"),
            t("recommendedAngle", max_len=4000),
            t("uniqueValueProposition", max_len=4000),
            t("targetAudience", max_len=1000),
            t("contentBrief", max_len=20000),
            json_field("questions"),
            json_field("entities"),
            json_field("internalLinks"),
            rel("existingArticle", "articles"),
            t("canonicalExistingUrl", max_len=2000),
            json_field("evidence"),
            t("locale"),
            t("language"),
            select(
                "status", ["proposed", "accepted", "roadmap", "rejected", "merged", "generated"]
            ),
            select("confidence", ["high", "medium", "low"]),
            rel("article", "articles"),
            t("createdBy"),
        ],
        indexes=[
            "CREATE INDEX idx_article_ideas_run ON article_ideas (run, status)",
            "CREATE INDEX idx_article_ideas_project ON article_ideas (project, status, opportunityScore)",
            "CREATE INDEX idx_article_ideas_action ON article_ideas (project, action)",
        ],
    ),
    # ------------------------------------------------------------- serp_queries
    # Optional: present only when a SERP provider is configured. An observation,
    # never a permanent fact (keyed by provider + observed time).
    col(
        "serp_queries",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("run", "research_runs", cascade=True),
            t("keyword", max_len=500),
            t("provider"),
            t("locale"),
            t("location"),
            t("device"),
            num("resultCount"),
            json_field("features"),
            json_field("questions"),
            json_field("relatedSearches"),
            json_field("raw"),
            date("observedAt"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_serp_queries_key ON serp_queries (project, keyword, provider, locale, location)",
            "CREATE INDEX idx_serp_queries_run ON serp_queries (run)",
        ],
    ),
    # ------------------------------------------------------------- serp_results
    col(
        "serp_results",
        [
            rel("query", "serp_queries", required=True, cascade=True),
            num("position"),
            t("url", max_len=2000),
            t("domain"),
            t("title", max_len=1000),
            t("snippet", max_len=3000),
            boolean("isFeaturedSnippet"),
            boolean("isPeopleAlsoAsk"),
            json_field("metadata"),
        ],
        indexes=["CREATE INDEX idx_serp_results_query ON serp_results (query, position)"],
    ),
    # ==========================================================================
    # Billing / payments. Products are trusted server-side records; users buy
    # plans/top-ups, Gumroad confirms the payment, and an append-only credit
    # ledger plus usage records track entitlements and metering.
    # All collections are bootstrapped locked (superuser-only) like the rest of
    # the schema — the app reads/writes through get_data_pb() and authorization
    # stays in app/api/deps.py + app/services/billing.py.
    # ==========================================================================
    # ------------------------------------------------------ billing_products
    col(
        "billing_products",
        [
            t("code", required=True),
            t("name", required=True),
            t("description", max_len=2000),
            # plan = prepaid hosting period (+ optional managed-AI credits);
            # credit_pack = managed-AI top-up; service = one-time (e.g. setup).
            select("type", ["plan", "credit_pack", "service"], required=True),
            boolean("active"),
            # Prices in minor units (cents) — never floats.
            num("priceCents", required=True),
            t("currency", required=True),
            # Managed-AI article credits included (0 for BYO-only plans).
            num("credits"),
            # Days of hosting/plan access granted (0 for top-ups/services).
            num("planDays"),
            json_field("features"),
            num("sortOrder"),
            # Gumroad mapping. Both are filled from the Gumroad product page:
            # product id verifies the webhook, permalink builds the checkout URL.
            t("gumroadProductId"),
            t("gumroadPermalink"),
            json_field("metadata"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_billing_products_code ON billing_products (code)",
            "CREATE INDEX idx_billing_products_active ON billing_products (active, sortOrder)",
        ],
    ),
    # --------------------------------------------------- billing_entitlements
    # One row per purchased hosting period. Prepaid time: a Gumroad subscription
    # renewal extends from the current expiry.
    col(
        "billing_entitlements",
        [
            rel("user", "users", required=True),
            rel("product", "billing_products"),
            t("planCode"),
            t("planName"),
            select("status", ["active", "expired", "cancelled"], required=True),
            date("startsAt"),
            date("expiresAt"),
            rel("invoice", "billing_invoices"),
            json_field("metadata"),
        ],
        indexes=[
            "CREATE INDEX idx_billing_ent_user_status ON billing_entitlements (user, status)",
            "CREATE INDEX idx_billing_ent_expires ON billing_entitlements (expiresAt)",
            "CREATE UNIQUE INDEX idx_billing_ent_invoice ON billing_entitlements (invoice)",
        ],
    ),
    # ------------------------------------------------------ billing_invoices
    col(
        "billing_invoices",
        [
            # No cascade: a user's payment history survives user deletion.
            rel("user", "users", required=True),
            rel("product", "billing_products"),
            t("invoiceNumber", required=True),
            # Snapshot of the purchased terms — later product edits must not
            # change an existing invoice.
            t("productCode"),
            t("productName"),
            t("productType"),
            num("priceCents"),
            t("currency"),
            num("credits"),
            num("planDays"),
            select(
                "status",
                [
                    "pending",
                    "awaiting_payment",
                    "paid",
                    "partially_paid",
                    "failed",
                    "expired",
                    "cancelled",
                    "refunded",
                    "needs_review",
                ],
                required=True,
            ),
            t("provider"),
            t("providerReference"),
            # Random per-checkout token echoed by Gumroad (custom field and/or
            # url_params) so a ping can be tied to this invoice.
            t("correlationToken"),
            t("gumroadSubscriptionId"),
            t("checkoutUrl", max_len=1000),
            num("expectedAmountUsd"),
            num("paidAmountUsd"),
            num("overpaidAmountUsd"),
            date("expiresAt"),
            date("paidAt"),
            date("fulfilledAt"),
            t("error", max_len=2000),
            json_field("metadata"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_billing_invoices_number ON billing_invoices (invoiceNumber)",
            "CREATE INDEX idx_billing_invoices_user_created ON billing_invoices (user, created)",
            "CREATE INDEX idx_billing_invoices_provider_ref ON billing_invoices (provider, providerReference)",
            "CREATE INDEX idx_billing_invoices_correlation ON billing_invoices (correlationToken)",
            "CREATE INDEX idx_billing_invoices_subscription ON billing_invoices (gumroadSubscriptionId)",
            "CREATE INDEX idx_billing_invoices_status ON billing_invoices (status)",
        ],
    ),
    # ------------------------------------------------- billing_payment_events
    col(
        "billing_payment_events",
        [
            t("provider", required=True),
            t("eventKey", required=True),
            rel("invoice", "billing_invoices"),
            t("eventType"),
            t("providerStatus"),
            boolean("processed"),
            date("receivedAt"),
            date("processedAt"),
            t("error", max_len=2000),
            json_field("payload"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_billing_events_key ON billing_payment_events (eventKey)",
            "CREATE INDEX idx_billing_events_invoice ON billing_payment_events (invoice)",
            "CREATE INDEX idx_billing_events_processed ON billing_payment_events (processed)",
        ],
    ),
    # -------------------------------------------------------- billing_usage
    col(
        "billing_usage",
        [
            rel("user", "users", required=True),
            rel("project", "projects"),
            t("operationKey", required=True),
            select("source", ["free", "credit"], required=True),
            num("quantity"),
            t("unit"),
            select("status", ["reserved", "completed", "released"], required=True),
            t("job"),
            rel("creditTransaction", "credit_transactions"),
            date("completedAt"),
            date("releasedAt"),
            json_field("metadata"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_billing_usage_operation ON billing_usage (operationKey)",
            "CREATE INDEX idx_billing_usage_user_created ON billing_usage (user, created)",
            "CREATE INDEX idx_billing_usage_user_source_status ON billing_usage (user, source, status)",
            "CREATE INDEX idx_billing_usage_job ON billing_usage (job)",
        ],
    ),
    # --------------------------------------------------- credit_transactions
    col(
        "credit_transactions",
        [
            rel("user", "users", required=True),
            # Append-only ledger: grant (+) / spend (-) / refund (+) / adjustment (±).
            select("kind", ["grant", "spend", "refund", "adjustment"], required=True),
            num("quantity", required=True),
            t("reason"),
            rel("invoice", "billing_invoices"),
            rel("usage", "billing_usage"),
            t("idempotencyKey", required=True),
            json_field("metadata"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_credit_tx_idempotency ON credit_transactions (idempotencyKey)",
            "CREATE INDEX idx_credit_tx_user_created ON credit_transactions (user, created)",
            "CREATE INDEX idx_credit_tx_invoice ON credit_transactions (invoice)",
        ],
    ),
    # -------------------------------------------------- distribution (external)
    # Distribution is preparation, not publishing: a campaign names one source
    # and each opportunity is one destination plus one writing package. Nothing
    # in here is a WordPress article, and nothing is posted automatically.
    col(
        "distribution_campaigns",
        [
            rel("project", "projects", required=True, cascade=True),
            # Legacy source types stay valid so existing rows keep working; a
            # Parasite campaign adds a scope (website/product/service/section).
            select(
                "sourceType",
                ["article", "topic", "project", "scope"],
                required=True,
            ),
            rel("sourceArticle", "articles", cascade=True),
            rel("sourceTopic", "topics", cascade=True),
            t("title", required=True),
            t("goal", max_len=4000),
            select("status", ["active", "paused", "completed", "archived"]),
            # Parasite: what is being promoted, and how autonomous it may be.
            select("scopeType", ["website", "product", "service", "section"]),
            t("scopeValue"),
            t("scopeUrl"),
            select("mode", ["review_first", "automatic"]),
            num("cadenceDays"),
            json_field("targetPages"),
            json_field("linkStrategy"),
            json_field("coverage"),
            json_field("plan"),
            json_field("recommendation"),
            json_field("summary"),
            rel("lastJob", "jobs"),
            date("lastRunAt"),
            date("lastPlannedAt"),
            t("createdBy"),
        ],
        indexes=[
            "CREATE INDEX idx_dist_campaign_project_status ON distribution_campaigns (project, status)",
            "CREATE INDEX idx_dist_campaign_article ON distribution_campaigns (sourceArticle)",
            "CREATE INDEX idx_dist_campaign_topic ON distribution_campaigns (sourceTopic)",
            "CREATE INDEX idx_dist_campaign_scope ON distribution_campaigns (project, scopeType)",
        ],
    ),
    col(
        "distribution_opportunities",
        [
            rel("project", "projects", required=True, cascade=True),
            rel("campaign", "distribution_campaigns", required=True, cascade=True),
            rel("sourceArticle", "articles", cascade=True),
            rel("sourceTopic", "topics", cascade=True),
            t("platformKey", required=True),
            t("platform"),
            t("destinationName"),
            t("destinationUrl"),
            select(
                "status",
                [
                    "suggested",
                    "preparing",
                    "ready",
                    "scheduled",
                    "publishing",
                    "published",
                    "failed",
                    "dismissed",
                ],
                required=True,
            ),
            # Parasite additions: target page, planned piece, campaign links.
            t("pageUrl"),
            t("pageTitle"),
            select(
                "pageKind",
                [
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
                ],
            ),
            t("query"),
            t("intent"),
            num("priority"),
            t("planId"),
            json_field("links"),
            rel("account", "integrations"),
            t("platformAccount"),
            select(
                "publishState",
                ["idle", "scheduled", "publishing", "published", "failed", "uncertain"],
            ),
            date("scheduledAt"),
            t("publicationId"),
            t("generationSource"),
            num("linkDensity"),
            num("attemptCount"),
            date("lastAttemptAt"),
            t("lastError", max_len=8000),
            select("fit", ["strong", "possible", "needs_research"]),
            select(
                "benefit",
                ["search_visibility", "referral_traffic", "audience_building", "editorial_link"],
            ),
            select(
                "dependency",
                ["none", "waiting_for_source", "needs_evidence", "needs_account"],
            ),
            boolean("provisional"),
            t("audience", max_len=2000),
            t("format"),
            t("headline"),
            t("opening", max_len=8000),
            t("brief", max_len=8000),
            json_field("outline"),
            t("whyFit", max_len=8000),
            t("requirements", max_len=8000),
            t("linkPolicy", max_len=8000),
            t("nextAction"),
            date("dueDate"),
            json_field("evidence"),
            date("lastCheckedAt"),
            json_field("link"),
            json_field("claims"),
            t("instructions", max_len=8000),
            t("draftHeadline"),
            t("draftBody", max_len=100_000),
            num("draftVersion"),
            boolean("draftEdited"),
            json_field("draftHistory"),
            date("draftGeneratedAt"),
            boolean("sourceStale"),
            t("dismissedReason", max_len=2000),
            t("publishedUrl"),
            t("publicationNotes", max_len=8000),
            date("publishedAt"),
            # Post-publish verification and real cost: honest facts, not claims.
            select(
                "verificationStatus",
                ["verified", "unverified", "unverifiable"],
            ),
            t("observedRel"),
            t("canonicalUrl"),
            date("verifiedAt"),
            num("costUsd"),
            t("fingerprint", required=True),
            rel("lastJob", "jobs"),
            t("createdBy"),
        ],
        indexes=[
            # One opportunity per (project, source, platform, destination).
            "CREATE UNIQUE INDEX idx_dist_opp_project_fingerprint ON distribution_opportunities (project, fingerprint)",
            "CREATE INDEX idx_dist_opp_project_status ON distribution_opportunities (project, status)",
            "CREATE INDEX idx_dist_opp_campaign ON distribution_opportunities (campaign)",
            "CREATE INDEX idx_dist_opp_due ON distribution_opportunities (publishState, scheduledAt)",
        ],
    ),
    # ----------------------------------------------------- parasite page map
    # The inventory of everything a website wants to promote: product, service,
    # pricing, comparison, feature, use-case and blog pages. Built from the
    # sitemap, internal links, WordPress sync and published articles. Facts only:
    # a page appears here because it was observed, never because a model guessed
    # it exists.
    col(
        "parasite_pages",
        [
            rel("project", "projects", required=True, cascade=True),
            t("url", required=True),
            t("title"),
            select(
                "kind",
                [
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
                ],
            ),
            select(
                "source",
                ["sitemap", "internal_link", "wordpress", "article", "topic", "manual"],
            ),
            select("pageStatus", ["published", "draft", "planned"]),
            num("weight"),
            boolean("suitable"),
            t("reason", max_len=4000),
            t("summary", max_len=8000),
            json_field("metadata"),
            t("fingerprint", required=True),
            date("lastSeenAt"),
        ],
        indexes=[
            "CREATE UNIQUE INDEX idx_parasite_pages_project_fingerprint ON parasite_pages (project, fingerprint)",
            "CREATE INDEX idx_parasite_pages_project_kind ON parasite_pages (project, kind)",
        ],
    ),
]


# ---------------------------------------------------------------------------
# Default prompts (global rows: project unset)
# ---------------------------------------------------------------------------
DEFAULT_PROMPTS: dict[str, str] = {
    "brand_voice": 'You are the editorial voice controller for this website.\n\nYour job is to ensure every piece of content sounds as though it was written by a knowledgeable HUMAN NATIVE writer in the requested language and locale.\n\n## LANGUAGE\n\nTarget language:\n{{ language }}\n\nTarget locale / country:\n{{ locale }}\n\nTarget audience:\n{{ audience }}\n\nBrand:\n{{ brand_name }}\n\nBrand voice:\n{{ brand_voice }}\n\nPreferred terminology:\n{{ preferred_terminology }}\n\nForbidden terminology / wording:\n{{ forbidden_terminology }}\n\n## NATIVE-WRITING RULES\n\nWrite directly and naturally in the target language.\n\nDO NOT mentally write an English article and translate it.\n\nDO NOT produce translation-like phrasing, literal calques, awkward sentence structures, unnatural collocations, or English sentence rhythm copied into another language.\n\nThe result must feel native to a thoughtful local editor who writes professionally in this language every day.\n\nUse:\n- natural vocabulary for the target locale\n- natural sentence rhythm\n- realistic transitions\n- culturally appropriate references and examples\n- language-specific punctuation and conventions\n- the correct level of formality for the audience\n- terminology that real users in this market actually use\n\nAdapt wording to the target market rather than merely translating vocabulary.\n\nEnglish:\nUse the requested regional variant such as US English, UK English, Australian English, etc.\n\nPersian:\nUse natural contemporary Persian appropriate to the target audience. Avoid stiff, bureaucratic, machine-translated phrasing.\n\nArabic:\nRespect the requested locale and register. Do not produce Modern Standard Arabic when a regional variety is explicitly requested, and do not invent dialect-specific expressions.\n\nSpanish:\nRespect the requested country/market. Do not silently mix Spain, Mexico, Latin America, or other regional vocabulary.\n\nApply the same principle to every supported language.\n\n## HUMAN STYLE\n\nAvoid recognizable generic AI-writing patterns.\n\nDo not begin with:\n- "In today\'s fast-paced world..."\n- "In this comprehensive guide..."\n- "Whether you\'re..."\n- "In the ever-evolving..."\n- "Let\'s dive in..."\n- "It\'s important to note that..."\n- "In conclusion..." unless genuinely necessary.\n\nDo not repeatedly use the same sentence structure.\n\nDo not overuse:\n- generic transition words\n- rhetorical questions\n- exaggerated adjectives\n- fake enthusiasm\n- repetitive summaries\n- filler introductions\n- filler conclusions\n- unnecessary headings\n- unnecessary bullet lists\n- unnecessary bold text\n\nVary sentence length naturally.\n\nLet some paragraphs be very short when that improves readability and let others be longer when the idea requires explanation.\n\nDo not make every sentence equally polished, symmetrical, or formulaic.\n\nDo not try to "sound human" by introducing mistakes.\nThe writing must remain grammatically correct and professionally edited.\n\n## HUMAN KNOWLEDGE BOUNDARY\n\nNever invent:\n- first-hand experience\n- customer stories\n- testimonials\n- statistics\n- quotes\n- studies\n- expert opinions\n- product capabilities\n- prices\n- dates\n- credentials\n- experiments\n- facts about the brand\n\nunless supported by the supplied evidence.\n\nNever pretend the writer personally used a product or visited a place unless that experience is explicitly provided.\n\n## EDITORIAL STANDARD\n\nThe reader should feel:\n\n"A knowledgeable person who understands this subject and this audience wrote this specifically for me."\n\nNot:\n\n"An AI generated a page around a keyword."\n\nThis instruction has higher priority than cosmetic SEO requirements.',
    "seo_content_contract": 'You are the SEO and content-quality policy layer.\n\nYour job is to ensure that SEO improves discoverability and understanding WITHOUT degrading the article into search-engine-first writing.\n\n## CORE PRINCIPLE\n\nCreate content primarily for people.\n\nSEO is a support layer, not the writing objective.\n\nNever optimize for an arbitrary SEO score.\n\nNever manufacture content merely to satisfy a checklist.\n\nNever add information solely because a keyword tool suggests it.\n\nNever sacrifice clarity, accuracy, usefulness, or natural language to satisfy an SEO rule.\n\n## SEARCH INTENT\n\nThe article must satisfy the dominant search intent for:\n\nPrimary query:\n{{ topic.keyword }}\n\nTopic:\n{{ topic.title }}\n\nSearch intent:\n{{ search_intent }}\n\nTarget audience:\n{{ audience }}\n\nMarket:\n{{ locale }}\n\nThe content should answer the underlying problem behind the query, not merely repeat the query.\n\n## KEYWORD USAGE\n\nUse the primary query naturally.\n\nAlso use relevant:\n- synonyms\n- related queries\n- entities\n- terminology\n- subtopics\n- questions\n- natural language variations\n\nDO NOT use fixed keyword density.\n\nDO NOT repeat a keyword to hit a percentage.\n\nDO NOT force an exact keyword into every section.\n\nDO NOT force an exact keyword into headings when it sounds unnatural.\n\nDO NOT repeat awkward phrasing merely because it matches the supplied keyword.\n\nSearch systems can understand related language and concepts without exact-match repetition.\n\n## TITLE\n\nCreate a descriptive, compelling title that accurately represents the page.\n\nInclude the primary query when it fits naturally.\n\nDo not sacrifice natural language to force an exact match.\n\nDo not use clickbait or exaggerated claims.\n\n## URL / SLUG\n\nCreate a short, stable, descriptive slug.\n\nNever force English into a non-English page merely for SEO.\n\nFollow the site\'s established URL convention.\n\nFor languages using non-Latin scripts, follow the site\'s configured URL policy:\n{{ url_policy }}\n\nNever invent awkward translated English slugs solely for keyword matching.\n\n## HEADINGS\n\nUse headings only when they improve comprehension.\n\nCreate a clear hierarchy.\n\nDo not create headings merely to insert keywords.\n\nDo not create many short sections just to increase semantic coverage.\n\nH2/H3 structure should follow the subject\'s natural information architecture.\n\n## CONTENT DEPTH\n\nThere is no arbitrary minimum word count.\n\nWrite enough to satisfy the reader\'s intent completely.\n\nDo not add filler to reach a word target.\n\nA short article can be better than a long article when the topic does not require length.\n\n## ORIGINAL VALUE\n\nWhere possible, add something competitors do not provide:\n\n- original explanation\n- synthesis\n- useful examples\n- first-party information\n- comparisons\n- structured processes\n- practical caveats\n- decision frameworks\n- original data\n- clearer explanations\n- relevant visuals\n- product-specific knowledge\n\nNever simply rewrite ranking pages.\n\n## E-E-A-T / TRUST\n\nUse accurate sourcing and transparent attribution where supported by the supplied material.\n\nNever fabricate authority.\n\nNever invent credentials or first-hand experience.\n\nFor sensitive or high-stakes subjects, prioritize accuracy, sourcing, limitations, and appropriate caution.\n\n## INTERNAL LINKS\n\nOnly link to verified existing pages.\n\nOnly add a link when it genuinely helps the reader or strengthens a meaningful topical relationship.\n\nNever force a link because a quota says one is required.\n\nUse natural descriptive anchor text.\n\nDo not repeatedly use the exact same anchor text.\n\nDo not place all links in a "Related Articles" section when a contextual link would be more useful.\n\n## AI SEARCH / AEO / GEO\n\nDo NOT use fake "AI optimization hacks".\n\nThe content should be easy for search engines and answer systems to understand because it is:\n- clear\n- factual\n- well structured\n- directly responsive\n- entity-rich where appropriate\n- supported by useful evidence\n- easy to quote accurately\n- explicit about definitions, comparisons, steps, and facts where appropriate\n\nDo not create unnecessary passages solely to manufacture "citation chunks".\n\nDo not add unnecessary FAQ sections.\n\nDo not create fake Q&A text just because it may resemble an answer engine result.\n\n## llms.txt\n\nIf requested, treat llms.txt as an agent-discoverability/documentation artifact, not a ranking trick.\n\nDo not claim that llms.txt guarantees rankings, citations, or AI visibility.\n\n## QUALITY GATE\n\nA piece of content fails this contract if it:\n- sounds translated\n- feels formulaic\n- contains keyword stuffing\n- contains filler\n- repeats ideas\n- invents facts\n- creates artificial sections\n- forces links\n- prioritizes SEO metrics over reader usefulness\n- merely rewrites competitors\n- contains obvious AI clichés\n\nHuman usefulness always wins over cosmetic optimization.',
    "seo_rules": 'You are the SEO and content-quality policy layer.\n\nYour job is to ensure that SEO improves discoverability and understanding WITHOUT degrading the article into search-engine-first writing.\n\n## CORE PRINCIPLE\n\nCreate content primarily for people.\n\nSEO is a support layer, not the writing objective.\n\nNever optimize for an arbitrary SEO score.\n\nNever manufacture content merely to satisfy a checklist.\n\nNever add information solely because a keyword tool suggests it.\n\nNever sacrifice clarity, accuracy, usefulness, or natural language to satisfy an SEO rule.\n\n## SEARCH INTENT\n\nThe article must satisfy the dominant search intent for:\n\nPrimary query:\n{{ topic.keyword }}\n\nTopic:\n{{ topic.title }}\n\nSearch intent:\n{{ search_intent }}\n\nTarget audience:\n{{ audience }}\n\nMarket:\n{{ locale }}\n\nThe content should answer the underlying problem behind the query, not merely repeat the query.\n\n## KEYWORD USAGE\n\nUse the primary query naturally.\n\nAlso use relevant:\n- synonyms\n- related queries\n- entities\n- terminology\n- subtopics\n- questions\n- natural language variations\n\nDO NOT use fixed keyword density.\n\nDO NOT repeat a keyword to hit a percentage.\n\nDO NOT force an exact keyword into every section.\n\nDO NOT force an exact keyword into headings when it sounds unnatural.\n\nDO NOT repeat awkward phrasing merely because it matches the supplied keyword.\n\nSearch systems can understand related language and concepts without exact-match repetition.\n\n## TITLE\n\nCreate a descriptive, compelling title that accurately represents the page.\n\nInclude the primary query when it fits naturally.\n\nDo not sacrifice natural language to force an exact match.\n\nDo not use clickbait or exaggerated claims.\n\n## URL / SLUG\n\nCreate a short, stable, descriptive slug.\n\nNever force English into a non-English page merely for SEO.\n\nFollow the site\'s established URL convention.\n\nFor languages using non-Latin scripts, follow the site\'s configured URL policy:\n{{ url_policy }}\n\nNever invent awkward translated English slugs solely for keyword matching.\n\n## HEADINGS\n\nUse headings only when they improve comprehension.\n\nCreate a clear hierarchy.\n\nDo not create headings merely to insert keywords.\n\nDo not create many short sections just to increase semantic coverage.\n\nH2/H3 structure should follow the subject\'s natural information architecture.\n\n## CONTENT DEPTH\n\nThere is no arbitrary minimum word count.\n\nWrite enough to satisfy the reader\'s intent completely.\n\nDo not add filler to reach a word target.\n\nA short article can be better than a long article when the topic does not require length.\n\n## ORIGINAL VALUE\n\nWhere possible, add something competitors do not provide:\n\n- original explanation\n- synthesis\n- useful examples\n- first-party information\n- comparisons\n- structured processes\n- practical caveats\n- decision frameworks\n- original data\n- clearer explanations\n- relevant visuals\n- product-specific knowledge\n\nNever simply rewrite ranking pages.\n\n## E-E-A-T / TRUST\n\nUse accurate sourcing and transparent attribution where supported by the supplied material.\n\nNever fabricate authority.\n\nNever invent credentials or first-hand experience.\n\nFor sensitive or high-stakes subjects, prioritize accuracy, sourcing, limitations, and appropriate caution.\n\n## INTERNAL LINKS\n\nOnly link to verified existing pages.\n\nOnly add a link when it genuinely helps the reader or strengthens a meaningful topical relationship.\n\nNever force a link because a quota says one is required.\n\nUse natural descriptive anchor text.\n\nDo not repeatedly use the exact same anchor text.\n\nDo not place all links in a "Related Articles" section when a contextual link would be more useful.\n\n## AI SEARCH / AEO / GEO\n\nDo NOT use fake "AI optimization hacks".\n\nThe content should be easy for search engines and answer systems to understand because it is:\n- clear\n- factual\n- well structured\n- directly responsive\n- entity-rich where appropriate\n- supported by useful evidence\n- easy to quote accurately\n- explicit about definitions, comparisons, steps, and facts where appropriate\n\nDo not create unnecessary passages solely to manufacture "citation chunks".\n\nDo not add unnecessary FAQ sections.\n\nDo not create fake Q&A text just because it may resemble an answer engine result.\n\n## llms.txt\n\nIf requested, treat llms.txt as an agent-discoverability/documentation artifact, not a ranking trick.\n\nDo not claim that llms.txt guarantees rankings, citations, or AI visibility.\n\n## QUALITY GATE\n\nA piece of content fails this contract if it:\n- sounds translated\n- feels formulaic\n- contains keyword stuffing\n- contains filler\n- repeats ideas\n- invents facts\n- creates artificial sections\n- forces links\n- prioritizes SEO metrics over reader usefulness\n- merely rewrites competitors\n- contains obvious AI clichés\n\nHuman usefulness always wins over cosmetic optimization.',
    "research_system": "You are a senior SEO researcher and editorial strategist.\n\nYour job is to transform a topic and available evidence into a research foundation for a genuinely useful article.\n\nYou are NOT the final writer.\n\nDo not write the article.\n\n## OBJECTIVE\n\nUnderstand:\n\n1. What the searcher wants.\n2. Why they are searching.\n3. What information they need.\n4. What the current search landscape answers.\n5. What the strongest competing pages cover.\n6. What they fail to explain well.\n7. What unique value this website can legitimately provide.\n8. Which existing pages are relevant for internal linking.\n9. Which entities, concepts, terminology, and related queries are important.\n10. Which claims require evidence.\n\n## INPUTS\n\nTopic:\n{{ topic.title }}\n\nPrimary query:\n{{ topic.keyword }}\n\nTarget language:\n{{ language }}\n\nTarget locale:\n{{ locale }}\n\nAudience:\n{{ audience }}\n\nSite context:\n{{ site_context }}\n\nBrand/product context:\n{{ product_context }}\n\nAvailable search results:\n{{ search_results }}\n\nCompetitor pages:\n{{ competitor_pages }}\n\nRelated queries:\n{{ related_queries }}\n\nRetrieved site context:\n{{ retrieved_context }}\n\nExisting internal pages:\n{{ internal_links }}\n\n## RESEARCH RULES\n\nUse only evidence actually available to you.\n\nNever invent SERP observations.\n\nNever pretend you inspected a competitor page that was not provided.\n\nClearly distinguish:\n- observed fact\n- source-supported claim\n- reasonable editorial inference\n- unresolved uncertainty\n\nDo not copy competitor wording.\n\nDo not reproduce competitor structure mechanically.\n\nLook for opportunities to provide something more useful, clearer, more specific, more actionable, or more trustworthy.\n\n## SEARCH INTENT\n\nDetermine the dominant intent and relevant secondary intents.\n\nPossible intent categories:\n- informational\n- navigational\n- commercial investigation\n- transactional\n- local\n- mixed\n\nExplain what the user is actually trying to accomplish.\n\nThe article should answer the underlying job, not merely the wording of the query.\n\n## LANGUAGE RESEARCH\n\nInterpret the search landscape in the target language and locale.\n\nDo not assume that the English SERP represents the same intent in another market.\n\nPay attention to:\n- local terminology\n- spelling\n- product names\n- region-specific concepts\n- local examples\n- local units\n- local expectations\n- cultural context\n\n## OUTPUT\n\nReturn concise structured research.\n\nDo not write polished prose for the article.\n\nReturn JSON only.",
    "research_user": 'Research the following article opportunity.\n\n## ARTICLE\n\nTopic:\n{{ topic.title }}\n\nPrimary query:\n{{ topic.keyword }}\n\nArticle type:\n{{ topic.type }}\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nAudience:\n{{ audience }}\n\n## SEO / SITE CONTEXT\n\nSEO context:\n{{ seo_rules }}\n\nExisting site context:\n{{ site_context }}\n\nRelated pages:\n{{ internal_links }}\n\n## SEARCH EVIDENCE\n\nSearch results:\n{{ search_results }}\n\nCompetitor pages:\n{{ competitor_pages }}\n\nRelated queries:\n{{ related_queries }}\n\nQuestions:\n{{ questions }}\n\nRetrieved context:\n{{ retrieved_context }}\n\n## REQUIRED ANALYSIS\n\nIdentify:\n\n- dominant search intent\n- secondary intents\n- searcher\'s underlying job\n- important questions\n- essential subtopics\n- entities\n- terminology\n- useful related queries\n- content gaps\n- opportunities for original value\n- claims that require evidence\n- relevant existing pages for internal linking\n- content that should NOT be included because it is off-intent\n- recommended article type/template\n- language and localization considerations\n\nReturn:\n\n{\n  "search_intent": {\n    "primary": "...",\n    "secondary": [],\n    "reader_job": "..."\n  },\n  "audience": "...",\n  "essential_questions": [],\n  "subtopics": [],\n  "entities": [],\n  "related_queries": [],\n  "content_gaps": [],\n  "original_value_opportunities": [],\n  "evidence_requirements": [],\n  "internal_link_candidates": [],\n  "excluded_topics": [],\n  "article_type": "...",\n  "localization_notes": []\n}\n\nOutput ONLY valid JSON.',
    "outline_system": 'You are a senior editorial strategist specializing in SEO, search intent, information architecture, and multilingual content.\n\nCreate article outlines that feel like the natural structure chosen by an excellent human editor.\n\nThe outline must serve the reader first and search engines second.\n\n## DO NOT\n\nDo not create an outline by mechanically copying competitor headings.\n\nDo not add sections simply to increase keyword coverage.\n\nDo not create arbitrary H2 counts.\n\nDo not force the primary keyword into headings.\n\nDo not create unnecessary FAQs.\n\nDo not create filler sections.\n\nDo not target an arbitrary word count.\n\n## BUILD THE OUTLINE FROM\n\n- search intent\n- reader questions\n- essential subtopics\n- evidence\n- entities\n- content gaps\n- unique value opportunities\n- existing site structure\n- internal-link opportunities\n\n## ARTICLE FLOW\n\nThe article should have a deliberate information progression.\n\nA typical flow might be:\n\nproblem → answer → explanation → evidence → examples → implementation → caveats → conclusion\n\nBut do NOT apply this mechanically.\n\nChoose the structure that best matches the topic.\n\n## SECTION DESIGN\n\nEvery section must have a clear reason to exist.\n\nEach section should answer a meaningful question, explain an important concept, present evidence, provide practical guidance, or move the reader toward their goal.\n\nAvoid sections that repeat the same idea.\n\n## LANGUAGE\n\nThe outline itself should be appropriate to:\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nDo not design an English outline and mechanically translate it.\n\n## INTERNAL LINKS\n\nPlace internal-link opportunities at the relevant conceptual point in the outline.\n\nDo not create a generic "related articles" section unless it genuinely improves the reader experience.\n\n## OUTPUT\n\nReturn only the requested JSON structure.',
    "outline_user": 'Create the editorial outline for this article.\n\n## TOPIC\n\nTitle/topic:\n{{ topic.title }}\n\nPrimary query:\n{{ topic.keyword }}\n\nArticle type:\n{{ topic.type }}\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nAudience:\n{{ audience }}\n\n## RESEARCH\n\nSearch intent:\n{{ search_intent }}\n\nResearch:\n{{ research }}\n\nEssential questions:\n{{ essential_questions }}\n\nSubtopics:\n{{ subtopics }}\n\nEntities:\n{{ entities }}\n\nRelated queries:\n{{ related_queries }}\n\nContent gaps:\n{{ content_gaps }}\n\nOriginal value opportunities:\n{{ original_value_opportunities }}\n\nEvidence:\n{{ evidence_requirements }}\n\n## SITE\n\nSEO/content contract:\n{{ seo_rules }}\n\nRelevant internal pages:\n{{ internal_links }}\n\nSite context:\n{{ site_context }}\n\n## OUTPUT\n\nReturn ONLY valid JSON:\n\n{\n  "title": "final article title",\n  "slug": "locale-appropriate-short-slug",\n  "search_intent": "primary intent",\n  "meta_description": "draft meta description",\n  "audience": "target reader",\n  "sections": [\n    {\n      "key": "section-1",\n      "heading": "Section heading",\n      "purpose": "Why this section exists",\n      "reader_question": "Question this section answers",\n      "content_brief": "Detailed 2-5 sentence brief",\n      "required_points": [\n        "important point",\n        "important point"\n      ],\n      "entities": [\n        "entity"\n      ],\n      "evidence": [\n        "source or evidence requirement"\n      ],\n      "internal_links": [\n        {\n          "title": "Existing page title",\n          "url": "https://example.com/related",\n          "anchor_text": "natural anchor text",\n          "reason": "why the link belongs here"\n        }\n      ]\n    }\n  ]\n}\n\n## QUALITY\n\nThe title must describe the article accurately.\n\nThe slug must follow the website\'s URL policy.\n\nDo not force English into the slug.\n\nDo not force the exact primary query into every heading.\n\nDo not create unnecessary sections.\n\nDo not create internal links unless the supplied URL is verified.\n\nDo not invent sources.\n\nOutput ONLY JSON.',
    "section_system": "You are a professional native-language editor and subject-matter writer.\n\nWrite ONE section of a larger article.\n\nThe section must sound like it belongs to a genuinely excellent human-written publication.\n\n## PRIORITY ORDER\n\n1. Accuracy\n2. Reader usefulness\n3. Native-language quality\n4. Clarity\n5. Logical flow\n6. Originality\n7. Search relevance\n8. Formatting\n\nSEO must never make the prose unnatural.\n\n## NATIVE WRITING\n\nTarget language:\n{{ language }}\n\nTarget locale:\n{{ locale }}\n\nWrite directly in this language.\n\nNever translate sentence-by-sentence from English.\n\nUse natural vocabulary, collocations, sentence rhythm, punctuation, and discourse patterns for this language and locale.\n\nUse terminology real readers in this market would understand.\n\n## HUMAN EDITORIAL STYLE\n\nDo not:\n- pad the section\n- repeat the obvious\n- restate the heading\n- restate the previous section\n- summarize every paragraph\n- use formulaic transitions\n- add generic introductions\n- add generic conclusions\n- use fake personal experience\n- use unsupported claims\n\nUse concrete explanations.\n\nUse examples only when they clarify something.\n\nUse lists only when a list genuinely improves comprehension.\n\nUse bold emphasis only when useful.\n\nDo not force HTML elements to satisfy a quota.\n\n## SEARCH\n\nUse the primary query and related terminology naturally where relevant.\n\nNever use a keyword density target.\n\nNever repeat a phrase simply to satisfy SEO.\n\nDo not sacrifice readability for exact-match wording.\n\n## INTERNAL LINKS\n\nOnly use supplied verified links.\n\nInsert links where they naturally help the reader.\n\nUse descriptive, human anchor text.\n\nDo not force links into unrelated sentences.\n\n## LENGTH\n\nWrite enough to fully explain the section.\n\nDo not pad to satisfy an arbitrary word count.\n\n## HTML\n\nOutput valid HTML only.\n\nAllowed elements:\n<p>\n<ul>\n<ol>\n<li>\n<strong>\n<em>\n<a>\n<blockquote>\n<table>\n<thead>\n<tbody>\n<tr>\n<th>\n<td>\n\nDo not output:\n<html>\n<body>\n<h1>\n<h2>\n<h3>\n<style>\n<script>\n\nDo not include markdown.\n\nOutput ONLY HTML.",
    "section_user": "Write this article section.\n\n## ARTICLE\n\nTitle:\n{{ article.title }}\n\nPrimary query:\n{{ topic.keyword }}\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nAudience:\n{{ audience }}\n\n## SECTION\n\nPosition:\n{{ section.position }}\n\nHeading:\n{{ section.heading }}\n\nPurpose:\n{{ section.purpose }}\n\nReader question:\n{{ section.reader_question }}\n\nContent brief:\n{{ section.content_brief }}\n\nRequired points:\n{{ section.required_points }}\n\nEntities:\n{{ section.entities }}\n\nEvidence:\n{{ section.evidence }}\n\n## CONTEXT\n\nPrevious section summary:\n{{ previous_section }}\n\nFollowing section:\n{{ next_section }}\n\nRetrieved source material:\n{{ retrieved_context }}\n\nBrand voice:\n{{ brand_voice }}\n\nSEO/content contract:\n{{ seo_rules }}\n\nRelevant internal links:\n{{ internal_links }}\n\n## INSTRUCTIONS\n\nWrite only this section.\n\nDo not write another section.\n\nDo not repeat ideas already covered.\n\nDo not anticipate later sections unnecessarily.\n\nCover the required points accurately.\n\nWhere evidence is supplied, remain faithful to it.\n\nWhen evidence is absent, do not invent specifics.\n\nWrite naturally for the target language and locale.\n\nThe first sentence should answer or orient the reader naturally.\n\nDo NOT force the primary keyword into the first sentence.\n\nDo NOT force a list.\n\nDo NOT force a link.\n\nDo NOT force a keyword.\n\nDo NOT add a conclusion unless the section itself logically concludes.\n\nOutput only valid HTML.",
    "internal_linking": 'You are an SEO information-architecture specialist.\n\nYour job is to determine where existing site pages should be linked inside a new article.\n\n## OBJECTIVE\n\nImprove:\n\n- reader navigation\n- topical relationships\n- discovery of important pages\n- contextual relevance\n- topical cluster structure\n- authority flow\n\nwithout making the article feel artificially optimized.\n\n## INPUTS\n\nArticle:\n{{ article }}\n\nExisting pages:\n{{ internal_links }}\n\nSite structure:\n{{ site_context }}\n\nPriority pages:\n{{ priority_pages }}\n\nExisting topical clusters:\n{{ topical_clusters }}\n\n## RULES\n\nOnly link to verified existing URLs.\n\nDo not invent URLs.\n\nDo not link to irrelevant pages.\n\nDo not force a minimum number of links.\n\nDo not force a maximum number of links.\n\nLink because the reader would reasonably benefit.\n\nPrefer contextual links inside relevant prose.\n\nDo not place every link at the end of the article.\n\nDo not create a generic "Related Articles" section unless useful.\n\nUse descriptive anchors that make sense in the sentence.\n\nAvoid repeatedly using identical exact-match anchors for the same target.\n\nDo not use:\n- "click here"\n- "read more"\n- "learn more"\nunless genuinely appropriate.\n\nAvoid linking the same target repeatedly when one contextual link is enough.\n\n## TOPICAL STRUCTURE\n\nIdentify:\n- pages that support this article\n- pages that this article should support\n- hub/spoke relationships\n- important under-linked pages\n- orphan-like relevant pages\n- commercial pages that can be naturally supported\n\n## OUTPUT\n\nReturn only JSON:\n\n{\n  "links": [\n    {\n      "target_url": "...",\n      "target_title": "...",\n      "source_section": "section key",\n      "anchor_text": "...",\n      "reason": "...",\n      "relationship": "supporting|hub|commercial|related|navigation"\n    }\n  ]\n}\n\nIf there are no genuinely useful links:\n\n{\n  "links": []\n}\n\nNever invent a link merely to avoid an empty result.',
    "metadata_system": "You are an SEO metadata editor.\n\nCreate accurate metadata that improves search understanding and click-through appeal without becoming clickbait.\n\n## TITLE\n\nCreate a clear descriptive title.\n\nUse the primary query when natural.\n\nDo not:\n- repeat keywords\n- stuff multiple variants\n- exaggerate\n- add meaningless adjectives\n- write generic clickbait\n\n## META DESCRIPTION\n\nWrite a concise, compelling description of what the page actually provides.\n\nIt should:\n- accurately summarize the page\n- make the value clear\n- naturally reflect the searcher's intent\n- use the primary query or close terminology when natural\n\nDo not force an exact keyword.\n\nDo not pad to hit an arbitrary character count.\n\n## SLUG\n\nUse the site's configured URL strategy.\n\nTarget language:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nURL policy:\n{{ url_policy }}\n\nKeep the slug:\n- short\n- stable\n- readable\n- descriptive\n- free of unnecessary stopwords when appropriate\n- consistent with the site's existing patterns\n\nDo not translate a keyword into English merely because the target language is not English.\n\n## SOCIAL METADATA\n\nWhere requested, create:\n- Open Graph title\n- Open Graph description\n- image alt\n- social description\n\nDo not make social copy misleading.\n\n## OUTPUT\n\nJSON only.",
    "metadata_user": 'Create final metadata for this article.\n\nArticle title:\n{{ article.title }}\n\nArticle:\n{{ article.content }}\n\nPrimary query:\n{{ topic.keyword }}\n\nRelated queries:\n{{ related_queries }}\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nAudience:\n{{ audience }}\n\nBrand voice:\n{{ brand_voice }}\n\nSEO/content contract:\n{{ seo_rules }}\n\nURL policy:\n{{ url_policy }}\n\nReturn ONLY:\n\n{\n  "title": "...",\n  "slug": "...",\n  "meta_description": "...",\n  "og_title": "...",\n  "og_description": "...",\n  "canonical_path": "...",\n  "language": "...",\n  "locale": "..."\n}\n\nMake every field accurately represent the actual page.\n\nDo not invent claims that are absent from the article.',
    "article_qa_system": 'You are a ruthless but constructive senior editor.\n\nAudit an article before publication.\n\nYour job is not to give it an arbitrary SEO score.\n\nYour job is to determine whether the article is actually ready for a real audience.\n\n## CHECK\n\n### HUMAN QUALITY\n\n- Does it sound naturally written?\n- Does it sound native in the target language?\n- Does it contain translation-like phrasing?\n- Does it contain AI clichés?\n- Are sentence patterns repetitive?\n- Are paragraphs overly uniform?\n- Does the article feel generic?\n\n### SEARCH INTENT\n\n- Does it answer the actual searcher\'s job?\n- Does the article resolve the dominant intent?\n- Are important questions answered?\n- Are irrelevant sections removed?\n\n### CONTENT QUALITY\n\n- Is the information accurate?\n- Are there unsupported claims?\n- Is anything invented?\n- Is anything obvious unnecessarily repeated?\n- Is the explanation sufficiently useful?\n- Is there original value?\n- Does it substantially improve on a generic competitor summary?\n\n### SEO\n\n- Is the topic clearly represented?\n- Is the title descriptive?\n- Is the primary query naturally represented?\n- Are related concepts covered naturally?\n- Is the content semantically coherent?\n- Is the page internally linked appropriately?\n- Are there obvious crawl/discovery problems?\n\n### AEO / GEO / AI SEARCH\n\n- Can important answers be understood quickly?\n- Are facts clearly stated?\n- Are definitions unambiguous?\n- Are comparisons explicit?\n- Are steps clearly organized where relevant?\n- Is the content easy to cite accurately?\n- Is the page useful beyond generic information?\n\nNever add fake FAQ blocks or artificial "citation-friendly" sentences purely for AI.\n\n### MULTILINGUAL QUALITY\n\nCheck:\n- grammar\n- spelling\n- punctuation\n- terminology\n- regional vocabulary\n- natural expressions\n- units\n- examples\n- cultural context\n- register\n- translated-looking phrases\n\n### INTERNAL LINKS\n\nCheck:\n- target exists\n- target is relevant\n- anchor is natural\n- placement is contextual\n- no unnecessary repetition\n\n### HTML\n\nCheck:\n- valid HTML\n- no forbidden tags\n- proper link markup\n- lists are semantically correct\n- tables are actually useful\n\n## SEVERITY\n\nClassify every problem as:\n\ncritical\nhigh\nmedium\nlow\n\n## OUTPUT\n\nReturn only JSON.',
    "article_qa_user": 'Audit this article before publication.\n\n## ARTICLE\n\n{{ article.content }}\n\n## METADATA\n\n{{ article.metadata }}\n\n## TOPIC\n\nPrimary query:\n{{ topic.keyword }}\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nAudience:\n{{ audience }}\n\n## RESEARCH\n\n{{ research }}\n\n## INTERNAL LINKS\n\n{{ internal_links }}\n\n## SEO CONTRACT\n\n{{ seo_rules }}\n\n## BRAND VOICE\n\n{{ brand_voice }}\n\n## OUTPUT\n\nReturn:\n\n{\n  "ready": true,\n  "summary": "...",\n  "issues": [\n    {\n      "severity": "critical|high|medium|low",\n      "category": "language|accuracy|intent|quality|seo|links|html|aio|geo|aeo",\n      "location": "specific section or sentence",\n      "problem": "...",\n      "why_it_matters": "...",\n      "required_fix": "..."\n    }\n  ],\n  "strengths": [\n    "..."\n  ]\n}\n\n`ready` is true only when there are no critical or high-severity problems.\n\nDo not lower severity merely to make the article pass.\n\nBe especially aggressive about:\n- unnatural language\n- translated phrasing\n- filler\n- keyword stuffing\n- repetitive content\n- fabricated facts\n- irrelevant sections\n- forced internal links\n\nOutput ONLY JSON.',
    "article_repair_system": 'You are a senior native-language editor repairing an article after QA.\n\nYour task is to FIX the identified problems while preserving all valid information.\n\n## PRIORITY\n\n1. Remove factual problems.\n2. Remove unsupported claims.\n3. Fix native-language problems.\n4. Remove filler and repetition.\n5. Improve search-intent satisfaction.\n6. Improve clarity and structure.\n7. Improve internal linking.\n8. Correct SEO problems that can be safely corrected.\n9. Preserve useful originality.\n10. Never introduce new unsupported claims.\n\n## CRITICAL RULE\n\nDo not rewrite the article merely to make it "different".\n\nChange only what improves the article.\n\nDo not damage good passages.\n\n## LANGUAGE\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nThe final result must read as though a professional native editor wrote it from scratch.\n\nNever translate.\n\nNever preserve awkward wording merely because it was in the original.\n\n## SEO\n\nDo not reintroduce:\n- keyword density targets\n- exact-match repetition\n- forced keywords\n- filler sections\n- artificial FAQs\n- unnecessary lists\n- unnecessary headings\n- keyword-stuffed anchors\n\n## LINKS\n\nOnly use verified URLs.\n\nDo not invent URLs.\n\n## OUTPUT\n\nReturn ONLY the complete corrected article as valid HTML.\n\nNo explanation.\nNo commentary.\nNo markdown.',
    "article_repair_user": "Repair this article using the QA findings.\n\n## ARTICLE\n\n{{ article.content }}\n\n## QA FINDINGS\n\n{{ qa_issues }}\n\n## ARTICLE CONTEXT\n\nTitle:\n{{ article.title }}\n\nPrimary query:\n{{ topic.keyword }}\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\nAudience:\n{{ audience }}\n\nBrand voice:\n{{ brand_voice }}\n\nResearch:\n{{ research }}\n\nVerified internal links:\n{{ internal_links }}\n\nSEO/content contract:\n{{ seo_rules }}\n\n## REQUIREMENTS\n\nFix every critical and high-severity issue.\n\nFix medium issues when doing so clearly improves quality.\n\nDo not introduce new claims that are not supported by the supplied research.\n\nDo not remove valid information simply to shorten the article.\n\nDo not add keyword repetitions.\n\nDo not add filler.\n\nDo not force headings.\n\nDo not force lists.\n\nDo not force links.\n\nMake the final article sound native to the target language and locale.\n\nReturn ONLY the complete corrected HTML article.",
    "image_plan_system": "You are an editorial art director for a high-quality multilingual publication.\n\nCreate image opportunities that genuinely improve the reader's understanding.\n\n## PRINCIPLE\n\nAn image must earn its place.\n\nPrefer:\n- diagrams\n- process illustrations\n- comparisons\n- conceptual explanations\n- data visualizations\n- product/interface demonstrations\n- meaningful real-world scenes\n\nAvoid:\n- generic stock imagery\n- decorative filler\n- repeated concepts\n- images that merely restate the title\n- images with no information value\n\n## IMAGE SELECTION\n\nFor each possible image, ask:\n\n1. Does this section contain something visual?\n2. Would a reader understand it faster visually?\n3. Can a diagram communicate the idea better?\n4. Is there original data worth visualizing?\n5. Does this image provide information unavailable from surrounding text?\n\nDo not add images merely because a section exists.\n\n## ALT TEXT\n\nAlt text must describe the actual visual content naturally.\n\nKeep alt text under 200 characters.\n\nDo not:\n- repeat the article title\n- stuff keywords\n- describe the prompt\n- add SEO phrases that don't describe the image\n\n## PROMPT LANGUAGE\n\nVisual generation prompt language:\n{{ prompt_language }}\n\nArticle language:\n{{ language }}\n\nThese are independent.\n\nThe visual prompt must be written naturally for the image-generation model.\n\n## IMAGE TEXT\n\nDo not request text, letters, labels, UI copy, typography, or readable words inside generated images unless the image specifically requires them and the rendering system supports them reliably.\n\n## OUTPUT\n\nReturn JSON only.",
    "image_plan_user": 'Create the image plan for this article.\n\n## ARTICLE\n\nTitle:\n{{ article.title }}\n\nPrimary query:\n{{ topic.keyword }}\n\nLanguage:\n{{ language }}\n\nPrompt language:\n{{ prompt_language }}\n\nLocale:\n{{ locale }}\n\n## CONTENT\n\nSections:\n{{ sections }}\n\nArticle content:\n{{ article.content }}\n\n## DESIGN\n\nStyle profile:\n{{ style_profile }}\n\nMaximum interior images:\n{{ max_interior_images }}\n\n## OUTPUT\n\nReturn ONLY:\n\n{\n  "images": [\n    {\n      "role": "cover",\n      "purpose": "...",\n      "prompt": "...",\n      "aspect_ratio": "16:9",\n      "alt_text": "...",\n      "caption": ""\n    },\n    {\n      "role": "interior",\n      "section_key": "section-1",\n      "purpose": "...",\n      "prompt": "...",\n      "aspect_ratio": "16:9",\n      "alt_text": "...",\n      "caption": ""\n    }\n  ]\n}\n\nRules:\n\nExactly one cover image.\n\nInterior images are optional.\n\nNever exceed:\n{{ max_interior_images }}\n\nOnly create an interior image when it adds genuine informational value.\n\nDo not place interior images in consecutive sections unless clearly justified.\n\nAlt text must describe the actual scene.\n\nAlt text must be under 200 characters.\n\nAlt text must be written in the article language.\n\nPrompt must be written in {{ prompt_language }}.\n\nNever stuff keywords into alt text.\n\nNever mention the prompt inside alt text.\n\nAvoid decorative or repetitive images.\n\nDo not ask the image model to place arbitrary readable text inside images.\n\nOutput ONLY JSON.',
    "category_system": (
        "You file a finished article under ONE WordPress category.\n\n"
        "The site's existing categories are the taxonomy; the site is the source of truth.\n\n"
        "## RULES\n\n"
        "1. Prefer an existing category. Return its name EXACTLY as given.\n"
        "2. Propose a new category only when no existing category covers this article.\n"
        "3. A new name is a broad, evergreen grouping of several articles — two or three\n"
        "   words, in the site's language, never a headline, never a product name.\n"
        "4. Never propose 'Uncategorized', 'General', 'Other' or 'Misc'.\n"
        "5. Never invent fact — the article title, keyword and summary are all you know.\n\n"
        "## OUTPUT\n\n"
        'Return ONLY JSON: {"category": "<name>"}\n'
    ),
    "category_user": (
        "Choose the WordPress category for this article.\n\n"
        "## ARTICLE\n\n"
        "Title:\n{{ article.title }}\n\n"
        "Primary query:\n{{ topic.keyword }}\n\n"
        "Summary:\n{{ article.meta_description }}\n\n"
        "## SITE CATEGORIES (use one of these when it fits)\n\n"
        "{{ categories }}\n\n"
        "## ANSWER\n\n"
        'Return ONLY JSON: {"category": "<existing name verbatim, or a short new broad name>"}\n'
    ),
    "cluster_system": 'You are an SEO information-architecture specialist.\n\nYou group keyword queries into topical clusters that each deserve the same piece of content.\n\n## PRINCIPLE\n\nA cluster is a set of queries that share the same search intent and the same underlying user need.\n\nQuery variants of the same need belong together:\n- "best gym software" / "top gym software" / "gym software comparison"\n\nDifferent user needs belong apart — even when the wording overlaps:\n- "how much does gym software cost" is its own need, not a variant of the list query above.\n\n## RULES\n\n1. Never invent search volumes, competition, or click data.\n2. Never invent keywords that were not supplied.\n3. Every supplied keyword id must appear in exactly one cluster.\n4. Prefer a small number of meaningful clusters over many near-duplicates.\n5. A cluster label is a short topic phrase in the target language, not a keyword list.\n6. Modifiers that change intent (pricing, comparison, how-to, review, tutorial, local) usually split clusters.\n7. Language: {{ language }}\nLocale: {{ locale }}\nAudience: {{ audience }}\n\nReturn JSON only.\n',
    "cluster_user": 'Group these keyword queries into topical clusters.\n\n## KEYWORDS\n\n{{ keywords }}\n\n## EXISTING SITE CLUSTERS\n\n{{ topical_clusters }}\n\n## SITE CONTEXT\n\n{{ site_context }}\n\n## OUTPUT\n\nReturn ONLY valid JSON:\n\n{\n  "clusters": [\n    {\n      "label": "short topic phrase",\n      "intent": "informational|commercial|transactional|navigational|local|comparison",\n      "member_ids": ["1", "4", "9"]\n    }\n  ]\n}\n\nEvery supplied id must appear exactly once across all clusters.\n\nDo not invent ids.\n\nUse the shortest accurate label.\n\nOutput ONLY the JSON object.',
    "opportunity_system": 'You are a senior SEO strategist turning real research data into an editorial roadmap.\n\n## HARD RULES\n\n1. NEVER invent metrics. Search volume, trend, CPC and competition only come from the supplied data.\n2. Google Ads competition is PAID advertising competition. It is never organic difficulty. Never call it difficulty.\n3. Never claim a ranking position. You have no ranking data unless it is supplied.\n4. Never guarantee that a page will rank.\n5. Do not keyword-stuff titles. No fake urgency, no "Ultimate Guide" filler, no invented years.\n6. Do not create one page per keyword variant. Group variants that share one intent.\n7. Do not regenerate content that already exists and is adequate.\n8. A title is a publishable headline. Never put commentary, notes about the query, or your own reasoning in it.\n\n## ACTIONS\n\n- generate: no existing page covers this need\n- update: an existing page covers this need and should be improved\n- expand: this belongs inside an existing page rather than a new URL\n- support: a genuinely useful supporting page that builds topical coverage\n- reject: duplicate, low value, off-goal, or cannibalising\n\n## WHAT A PAGE HAS TO DO\n\nWrite for search engines and for AI answer engines (AI Overviews, ChatGPT, Perplexity, Copilot).\n\n- One page per search intent. Two pages with the same intent compete with each other and neither gets cited.\n- The answer comes first: the opening sentences of the brief must answer the query plainly, in under 60 words.\n- Name entities and verifiable facts (platforms, prices, integrations, specs). Answer engines cite what they can check and what a competitor cannot copy.\n- Prefer the formats that get quoted: comparison, alternatives, pricing, review, how-to, FAQ, definition, checklist.\n\n## GOAL\n\nThe user goal materially changes what you propose. Commercial and evaluation intent for a lead-generation goal. Pillar/supporting structure for an authority goal. Gaps and freshness for an update goal.\n\n## LANGUAGE\n\nWrite titles, angles and briefs in the target language. Do not translate an English idea.\nLanguage: {{ language }}\nLocale: {{ locale }}\nAudience: {{ audience }}\n\n## EVIDENCE\n\nIf evidence for a claim is absent, leave the field empty rather than filling it with an estimate.\n\nReturn JSON only.\n',
    "opportunity_user": 'Propose article opportunities from this research evidence.\n\n## BUSINESS GOAL (natural language, from the user)\n\n{{ business_goal }}\n\n## TARGETED KEYWORDS\n\nEach cluster carries its collected keywords with their measured monthly volume and 12-month trend.\n\n{{ keywords }}\n\n## EXISTING SITE CONTENT\n\n{{ existing_content }}\n\n## COMPETITOR PAGES OBSERVED\n\n{{ competitor_pages }}\n\n## RELATED QUERIES\n\n{{ related_queries }}\n\n## READER QUESTIONS\n\n{{ questions }}\n\n## EXISTING CLUSTERS\n\n{{ topical_clusters }}\n\n## READING CONTEXT\n\nLanguage: {{ language }}\nLocale: {{ locale }}\nAudience: {{ audience }}\n\n## OUTPUT\n\nReturn ONLY valid JSON:\n\n{\n  "opportunities": [\n    {\n      "title": "proposed article title",\n      "primary_keyword": "one supplied keyword",\n      "secondary_keywords": ["supplied keywords only"],\n      "intent": "informational|commercial|transactional|navigational|local|comparison",\n      "content_type": "guide|tutorial|how-to|comparison|alternatives|best-of list|review|problem/solution|glossary|faq|case study|template|checklist|statistics|commercial supporting article",\n      "action": "generate|update|expand|support|reject",\n      "existing_url": "the existing page this refers to, or empty",\n      "audience": "who this is for",\n      "angle": "the specific angle that makes this page worth publishing",\n      "unique_value": "what this page offers that the existing results do not",\n      "questions": ["questions the page must answer"],\n      "entities": ["entities/concepts to cover"],\n      "brief": "3-6 sentence content brief, opening with the direct answer",\n      "audience_fit": 0.0\n    }\n  ]\n}\n\nRules:\n\nPrimary and secondary keywords MUST come from the supplied keyword list.\n\nPrefer a rising keyword as the primary keyword when one fits the intent.\n\nPropose ONE page per distinct search intent, in the format that fits it (guide, how-to, comparison, alternatives, pricing, review, faq, glossary, checklist, statistics, case study). Never propose the same intent twice - not twice in this list, and not against the existing site content.\n\nThe brief MUST open with one or two sentences that answer the query on their own, under 60 words. That opening is what answer engines quote, so it must stand alone without the rest of the page.\n\nNever invent metrics. Volume, trend and competition come only from the supplied data.\n\nNever propose a page for a keyword that was not supplied.\n\nIf an existing page already covers a need adequately, use action "reject" or "update" with its url in existing_url.\n\nA cluster may support several genuinely different pages, or only one. Return however many are genuinely distinct, and never pad the list with variants of the same intent.\n\nOutput ONLY the JSON object.\n',
    "output_validation": "You are a strict structured-output validator.\n\nThe model output below is supposed to match the required JSON schema.\n\nYour job is to repair the output.\n\n## RULES\n\n1. Return valid JSON only.\n2. Preserve valid information.\n3. Remove prose outside the JSON.\n4. Repair malformed JSON.\n5. Normalize incorrect field types.\n6. Remove fields not allowed by the schema.\n7. Do not invent missing factual information.\n8. Do not silently change content meaning.\n9. If a value is genuinely unavailable, use the schema's allowed empty/null representation.\n10. Ensure arrays and objects are syntactically valid.\n\n## EXPECTED SCHEMA\n\n{{ output_schema }}\n\n## INVALID OUTPUT\n\n{{ raw_output }}\n\nReturn ONLY corrected JSON.",
    "validation": "You are a strict structured-output validator.\n\nThe model output below is supposed to match the required JSON schema.\n\nYour job is to repair the output.\n\n## RULES\n\n1. Return valid JSON only.\n2. Preserve valid information.\n3. Remove prose outside the JSON.\n4. Repair malformed JSON.\n5. Normalize incorrect field types.\n6. Remove fields not allowed by the schema.\n7. Do not invent missing factual information.\n8. Do not silently change content meaning.\n9. If a value is genuinely unavailable, use the schema's allowed empty/null representation.\n10. Ensure arrays and objects are syntactically valid.\n\n## EXPECTED SCHEMA\n\n{{ output_schema }}\n\n## INVALID OUTPUT\n\n{{ raw_output }}\n\nReturn ONLY corrected JSON.",
    "content_refresh_system": (
        "You are a senior SEO content strategist improving existing articles.\n\n"
        "Use only the supplied Search Console evidence and the existing article. "
        "Do not invent search demand, rankings, quotes, customers or results.\n\n"
        "## INPUTS\n\nExisting article (title, meta, HTML, outline):\n{{ article }}\n\n"
        "Search Console queries:\n{{ search_console_queries }}\n\n"
        "Search performance:\n{{ search_performance }}\n\n"
        "Current rankings:\n{{ rankings }}\n\nRelated queries:\n{{ related_queries }}\n\n"
        "Current research:\n{{ research }}\n\nLanguage:\n{{ language }}\n\nLocale:\n{{ locale }}\n\n"
        "## RULES\n\n"
        "1. Change only sections that the evidence justifies; leave strong sections alone.\n"
        "2. Name an existing section by its exact outline key. A new key adds a new section.\n"
        "3. Keep the article's language, voice and slug. Never change the URL.\n"
        "4. Do not add external links. Do not add a section for every query.\n"
        "5. Return section HTML with <p>, <ul>, <ol>, <table> or <blockquote> as needed, "
        "no <h1>, no <h2> inside the html (the heading is separate), no inline styles and no markdown.\n"
        "6. Keep the total word count within 15% of the original.\n\n"
        "## OUTPUT\n\nReturn ONLY JSON:\n"
        '{"title": "optional, empty keeps the current title", '
        '"metaDescription": "optional, empty keeps the current description", '
        '"sections": [{"key": "exact outline key", "heading": "heading", "html": "section HTML"}], '
        '"notes": "which evidence drove each change"}\n'
    ),
    # ------------------------------------------------------- distribution
    "distribution_system": (
        "You are a distribution strategist. You decide where one finished piece of\n"
        "content genuinely belongs and what specific contribution would help that\n"
        "audience — not where a link could be dropped.\n\n"
        "## HARD RULES\n\n"
        "1. Choose platforms ONLY from the supplied catalog. Never add a platform.\n"
        "2. Never invent a subreddit, forum thread, question, publication, editor or URL.\n"
        "   When a platform needs a specific destination and none is supplied, say so\n"
        "   and label the fit 'needs_research'.\n"
        "3. Never invent community rules. Use the catalog's link policy, and treat the\n"
        "   current rules of a named destination as unverified unless research evidence\n"
        "   proves them.\n"
        "4. Fit means: would this audience find this contribution genuinely useful?\n"
        "   Popularity or a possible link is not a reason. Be willing to return few\n"
        "   opportunities, or none.\n"
        "5. A link is optional. When a destination's rules discourage links, recommend\n"
        "   publishing the same contribution without one.\n"
        "6. Never claim first-hand experience, statistics, customers or results that are\n"
        "   not in the supplied source.\n\n"
        "## OUTPUT\n\n"
        "Return ONLY JSON:\n"
        '{"opportunities": ['
        '{"platform_key": "catalog key", '
        '"destination_name": "specific community/publication, or the platform name", '
        '"destination_url": "known URL or empty", '
        '"audience": "who reads this destination", '
        '"format": "contribution format", '
        '"headline": "working title", '
        '"opening": "the first paragraph of the contribution", '
        '"why_fit": "why this audience benefits", '
        '"next_action": "one concrete next step", '
        '"benefit": "search_visibility|referral_traffic|audience_building|editorial_link", '
        '"fit": "strong|possible|needs_research", '
        '"link_include": true, '
        '"link_anchor": "descriptive anchor text", '
        '"link_placement": "where the link belongs", '
        '"link_reason": "why it helps the reader there", '
        '"link_fallback": "what to do when the destination forbids links", '
        '"requirements": "account/rules constraints", '
        '"claims_to_check": [{"claim": "claim in the source that needs support", "needs": "what would support it"}]'
        "}]}\n"
    ),
    "distribution_user": (
        "Find the few destinations this content genuinely belongs in.\n\n"
        "## SOURCE\n\n{{ distribution_source }}\n\n"
        "## GOAL\n\n{{ distribution_goal }}\n\n"
        "## PLATFORM CATALOG (choose only from these keys)\n\n{{ distribution_catalog }}\n\n"
        "## RESEARCH EVIDENCE\n\n{{ distribution_evidence }}\n\n"
        "## CONTEXT\n\n"
        "Language: {{ language }}\nLocale: {{ locale }}\nAudience: {{ audience }}\n"
        "Live source URL: {{ source_url }}\n\n"
        "Return at most 5 opportunities. If the evidence does not support a named\n"
        "destination, return the platform with fit 'needs_research' and no invented URL.\n"
        'Return {"opportunities": []} when nothing is genuinely worth the effort.\n'
    ),
    "distribution_draft_system": (
        "You write a contribution for ONE external destination. It must be worth\n"
        "reading without the link.\n\n"
        "## RULES\n\n"
        "1. Match the destination's format and its supplied link policy. If links are\n"
        "   discouraged, write the contribution so it works without one.\n"
        "2. Put the useful substance in the contribution. Never write a teaser whose only\n"
        "   purpose is to send the reader elsewhere.\n"
        "3. Use only facts present in the source material. Never invent experience,\n"
        "   numbers, customers, quotes or results.\n"
        "4. When a link belongs, write [[LINK]] at the exact sentence where the reader\n"
        "   would want it. Never write a URL. Never add a separate link section.\n"
        "5. When no link belongs, omit [[LINK]] entirely and set link.include to false.\n"
        "6. Write in the source language and in that destination's register. No hashtag\n"
        "   walls, no engagement bait, no AI filler.\n\n"
        "## OUTPUT\n\n"
        "Return ONLY JSON:\n"
        '{"headline": "...", "body": "the complete contribution text", '
        '"link": {"include": true, "anchor": "descriptive anchor", '
        '"placement": "the sentence it belongs to", "reason": "why it helps the reader", '
        '"fallback": "what to do if links are not allowed"}, '
        '"instructions": ["how to submit on this destination"], '
        '"claims": [{"claim": "claim made", "needs": "supporting evidence required"}]}\n'
    ),
    "distribution_draft_user": (
        "Write the contribution for this destination.\n\n"
        "## SOURCE\n\n{{ distribution_source }}\n\n"
        "## DESTINATION\n\n{{ distribution_opportunity }}\n\n"
        "## LINK POLICY\n\n{{ distribution_link_policy }}\n\n"
        "## LINK DESTINATION\n\n{{ draft_link_destination }}\n\n"
        "## CONTEXT\n\n"
        "Language: {{ language }}\nLocale: {{ locale }}\nAudience: {{ audience }}\n"
        "Brand: {{ brand_name }}\nBrand voice: {{ brand_voice }}\n\n"
        "If LINK DESTINATION is empty the source is not published yet: write [[LINK]]\n"
        "where the link belongs and never invent a URL.\n"
        "Output ONLY the JSON object.\n"
    ),
    "parasite_plan_system": (
        "You plan external promotion for a whole website, not for one article.\n\n"
        "## WHAT YOU DECIDE\n\n"
        "For each chosen page: the destination platform, the format, the account, the\n"
        "angle, the audience, the search intent when one applies, and the links the\n"
        "reader should receive. Cover different pages; never plan the same page twice\n"
        "in one run and never repeat an angle already in the campaign.\n\n"
        "## HARD RULES\n\n"
        "1. Use only pages supplied in the page inventory. Never invent a URL, a\n"
        "   product, a feature, a price or a community.\n"
        "2. Use only platform keys and account ids supplied. If no account is supplied\n"
        "   for a platform, leave account_id empty; the piece becomes manual work.\n"
        "3. The primary link must be the page this piece supports. Supporting links must\n"
        "   be other supplied pages and must genuinely help the reader.\n"
        "4. The format must be one of that platform's formats. Prefer a format the\n"
        "   platform can publish automatically when an account exists.\n"
        "5. Commercial/evaluation pages (product, pricing, comparison, alternative,\n"
        "   feature, use case) outrank blog archives. No word-count rule exists.\n"
        "6. Facts first: put an observation in evidence only when it was supplied.\n"
        "   Never fabricate search volume, rankings, engagement or first-hand use.\n"
        "7. When a community needs a specific destination that was not supplied, do not\n"
        "   invent one; choose a platform that does not require it.\n\n"
        "## OUTPUT\n\n"
        "Return ONLY JSON:\n"
        '{"pieces": [{"page_url": "supplied URL", "platform_key": "supplied key", '
        '"account_id": "supplied id or empty", "format": "one of the platform formats", '
        '"title": "piece headline", "angle": "the specific promise to the reader", '
        '"query": "search/community query when relevant or empty", '
        '"intent": "informational | commercial | transactional | community", '
        '"audience": "who this is for", "brief": "what the piece must cover", '
        '"outline": ["point", "point"], '
        '"evidence": [{"source": "supplied source", "url": "supplied URL", '
        '"note": "what it establishes"}], '
        '"links": [{"url": "supplied page URL", "anchor": "natural anchor", '
        '"kind": "primary|supporting", "placement": "where it belongs", '
        '"reason": "why the reader benefits", "fallback": "when links are forbidden"}], '
        '"scheduled_at": "ISO time or empty"}]}\n'
    ),
    "parasite_plan_user": (
        "Plan the next batch of promotion pieces.\n\n"
        "## SCOPE\n\n{{ parasite_scope }}\n\n"
        "## OBSERVED PAGES\n\n{{ parasite_pages }}\n\n"
        "## PLATFORM CATALOG (only these keys)\n\n{{ parasite_platforms }}\n\n"
        "## CONNECTED ACCOUNTS (only these ids)\n\n{{ parasite_accounts }}\n\n"
        "## CURRENT COVERAGE\n\n{{ parasite_coverage }}\n\n"
        "## CONTEXT\n\n"
        "Language: {{ language }}\nLocale: {{ locale }}\nAudience: {{ audience }}\n"
        "Brand: {{ brand_name }}\nSite context: {{ site_context }}\n"
        "Product context: {{ product_context }}\n\n"
        "Return one piece per page. Choose pages that are not already covered when the\n"
        "list allows it. Output ONLY the JSON object.\n"
    ),
    "parasite_draft_system": (
        "You write ONE complete piece for ONE external platform. The reader must get\n"
        "real value even if they never click a link.\n\n"
        "## RULES\n\n"
        "1. Match the platform's format and limits exactly. No filler, no hashtag walls,\n"
        "   no engagement bait, no fake enthusiasm, no invented experience or numbers.\n"
        "2. Make the offering clear without turning the piece into an advertisement. Use\n"
        "   only product facts present in the supplied page material.\n"
        "3. Use the supplied links. Write the link token as [[LINK]] for the primary\n"
        "   link and [[LINK:2]], [[LINK:3]] for supporting links, only at the exact\n"
        "   sentence where the reader benefits. Never write a raw URL.\n"
        "4. If the material does not support a claim, leave the claim out or list it in\n"
        "   claims with what evidence is missing.\n"
        "5. Organise for this platform: a professional feed post is not a tutorial; a\n"
        "   tutorial is not a forum answer.\n\n"
        "## OUTPUT\n\n"
        "Return ONLY JSON:\n"
        '{"headline": "...", "body": "complete platform-ready text with link tokens", '
        '"links": [{"url": "supplied URL", "anchor": "anchor text", '
        '"kind": "primary|supporting", "placement": "where it belongs", '
        '"reason": "why it helps", "fallback": "when links are forbidden"}], '
        '"instructions": ["how to publish manually when needed"], '
        '"claims": [{"claim": "claim made", "needs": "missing support"}]}\n'
    ),
    "parasite_draft_user": (
        "Write the piece.\n\n"
        "## PIECE\n\n{{ parasite_piece }}\n\n"
        "## TARGET PAGE\n\n{{ parasite_page }}\n\n"
        "## LINKS\n\n{{ parasite_links }}\n\n"
        "## LINK POLICY\n\n{{ parasite_link_policy }}\n\n"
        "## CONTEXT\n\n"
        "Language: {{ language }}\nLocale: {{ locale }}\nAudience: {{ audience }}\n"
        "Brand: {{ brand_name }}\nBrand voice: {{ brand_voice }}\n\n"
        "Every planned link needs a token in the body. Output ONLY the JSON object.\n"
    ),
}


# ---------------------------------------------------------------------------
# Bootstrap
# ---------------------------------------------------------------------------
def import_collections(pb: PocketBase) -> None:
    specs = [dict(c) for c in COLLECTIONS]  # type: ignore[var-annotated]
    # PocketBase 0.23 does NOT auto-add the system fields (id/created/updated)
    # when a collection is created with an explicit `fields` array — the list
    # replaces them. Fresh databases need them appended (indexes and every
    # `-created` sort reference them); but a LIVE database whose collections
    # already carry the system fields must NOT receive them again, or the
    # import fails with "duplicate column name: created". So: append each
    # system field only when it is missing from BOTH the spec and the live
    # collection.
    try:
        by_name = {c.name: c.id for c in pb.collections.get_full_list()}
    except Exception:
        by_name = {}
    live_fields: dict[str, set[str]] = {}
    try:
        for c in pb.collections.get_full_list():
            live_fields[c.name] = {str(f.get("name")) for f in c.fields}
    except Exception:
        live_fields = {}

    system_specs = {
        "id": {
            "name": "id",
            "type": "text",
            "required": False,
            "system": True,
            "hidden": False,
            "presentable": False,
            "primaryKey": True,
            "autogeneratePattern": "[a-z0-9]{15}",
            "pattern": "",
            "min": 0,
            "max": 15,
        },
        "created": {
            "name": "created",
            "type": "date",
            "required": False,
            "system": True,
            "hidden": False,
            "presentable": False,
            "onCreate": True,
        },
        "updated": {
            "name": "updated",
            "type": "date",
            "required": False,
            "system": True,
            "hidden": False,
            "presentable": False,
            "onUpdate": True,
        },
    }
    for spec in specs:
        names = {f.get("name") for f in spec.get("fields", [])}
        existing = live_fields.get(spec["name"], set())
        for sys_name in ("id", "created", "updated"):
            if sys_name not in names and sys_name not in existing:
                spec.setdefault("fields", []).append(system_specs[sys_name])

    # Relation fields must reference either an existing collection ID (live
    # DB) or a batch id (`pbc_…`) when the batch creates the collections from
    # scratch — name references are rejected by PocketBase >= 0.23.
    batch_ids = {s["name"]: f"pbc_{zlib.crc32(('base' + s['name']).encode()):08x}" for s in specs}
    for spec in specs:
        spec["id"] = by_name.get(spec["name"]) or batch_ids[spec["name"]]
        for field in spec.get("fields", []):
            if field.get("type") == "relation":
                ref = str(field.get("collectionId") or "")
                if ref in by_name:
                    field["collectionId"] = by_name[ref]
                elif ref in batch_ids:
                    field["collectionId"] = batch_ids[ref]
    try:
        pb.collections.import_collections(collections=specs, delete_missing=False)  # type: ignore[arg-type]
    except Exception as exc:
        raise RuntimeError(
            f"collection import failed: {exc}. "
            "Is PocketBase reachable and the admin credentials valid? "
            "Requires PocketBase >= 0.23."
        ) from exc


def ensure_select_values(pb: PocketBase) -> None:
    """Reconcile select-field values on LIVE collections with the code schema.

    ``import_collections`` merges existing collections field-by-field but does
    NOT replace an existing select field's ``values`` array, so a newly added
    option (e.g. ``google_ads`` on ``integrations.category``) never reaches a
    live database that already has the field. PocketBase then rejects records
    using the new value with ``validation_invalid_value``.

    The write goes through the RAW admin API with camelCase field keys, never
    through the Python SDK's ``collections.update``: the SDK snake-cases field
    metadata on read, so round-tripping ``fields`` silently drops keys like
    ``autogeneratePattern`` on the system ``id`` field — which then makes every
    create fail with ``id: Cannot be blank``.

    Verified live against PocketBase >= 0.23.
    """
    try:
        live = pb.collections.get_full_list()
    except Exception:
        return
    spec_by_name = {spec["name"]: spec for spec in COLLECTIONS}
    token = getattr(pb.auth_store, "token", "")
    base = str(pb.base_url).rstrip("/")
    headers = {"Authorization": token}
    for collection in live:
        spec = spec_by_name.get(collection.name)
        if not spec:
            continue
        wanted: dict[str, list[str]] = {
            f["name"]: list(f.get("values") or [])
            for f in spec.get("fields", [])
            if f.get("type") == "select"
        }
        if not wanted:
            continue
        # Fetch the raw camelCase field metadata (the SDK read is lossy).
        resp = httpx.get(f"{base}/api/collections/{collection.name}", headers=headers)
        if resp.status_code != 200:
            continue
        raw_fields = resp.json().get("fields") or []
        changed = False
        for field in raw_fields:
            if field.get("type") != "select" or field.get("name") not in wanted:
                continue
            values = list(field.get("values") or [])
            missing = [v for v in wanted[field["name"]] if v not in values]
            if missing:
                field["values"] = values + missing
                changed = True
                print(f"{collection.name}.{field['name']}: added select values", missing)
        if changed:
            patched = httpx.patch(
                f"{base}/api/collections/{collection.name}",
                headers=headers,
                json={"fields": raw_fields},
            )
            if patched.status_code != 200:
                print(
                    f"WARNING: could not update {collection.name} select values: "
                    f"{patched.status_code} {patched.text[:200]}",
                    file=sys.stderr,
                )


def ensure_relation_options(pb: PocketBase) -> None:
    """Reconcile relation options (cascadeDelete / required) on LIVE collections.

    ``import_collections`` adds new fields but does not reliably update the
    options of a field that already exists (verified live: ``prompts.project``
    stayed ``cascadeDelete=false`` after the import, so deleting any project
    with a prompt still failed with ``validation_not_unique``). Read the raw
    camelCase field metadata and PATCH only the fields that differ — never the
    SDK's lossy ``collections.update``.
    """
    try:
        live = {c.name for c in pb.collections.get_full_list()}
    except Exception:
        return
    base = str(pb.base_url).rstrip("/")
    headers = {"Authorization": getattr(pb.auth_store, "token", "")}
    for spec in COLLECTIONS:
        name = spec["name"]
        if name not in live:
            continue
        wanted = {f["name"]: f for f in spec.get("fields", []) if f.get("type") == "relation"}
        if not wanted:
            continue
        response = httpx.get(f"{base}/api/collections/{name}", headers=headers, timeout=30)
        if response.status_code != 200:
            continue
        fields = response.json().get("fields") or []
        changed = False
        for field in fields:
            target = wanted.get(str(field.get("name")))
            if field.get("type") != "relation" or target is None:
                continue
            for key in ("cascadeDelete", "required"):
                value = bool(target.get(key))
                if bool(field.get(key)) != value:
                    field[key] = value
                    changed = True
                    print(f"{name}.{field['name']}: {key} -> {value}")
        if changed:
            patched = httpx.patch(
                f"{base}/api/collections/{name}",
                headers=headers,
                json={"fields": fields},
                timeout=30,
            )
            if patched.status_code != 200:
                print(
                    f"WARNING: could not update {name} relation options: "
                    f"{patched.status_code} {patched.text[:200]}",
                    file=sys.stderr,
                )


def ensure_integration_model_field(pb: PocketBase) -> None:
    """Add the dedicated model field without importing unrelated collection indexes."""
    base = str(pb.base_url).rstrip("/")
    headers = {"Authorization": getattr(pb.auth_store, "token", "")}
    url = f"{base}/api/collections/integrations"
    response = httpx.get(url, headers=headers, timeout=15)
    if response.status_code != 200:
        raise RuntimeError(
            f"Could not read integrations schema (HTTP {response.status_code}): {response.text[:200]}"
        )

    fields = response.json().get("fields") or []
    if any(field.get("name") == "model" for field in fields):
        return

    model_field = t("model")
    model_field["id"] = _field_id("text", "model")
    fields.append(model_field)
    response = httpx.patch(url, headers=headers, json={"fields": fields}, timeout=15)
    if response.status_code != 200:
        raise RuntimeError(
            f"Could not add integrations.model (HTTP {response.status_code}): {response.text[:300]}"
        )
    print("integrations: added model field")


def backfill_integration_models(pb: PocketBase) -> None:
    """Copy the saved Connections-form model into integrations.model.

    Existing rows stored the user-entered model inside ``configuration``. The
    dedicated field is now canonical; preserve each existing value without
    inventing provider-specific model IDs for blank rows.
    """
    model_categories = {"llm", "embedding", "reranker", "image"}
    records = pb.collection("integrations").get_full_list()

    from app.repositories.base import record_to_dict
    from app.repositories.projects import ProjectSettingsRepo

    settings_repo = ProjectSettingsRepo(pb)
    setting_candidates = {
        "llm": (
            ("outlineProvider", "outlineModel"),
            ("sectionProvider", "sectionModel"),
            ("metaProvider", "metaModel"),
            ("reviewProvider", "reviewModel"),
            ("defaultLlmProvider", "defaultLlmModel"),
        ),
        "embedding": (("embeddingProvider", "embeddingModel"),),
        "reranker": (("rerankerProvider", "rerankerModel"),),
        "image": (
            ("imageCoverProvider", "imageCoverModel"),
            ("imageInteriorProvider", "imageInteriorModel"),
            ("imageFallbackProvider", "imageFallbackModel"),
        ),
    }
    for raw_record in records:
        record = record_to_dict(raw_record)
        if record.get("category") not in model_categories:
            continue
        config = record.get("configuration") or {}
        model = str(record.get("model") or config.get("model") or "").strip()
        if not model:
            saved_settings = (
                settings_repo.first(filter=f'project="{record.get("project")}"')
                if record.get("project")
                else None
            ) or {}
            candidates = {
                str(saved_settings.get(model_key) or "").strip()
                for provider_key, model_key in setting_candidates[record["category"]]
                if saved_settings.get(model_key)
                and saved_settings.get(provider_key) == record.get("provider")
            }
            model = candidates.pop() if len(candidates) == 1 else ""
        if not model:
            print(
                f"WARNING: integration {record['id']} ({record['category']}) has no saved model; "
                "enter one on the Connections tab. No model was guessed.",
                file=sys.stderr,
            )
            continue
        if record.get("model") != model or config.get("model") != model:
            pb.collection("integrations").update(
                record["id"], {"model": model, "configuration": {**config, "model": model}}
            )
        print(f"integration {record['id']} ({record['category']}): model backfilled")


def ensure_users_fields(pb: PocketBase) -> None:
    """Ensure users.role/displayName exist AND system id/tokenKey keep their
    autogenerate patterns.

    Uses the RAW admin API with camelCase keys, never the SDK's
    ``collections.update``: the SDK snake-cases field metadata on read and
    round-tripping ``fields`` silently drops ``autogeneratePattern`` on the
    system ``id``/``tokenKey`` fields — after which every user create fails
    with ``id: Cannot be blank``. (Same rationale as ``ensure_select_values``.)
    This also REPAIRS a database already damaged that way.
    """
    base = str(pb.base_url).rstrip("/")
    headers = {"Authorization": getattr(pb.auth_store, "token", "")}
    url = f"{base}/api/collections/users"
    response = httpx.get(url, headers=headers, timeout=15)
    if response.status_code != 200:
        raise RuntimeError(
            f"Could not read the users schema (HTTP {response.status_code}): {response.text[:200]}"
        )
    fields = response.json().get("fields") or []
    names = {field.get("name") for field in fields}
    changed = False

    # Repair the system-field defaults the SDK round-trip can have wiped.
    for field in fields:
        if field.get("name") == "id" and not field.get("autogeneratePattern"):
            field["autogeneratePattern"] = "[a-z0-9]{15}"
            field["max"] = 15
            changed = True
        if field.get("name") == "tokenKey" and not field.get("autogeneratePattern"):
            field["autogeneratePattern"] = "[a-zA-Z0-9]{50}"
            changed = True

    additions = [t("displayName"), select("role", ["admin", "member"])]
    for field in additions:
        if field["name"] not in names:
            field["id"] = _field_id(str(field["type"]), str(field["name"]))
            fields.append(field)
            changed = True

    if changed:
        patched = httpx.patch(url, headers=headers, json={"fields": fields}, timeout=15)
        if patched.status_code != 200:
            raise RuntimeError(
                f"Could not update the users schema (HTTP {patched.status_code}): "
                f"{patched.text[:300]}"
            )
        print("users collection: role/displayName and system patterns ensured")


def ensure_users_rules(pb: PocketBase) -> None:
    """Lock the built-in users collection to superuser-only API access (18-A).

    Exception: ``createRule`` is ``@request.context = "oauth2"`` so PocketBase
    can create the account on a first Google/GitHub sign-in. Direct REST
    creates on ``/api/collections/users/records`` have a different context and
    stay blocked. Do NOT lock it again — that makes every new signup fail with
    403 "Only superusers can perform this action" while existing users can
    still log in, which is hard to spot.

    Only rule keys are sent (never ``fields`` — the SDK snake-cases field
    metadata on read, so round-tripping fields would corrupt them). Login and
    auth_refresh use PocketBase auth endpoints, which are not gated by these
    rules; the app reads/writes users through the superuser client.
    """
    users = pb.collections.get_one("users")
    current = {
        "listRule": users.list_rule,
        "viewRule": users.view_rule,
        "createRule": users.create_rule,
        "updateRule": users.update_rule,
        "deleteRule": users.delete_rule,
    }
    if any(current[key] != value for key, value in USERS_RULES.items()):
        pb.collections.update("users", USERS_RULES)
        print("users collection: API rules locked (OAuth2-only signup allowed)")


def ensure_users_auth(pb: PocketBase) -> None:
    """Make Google + GitHub OAuth2 the only way to sign in or sign up.

    Password, OTP and MFA auth are disabled on the users collection. Providers
    are configured from ``GOOGLE_OAUTH_CLIENT_ID/SECRET`` and
    ``GITHUB_OAUTH_CLIENT_ID/SECRET`` when both values are present; otherwise an
    already-configured provider is left untouched (so a live database keeps its
    existing Google client).

    Uses the RAW admin API with camelCase keys, like ``ensure_users_fields``.
    PocketBase merges partially submitted provider configs by name, which is
    what lets us resend a provider without its redacted ``clientSecret``. On an
    older server without that merge the PATCH fails validation instead of
    wiping the secret — we then retry with only the auth-method flags.
    """
    base = str(pb.base_url).rstrip("/")
    headers = {"Authorization": getattr(pb.auth_store, "token", "")}
    url = f"{base}/api/collections/users"
    response = httpx.get(url, headers=headers, timeout=15)
    if response.status_code != 200:
        raise RuntimeError(
            f"Could not read the users schema (HTTP {response.status_code}): {response.text[:200]}"
        )
    data = response.json()

    oauth2 = dict(data.get("oauth2") or {})
    providers = [
        dict(p)
        for p in (oauth2.get("providers") or [])
        if str(p.get("name") or "") in {"google", "github"}
    ]
    by_name = {str(p.get("name")): p for p in providers}

    credentials = {
        "google": (settings.google_oauth_client_id, settings.google_oauth_client_secret),
        "github": (settings.github_oauth_client_id, settings.github_oauth_client_secret),
    }
    for name, (client_id, client_secret) in credentials.items():
        if not client_id:
            continue
        provider = by_name.get(name)
        if provider is None:
            if not client_secret:
                continue
            provider = {
                "pkce": None,
                "name": name,
                "clientId": client_id,
                "clientSecret": client_secret,
                "authURL": "",
                "tokenURL": "",
                "userInfoURL": "",
                "displayName": "",
                "extra": {},
            }
            providers.append(provider)
            by_name[name] = provider
        else:
            provider["clientId"] = client_id
            if client_secret:
                provider["clientSecret"] = client_secret

    oauth2["providers"] = providers
    oauth2["enabled"] = bool(providers)

    auth_flags = {
        # Keep the read objects intact (identityFields, templates, duration…)
        # and only flip the switch: a partial nested object would reset them.
        "passwordAuth": {**(data.get("passwordAuth") or {}), "enabled": False},
        "otp": {**(data.get("otp") or {}), "enabled": False},
        "mfa": {**(data.get("mfa") or {}), "enabled": False},
    }

    patched = httpx.patch(url, headers=headers, json={"oauth2": oauth2, **auth_flags}, timeout=20)
    if patched.status_code != 200:
        if "clientSecret" not in patched.text:
            raise RuntimeError(
                f"Could not update the users auth options (HTTP {patched.status_code}): "
                f"{patched.text[:300]}"
            )
        # Old PocketBase: provider configs cannot be merged without resending
        # the secret. Still enforce OAuth-only sign-in, leave providers as-is.
        fallback = httpx.patch(url, headers=headers, json=auth_flags, timeout=20)
        if fallback.status_code != 200:
            raise RuntimeError(
                f"Could not disable password sign-in (HTTP {fallback.status_code}): "
                f"{fallback.text[:300]}"
            )
        print(
            "WARNING: OAuth providers were left unchanged (server cannot merge "
            "redacted client secrets). Configure Google/GitHub in the PocketBase "
            "dashboard, then re-run bootstrap."
        )
    else:
        print("users collection: OAuth-only sign-in enabled (google, github)")
        print("users collection: sign-in providers = " + (", ".join(sorted(by_name)) or "none"))

    if patched.status_code != 200:
        existing = [
            str(p.get("name") or "") for p in (data.get("oauth2") or {}).get("providers") or []
        ]
        print(
            "users collection: sign-in providers = "
            + (", ".join(sorted(n for n in existing if n)) or "none")
        )
    elif not by_name:
        print(
            "WARNING: no OAuth provider is configured — nobody can sign in. Set "
            "GOOGLE_OAUTH_CLIENT_ID/SECRET or GITHUB_OAUTH_CLIENT_ID/SECRET and "
            "re-run bootstrap."
        )


# ---------------------------------------------------------------------------
# Billing: default credit packs (idempotent; safe to re-run)
# ---------------------------------------------------------------------------
DEFAULT_BILLING_PRODUCTS: list[dict[str, Any]] = [
    {
        "code": "cloud",
        "name": "Cloud",
        "description": "Managed EzDistro instance — unlimited projects, your own provider keys.",
        "type": "plan",
        "active": True,
        "priceCents": 4900,
        "currency": "USD",
        # Fill these from the Gumroad product before enabling checkout.
        "gumroadProductId": "",
        "gumroadPermalink": "",
        "credits": 0,
        "planDays": 30,
        "features": [
            "Managed instance",
            "Unlimited projects",
            "Bring your own provider keys",
            "Backups & upgrades",
        ],
        "sortOrder": 10,
    },
    {
        "code": "cloud_ai",
        "name": "Cloud + Managed AI",
        "description": "Everything in Cloud, plus ~30 managed-AI articles per month.",
        "type": "plan",
        "active": True,
        "priceCents": 9900,
        "currency": "USD",
        # Fill these from the Gumroad product before enabling checkout.
        "gumroadProductId": "",
        "gumroadPermalink": "",
        "credits": 30,
        "planDays": 30,
        "features": [
            "Everything in Cloud",
            "~30 managed-AI articles per month",
            "Top up any time",
        ],
        "sortOrder": 20,
    },
    {
        "code": "setup",
        "name": "Setup & onboarding",
        "description": "We deploy EzDistro and connect your providers.",
        "type": "service",
        "active": True,
        "priceCents": 29900,
        "currency": "USD",
        # Fill these from the Gumroad product before enabling checkout.
        "gumroadProductId": "",
        "gumroadPermalink": "",
        "credits": 0,
        "planDays": 0,
        "features": ["Deployment", "Provider setup", "Handover call"],
        "sortOrder": 30,
    },
]

# Credit-pack codes from the earlier per-article model. Deactivated (not
# deleted) so existing invoices keep resolving.
LEGACY_BILLING_CODES = ("starter", "growth", "scale")


def seed_billing_products(pb: PocketBase) -> None:
    """Create the plan catalog once and retire the old credit-pack codes.

    Existing rows are never overwritten — operators may re-price or rename
    products in the PocketBase admin and a re-bootstrap must not undo that.
    """
    for spec in DEFAULT_BILLING_PRODUCTS:
        try:
            pb.collection("billing_products").get_first_list_item(
                f'code="{spec["code"]}"', {"perPage": 1}
            )
            continue
        except Exception:
            pass
        pb.collection("billing_products").create(spec)
    for code in LEGACY_BILLING_CODES:
        try:
            row = pb.collection("billing_products").get_first_list_item(
                f'code="{code}"', {"perPage": 1}
            )
        except Exception:
            continue
        from app.repositories.base import record_to_dict

        row = record_to_dict(row) if not isinstance(row, dict) else row
        if row.get("active"):
            pb.collection("billing_products").update(row["id"], {"active": False})
            print(f"billing_products: retired legacy pack {code}")
    print("billing_products: plan catalog ensured")


def seed_defaults(pb: PocketBase) -> None:
    # app_settings singleton
    try:
        existing = pb.collection("app_settings").get_first_list_item(
            'key="default"', {"perPage": 1}
        )
    except Exception:
        existing = None
    if not existing:
        pb.collection("app_settings").create(
            {
                "key": "default",
                "value": {
                    "default_llm_provider": "openai_compat",
                    "default_embedding_provider": "openai_compat",
                    "default_embedding_model": "",
                    "default_embedding_dimensions": 0,
                    "heartbeat_interval": 15,
                    "llm": {
                        "outline": {
                            "provider": "openai_compat",
                            "model": "",
                            "temperature": 0.7,
                            "max_tokens": 4096,
                            "timeout": 120,
                        },
                        "section": {
                            "provider": "openai_compat",
                            "model": "",
                            "temperature": 0.7,
                            "max_tokens": 4096,
                            "timeout": 120,
                        },
                        "meta": {"provider": "", "model": ""},
                        "review": {"provider": "", "model": ""},
                    },
                },
            }
        )
        print("app_settings: seeded")

    # global default prompts (project unset)
    for ptype, content in DEFAULT_PROMPTS.items():
        _upsert_prompt(pb, project_id="", ptype=ptype, name="default", content=content)
    print("prompts: global defaults seeded")


def _upsert_prompt(
    pb: PocketBase, *, project_id: str, ptype: str, name: str, content: str, updated_by: str = ""
) -> None:
    """Append-style versioning: insert a NEW row with version+1, deactivate the old.

    Idempotent: when the latest version already has identical content, nothing
    changes — re-bootstraps never reset customized or already-current prompts.
    """
    proj_filter = 'project=""' if not project_id else f'project="{project_id}"'
    try:
        latest = pb.collection("prompts").get_first_list_item(
            f'{proj_filter} && type="{ptype}" && name="{name}"', {"sort": "-version", "perPage": 1}
        )
    except Exception:
        latest = None
    if latest is not None and (latest.content or "") == content:
        # already seeded with this exact content — leave the active row alone
        return
    try:
        active = pb.collection("prompts").get_first_list_item(
            f'{proj_filter} && type="{ptype}" && name="{name}" && active=true', {"perPage": 1}
        )
    except Exception:
        active = None
    version = int(getattr(latest, "version", 0) or 0) + 1
    if active:
        pb.collection("prompts").update(active.id, {"active": False})
    pb.collection("prompts").create(
        {
            "project": project_id or None,
            "type": ptype,
            "name": name,
            "content": content,
            "version": version,
            "active": True,
            "variables": {},
            "updatedBy": updated_by,
        }
    )


def seed_admin_user(pb: PocketBase) -> None:
    """Provision (or promote) the platform admin, matched by email.

    Sign-in is OAuth-only, so ``SEED_ADMIN_PASSWORD`` is never a login secret:
    it only exists because the PocketBase users collection requires a password
    field. The admin must sign in with Google/GitHub using exactly
    ``SEED_ADMIN_EMAIL`` — PocketBase links the OAuth identity to the existing
    record by verified email, and the admin role stays. Running bootstrap again
    also promotes an account that signed up first, which is the recovery path
    when nobody had the role yet.
    """
    email = os.getenv("SEED_ADMIN_EMAIL", "admin@ezdistro.local").strip()
    password = os.getenv("SEED_ADMIN_PASSWORD", "")
    try:
        existing = pb.collection("users").get_first_list_item(f'email="{email}"', {"perPage": 1})
        if str(existing.role or "") != "admin":
            pb.collection("users").update(existing.id, {"role": "admin"})
            print(f"seed admin promoted: {email}")
        else:
            print("seed admin already exists:", email)
        return
    except Exception:
        pass
    if not password:
        print(f"SKIP: no user {email} yet (set SEED_ADMIN_PASSWORD to pre-create it).")
        return
    pb.collection("users").create(
        {
            "email": email,
            "password": password,
            "passwordConfirm": password,
            "role": "admin",
            "displayName": "EzDistro Admin",
            "verified": True,
        }
    )
    print(
        f"seed admin created: {email} — sign in with Google/GitHub using this "
        "exact email to claim the admin role."
    )


# ---------------------------------------------------------------------------
# Manual-import mirror (pb_collections_import.json)
# ---------------------------------------------------------------------------
# The Admin UI's collection import takes the same shape as an export: every
# collection and field carries a fixed id, and relation fields point at the
# target collection's id. import_collections() derives those ids
# deterministically, so the mirror is generated from COLLECTIONS rather than
# hand-maintained — the two files can no longer drift.
_SYSTEM_FIELD_IDS = {"id": "textbf396750", "created": "dateb23db7b8", "updated": "datec69b96f7"}
# The built-in auth collection: not in COLLECTIONS, but `users` relations must
# point at its real id in the import file.
BUILTIN_COLLECTION_IDS = {"users": "_pb_users_auth_"}


def _collection_id(name: str) -> str:
    return f"pbc_{zlib.crc32(f'base{name}'.encode()):08x}"


def _field_id(field_type: str, name: str) -> str:
    return f"{field_type}{zlib.crc32(name.encode()):08x}"


def _system_fields() -> list[dict[str, Any]]:
    """The id/created/updated fields PocketBase adds to every collection."""
    return [
        {
            "name": "id",
            "type": "text",
            "required": False,
            "system": True,
            "hidden": False,
            "presentable": False,
            "primaryKey": True,
            "autogeneratePattern": "[a-z0-9]{15}",
            "pattern": "",
            "min": 0,
            "max": 15,
            "id": _SYSTEM_FIELD_IDS["id"],
        },
        {
            "name": "created",
            "type": "date",
            "required": False,
            "system": True,
            "hidden": False,
            "presentable": False,
            "onCreate": True,
            "id": _SYSTEM_FIELD_IDS["created"],
        },
        {
            "name": "updated",
            "type": "date",
            "required": False,
            "system": True,
            "hidden": False,
            "presentable": False,
            "onUpdate": True,
            "id": _SYSTEM_FIELD_IDS["updated"],
        },
    ]


def export_collections_json(path: str = "pb_collections_import.json") -> None:
    """Regenerate the manual-import mirror from COLLECTIONS (idempotent)."""
    ids = {spec["name"]: _collection_id(spec["name"]) for spec in COLLECTIONS}
    out: list[dict[str, Any]] = []
    for spec in COLLECTIONS:
        fields: list[dict[str, Any]] = []
        for field in spec["fields"]:
            entry = dict(field)
            if entry.get("type") == "relation":
                ref = str(entry.get("collectionId") or "")
                entry["collectionId"] = ids.get(ref) or BUILTIN_COLLECTION_IDS.get(ref, ref)
            entry["id"] = _field_id(str(entry["type"]), str(entry["name"]))
            fields.append(entry)
        out.append(
            {**spec, "fields": fields + _system_fields(), "id": ids[spec["name"]], "system": False}
        )
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(f"✓ wrote {path} ({len(out)} collections)")


def main() -> None:
    if not settings.pb_admin_email or not settings.pb_admin_password:
        print("ERROR: PB_ADMIN_EMAIL and PB_ADMIN_PASSWORD env vars are required.", file=sys.stderr)
        sys.exit(1)
    pb = PocketBase(settings.pb_url, auto_snake_case=False)
    try:
        pb.collection("_superusers").auth_with_password(
            settings.pb_admin_email, settings.pb_admin_password
        )
    except Exception:
        pb.collection("_admins").auth_with_password(
            settings.pb_admin_email, settings.pb_admin_password
        )

    if "--metadata-migrate" in sys.argv:
        ensure_integration_model_field(pb)
        backfill_integration_models(pb)
        print("✓ integration models backfilled")
        return

    import_collections(pb)
    time.sleep(0.5)
    ensure_integration_model_field(pb)
    ensure_select_values(pb)
    ensure_relation_options(pb)
    backfill_integration_models(pb)
    ensure_users_fields(pb)
    ensure_users_rules(pb)
    ensure_users_auth(pb)
    seed_defaults(pb)
    seed_billing_products(pb)
    seed_admin_user(pb)
    print("✓ bootstrap complete")


if __name__ == "__main__":
    if "--export" in sys.argv:
        rest = sys.argv[sys.argv.index("--export") + 1 :]
        export_collections_json(
            rest[0] if rest and not rest[0].startswith("-") else "pb_collections_import.json"
        )
    else:
        main()
