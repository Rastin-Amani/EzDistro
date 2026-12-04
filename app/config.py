"""Application configuration (pydantic-settings, env-driven)."""

import hashlib
import uuid
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # --- app ---
    env: str = "dev"  # dev | production
    app_version: str = "1.33.2"
    app_name: str = "EzDistro Platform"

    # --- PocketBase ---
    pb_url: str = "http://127.0.0.1:8090"
    pb_admin_email: str = ""
    pb_admin_password: str = ""

    # Fernet key (32 url-safe base64 bytes) used to encrypt stored credentials.
    # In dev an empty value derives a stable key; production MUST set SECRETS_KEY.
    secrets_key: str = ""

    # --- Qdrant (default; per-project config lives in credentials) ---
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_api_key: str = ""

    # SSRF guard: reject private/loopback/link-local target hosts unless enabled (local dev).
    allow_private_networks: bool = False

    # --- worker process ---
    worker_id: str = ""  # empty → auto-generated per process
    poll_interval_seconds: float = 5.0
    lease_seconds: int = 300  # job lease duration
    heartbeat_interval_seconds: float = 15.0
    max_concurrent_jobs: int = 4  # global worker concurrency cap
    schedule_poll_interval_seconds: float = 60.0
    schedule_window_minutes: int = 15  # how far ahead due schedules are picked up

    # expose Ollama as a selectable LLM provider (intentionally opt-in)
    ollama_enabled: bool = False

    # --- bounded provider concurrency (rate limits) ---
    llm_concurrency: int = 4  # max concurrent LLM calls per worker
    embedding_concurrency: int = 4  # max concurrent embedding batches per worker
    publish_concurrency: int = 2  # max concurrent WordPress publishes per worker

    # --- observability ---
    # record every provider call as a job_event (opt-in; default is debug logs)
    provider_events_enabled: bool = False

    # --- Google Ads (SEO research) ---
    # Application-level OAuth client (Google Cloud Console, web application).
    # Developer tokens were sunset 2026-09-09; access level now rides on the
    # Google Cloud project, so there is no end-user developer-token workflow.
    google_ads_client_id: str = ""
    google_ads_client_secret: str = ""
    google_ads_redirect_uri: str = ""
    # Sent only if set (back-compat; Google now ignores it).
    google_ads_developer_token: str = ""
    google_ads_api_version: str = "v25"
    google_ads_login_customer_id: str = ""  # optional manager account

    @property
    def google_ads_configured(self) -> bool:
        return bool(
            self.google_ads_client_id
            and self.google_ads_client_secret
            and self.google_ads_redirect_uri
        )

    # --- SEO research defaults ---
    research_max_keywords_per_run: int = 0  # 0/negative → uncapped by the pipeline
    research_max_competitor_pages: int = 0  # 0 → crawl every discovered page (no cap)
    research_max_serp_queries: int = 0  # 0 → no live SERP queries
    research_crawl_concurrency: int = 4
    research_google_ads_concurrency: int = 2  # Keyword Planning is tightly limited

    # --- web ---
    page_size: int = 25  # default pagination for UI lists

    # --- product analytics (Umami) ---
    # Empty website id disables tracking entirely. `umami_domains` is passed to
    # the tracker's data-domains, so dev/staging hosts (localhost, previews) are
    # ignored even though the dashboard id is present in `.env`.
    # Self-hosted Umami: point the script URL at your instance's /script.js.
    umami_script_url: str = "https://cloud.umami.is/script.js"
    umami_website_id: str = ""
    umami_domains: str = ""

    @property
    def umami_enabled(self) -> bool:
        return bool(self.umami_website_id)

    # --- public app URL ---
    # Canonical origin of THIS app, used for the billing checkout return URL and
    # as the OAuth callback fallback (normally the callback follows the origin
    # the browser actually reached). No trailing slash.
    public_app_url: str = "http://localhost:8000"
    oauth_callback_path: str = "/auth/oauth2/callback"

    @property
    def oauth_callback_url(self) -> str:
        return self.public_app_url.rstrip("/") + self.oauth_callback_path

    # --- local dev sign-in bypass ---
    # When set (and ENV is not production), every request is treated as this
    # user without an OAuth round trip. Empty by default and ignored in
    # production, so a real deployment can never pick it up.
    dev_auto_login_email: str = ""

    # --- OAuth sign-in providers (written to PocketBase by bootstrap) ---
    # Google/GitHub are the only sign-in methods. Credentials live in the
    # PocketBase users collection auth options; these env vars let `make
    # bootstrap` provision/rotate them without the PB dashboard. Empty values
    # leave an already-configured provider untouched.
    google_oauth_client_id: str = ""
    google_oauth_client_secret: str = ""
    github_oauth_client_id: str = ""
    github_oauth_client_secret: str = ""

    # --- billing / payments ---
    # Disabled by default so self-hosted deployments keep working unchanged until
    # an operator turns monetization on. When enabled, managed-AI article
    # generation is metered against purchased credits.
    billing_enabled: bool = False
    billing_provider: str = "gumroad"
    billing_currency: str = "USD"
    # BYO provider keys are unmetered. Managed-AI generations (a project with no
    # enabled LLM integration) consume purchased managed-AI credits.
    billing_article_cost: int = 1
    # Minimum seconds between two checkout creations for the same user (abuse guard).
    billing_checkout_cooldown_seconds: int = 5

    # --- Gumroad provider ---
    # Seller API token (Gumroad → Settings → Advanced → Applications). Server-side
    # only: it can read every sale on the account, so it is never rendered/logged.
    gumroad_access_token: str = ""
    # Locally generated shared secret. Gumroad's API resource subscriptions do
    # not sign pings, so the registered webhook URL carries this secret
    # (?secret=…) and it is compared in constant time. If the seller enables
    # Settings → Advanced → Ping signing, the X-Gumroad-Signature HMAC is
    # verified instead (stronger; no secret in the URL).
    gumroad_webhook_secret: str = ""
    # Public product-page base. Gumroad has no "create checkout session" API —
    # checkout happens on Gumroad's own page for a product configured there.
    gumroad_checkout_base_url: str = "https://gumroad.com/l"
    # Name of the Gumroad checkout custom field that carries our per-invoice
    # correlation token. Must match the product's field exactly; optional, since
    # the `reference` URL parameter is the fallback correlation path.
    gumroad_checkout_reference_field: str = "Application Checkout Reference"
    gumroad_timeout_seconds: float = 20.0

    @property
    def gumroad_configured(self) -> bool:
        """Billing can take money only with both the API token and a webhook secret."""
        return bool(self.gumroad_access_token and self.gumroad_webhook_secret)

    @property
    def billing_webhook_secret(self) -> str:
        return self.gumroad_webhook_secret

    @property
    def is_prod(self) -> bool:
        return self.env.lower() == "production"

    @property
    def derived_worker_id(self) -> str:
        return self.worker_id or uuid.uuid4().hex[:12]

    @property
    def effective_secrets_key(self) -> bytes:
        """Return the Fernet key bytes.

        Production requires SECRETS_KEY (a predictable dev-derived key would
        make stored provider credentials recoverable by anyone). The dev
        fallback is deterministic per environment and only allowed outside prod.
        """
        if self.secrets_key:
            return self.secrets_key.encode("utf-8")
        if self.is_prod:
            raise RuntimeError(
                "SECRETS_KEY must be set in production (32 bytes, url-safe base64) — "
                "provider credentials are encrypted with it at rest."
            )
        digest = hashlib.sha256(f"ezdistro-dev-key::{self.pb_url}::{self.env}".encode()).digest()
        import base64

        return base64.urlsafe_b64encode(digest)


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
