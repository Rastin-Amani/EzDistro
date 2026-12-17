"""Search Console OAuth connection service.

The OAuth *client* and the refresh token live on the project's `integrations`
row (`category="search_console"`): configuration holds the public `property`,
`client_id`, `redirect_uri` and a masked secret preview; `secretsEnc` holds the
client secret and refresh token (Fernet). Access tokens stay in memory.

The callback path is `/integrations/search-console/callback`; register that
exact URI on the Google Cloud OAuth client — in production,
`https://app.ezdistro.space/integrations/search-console/callback` (a mismatch is
the same class of error as a wrong auth callback).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any
from urllib.parse import urlencode

import httpx
from structlog import get_logger

from app.config import settings
from app.providers.base import PermanentError, TransientError
from app.providers.http import with_retry
from app.providers.search_console import SearchConsoleClient
from app.repositories.integrations import IntegrationRepo
from app.services.secrets import get_secrets_service

logger = get_logger(__name__)

SEARCH_CONSOLE_SCOPE = "https://www.googleapis.com/auth/webmasters.readonly"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
STATE_TTL_SECONDS = 900
SEARCH_CONSOLE_CATEGORY = "search_console"
CALLBACK_PATH = "/integrations/search-console/callback"

_TOKEN_ERRORS = {
    "invalid_grant": "Search Console access was revoked or expired. Reconnect Search Console.",
    "invalid_client": "Search Console client credentials are misconfigured. Check the connection.",
    "redirect_uri_mismatch": (
        "The redirect URI does not match the Google Cloud OAuth client. "
        "Register /integrations/search-console/callback exactly."
    ),
    "access_denied": "You declined the Search Console permission request.",
    "invalid_request": "Google rejected the OAuth request. Try connecting again.",
}


def _integration(pb: Any, project_id: str) -> dict[str, Any] | None:
    return IntegrationRepo(pb).get_active(project_id, SEARCH_CONSOLE_CATEGORY)


def _decrypt_secrets(integration: dict[str, Any] | None) -> dict[str, str]:
    if not integration:
        return {}
    encrypted = integration.get("secretsEnc") or ""
    if not encrypted:
        return {}
    try:
        data = json.loads(get_secrets_service().decrypt(encrypted))
    except ValueError as exc:
        raise PermanentError(
            "The stored Search Console credentials cannot be decrypted "
            "(SECRETS_KEY changed). Re-save the Search Console connection."
        ) from exc
    return {str(key): str(value) for key, value in data.items() if value}


def credentials(pb: Any, project_id: str) -> dict[str, str]:
    """No env fallback: Search Console is always a per-project connection."""
    integration = _integration(pb, project_id)
    if not integration:
        return {}
    config = integration.get("configuration") or {}
    stored = _decrypt_secrets(integration)
    return {
        "property": str(config.get("property") or ""),
        "client_id": str(config.get("client_id") or ""),
        "client_secret": stored.get("client_secret", ""),
        "refresh_token": stored.get("refresh_token", ""),
        "redirect_uri": str(config.get("redirect_uri") or ""),
    }


def connection_state(integration: dict[str, Any] | None) -> tuple[bool, bool]:
    """(connected, client_configured) from an already-loaded integration row."""
    if not integration:
        return False, False
    config = integration.get("configuration") or {}
    client_id = str(config.get("client_id") or "")
    try:
        stored = _decrypt_secrets(integration)
    except PermanentError:
        return False, False
    return bool(stored.get("refresh_token")), bool(client_id and stored.get("client_secret"))


def client_configured(pb: Any, project_id: str) -> bool:
    """Read-only probe used by page renders — never raises."""
    return connection_state(_integration(pb, project_id))[1]


def connected(pb: Any, project_id: str) -> bool:
    return connection_state(_integration(pb, project_id))[0]


def property_for(pb: Any, project_id: str) -> str:
    try:
        configured = credentials(pb, project_id).get("property") or ""
    except PermanentError:
        configured = ""
    if configured:
        return configured
    from app.repositories.projects import ProjectSettingsRepo

    state = ProjectSettingsRepo(pb).get_for_project(project_id).get("searchConsole") or {}
    return str(state.get("property") or "")


def sites_from_integration(integration: dict[str, Any] | None) -> list[dict[str, str]]:
    sites = ((integration or {}).get("configuration") or {}).get("sites") or []
    return [
        {
            "siteUrl": str(item.get("siteUrl") or ""),
            "permissionLevel": str(item.get("permissionLevel") or ""),
        }
        for item in sites
        if isinstance(item, dict) and item.get("siteUrl")
    ]


def sites_for(pb: Any, project_id: str) -> list[dict[str, str]]:
    return sites_from_integration(_integration(pb, project_id))


def redirect_uri(request_base: str, *, pb: Any = None, project_id: str = "") -> str:
    configured = ""
    if pb is not None and project_id:
        try:
            configured = credentials(pb, project_id).get("redirect_uri") or ""
        except PermanentError:
            configured = ""
    if configured:
        return configured
    return request_base.rstrip("/") + CALLBACK_PATH


# ---------------------------------------------------------------------------
# Signed OAuth state
# ---------------------------------------------------------------------------
def _state_key() -> bytes:
    key = settings.effective_secrets_key
    return key if isinstance(key, bytes) else str(key).encode()


def make_state(*, user_id: str, project_id: str = "") -> str:
    payload = {"u": user_id, "p": project_id, "t": int(time.time()), "k": "sc"}
    raw = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    sig = hmac.new(_state_key(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{raw}.{sig}"


def read_state(state: str) -> dict[str, Any]:
    raw, _, sig = (state or "").partition(".")
    if not raw or not sig:
        raise PermanentError("Search Console connection request is malformed")
    expected = hmac.new(_state_key(), raw.encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig, expected):
        raise PermanentError("Search Console connection request could not be verified")
    try:
        padded = raw + "=" * (-len(raw) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded))
    except Exception as exc:  # noqa: BLE001 - any decode failure is the same answer
        raise PermanentError("Search Console connection request is malformed") from exc
    if int(payload.get("t", 0)) + STATE_TTL_SECONDS < int(time.time()):
        raise PermanentError("Search Console connection request expired. Start again.")
    return payload


def authorize_url(
    state: str, *, request_base: str = "", pb: Any = None, project_id: str = ""
) -> str:
    creds = credentials(pb, project_id)
    if not (creds.get("client_id") and creds.get("client_secret")):
        raise PermanentError(
            "Search Console is not configured for this project. Add a Search Console "
            "connection on the Connections tab."
        )
    params = {
        "client_id": creds["client_id"],
        "redirect_uri": redirect_uri(request_base, pb=pb, project_id=project_id),
        "response_type": "code",
        "scope": SEARCH_CONSOLE_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
        "include_granted_scopes": "true",
        "state": state,
    }
    return f"{AUTH_URL}?{urlencode(params)}"


# ---------------------------------------------------------------------------
# Token exchange
# ---------------------------------------------------------------------------
def _human_token_error(data: dict[str, Any], status: int) -> str:
    code = str(data.get("error") or "")
    return _TOKEN_ERRORS.get(code) or f"Google sign-in failed (HTTP {status})."


async def _post_token(payload: dict[str, str]) -> dict[str, Any]:
    async def call() -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(TOKEN_URL, data=payload)
        if response.status_code >= 400:
            try:
                body = response.json()
            except Exception:  # noqa: BLE001
                body = {}
            message = _human_token_error(body, response.status_code)
            if response.status_code >= 500 or response.status_code == 429:
                raise TransientError(message, details={"oauth_error": body.get("error")})
            raise PermanentError(message, details={"oauth_error": body.get("error")})
        return dict(response.json())

    return await with_retry(call, attempts=2, what="search_console token")


async def exchange_code(
    code: str, *, request_base: str = "", pb: Any = None, project_id: str = ""
) -> dict[str, Any]:
    if not code:
        raise PermanentError("Google did not return an authorization code.")
    creds = credentials(pb, project_id)
    return await _post_token(
        {
            "code": code,
            "client_id": creds["client_id"],
            "client_secret": creds["client_secret"],
            "redirect_uri": redirect_uri(request_base, pb=pb, project_id=project_id),
            "grant_type": "authorization_code",
        }
    )


async def connect(pb: Any, *, project_id: str, code: str, request_base: str = "") -> dict[str, Any]:
    """Exchange the callback code and store it on the project's integration row."""
    integration = _integration(pb, project_id)
    if not integration:
        raise PermanentError(
            "Save the Search Console connection (client ID and secret) before connecting."
        )
    tokens = await exchange_code(code, request_base=request_base, pb=pb, project_id=project_id)
    refresh = str(tokens.get("refresh_token") or "")
    if not refresh:
        # Re-consent often returns no refresh token when one already exists.
        refresh = _decrypt_secrets(integration).get("refresh_token", "")
    if not refresh:
        raise PermanentError(
            "Google did not return a refresh token. Remove EZDistro's access in your "
            "Google account and connect again."
        )
    config = dict(integration.get("configuration") or {})
    client_secret = _decrypt_secrets(integration).get("client_secret", "")
    secrets_enc = get_secrets_service().encrypt(
        json.dumps(
            {"client_secret": client_secret, "refresh_token": refresh},
            ensure_ascii=False,
        )
    )
    sites = await _fetch_sites(tokens.get("access_token", ""), refresh, integration)
    if not config.get("property") and sites:
        config["property"] = sites[0]["siteUrl"]
    config["sites"] = sites
    IntegrationRepo(pb).update(
        integration["id"], {"configuration": config, "secretsEnc": secrets_enc}
    )
    logger.info(
        "search_console.connected",
        integration_id=integration.get("id"),
        project_id=project_id,
        sites=len(sites),
    )
    return {"integration": integration["id"], "sites": sites}


async def _fetch_sites(
    access_token: str, refresh_token: str, integration: dict[str, Any]
) -> list[dict[str, str]]:
    """List properties after connect; failure is not fatal to the token store."""
    config = integration.get("configuration") or {}
    stored = _decrypt_secrets(integration)
    try:
        client = SearchConsoleClient(
            client_id=str(config.get("client_id") or ""),
            client_secret=stored.get("client_secret", ""),
            refresh_token=refresh_token,
            attempts=1,
        )
        try:
            return await client.list_sites()
        finally:
            await client.aclose()
    except Exception as exc:  # noqa: BLE001 - the connection is still usable
        logger.warning("search_console.site_list_failed", error=str(exc)[:300])
        return []


def set_property(pb: Any, project_id: str, property_value: str) -> dict[str, Any]:
    integration = _integration(pb, project_id)
    if not integration:
        raise PermanentError("Connect Search Console first.")
    config = dict(integration.get("configuration") or {})
    config["property"] = property_value.strip()
    updated = IntegrationRepo(pb).update(integration["id"], {"configuration": config})
    from app.repositories.projects import ProjectSettingsRepo

    settings_repo = ProjectSettingsRepo(pb)
    current = settings_repo.get_for_project(project_id)
    state = dict(current.get("searchConsole") or {})
    state["property"] = config["property"]
    settings_repo.upsert(project_id, {"searchConsole": state})
    return updated


def disconnect(pb: Any, project_id: str) -> None:
    """Keep the OAuth client (so reconnecting is one click) but drop the token."""
    integration = _integration(pb, project_id)
    if not integration:
        return
    stored = _decrypt_secrets(integration)
    secrets_enc = get_secrets_service().encrypt(
        json.dumps({"client_secret": stored.get("client_secret", "")}, ensure_ascii=False)
    )
    IntegrationRepo(pb).update(integration["id"], {"secretsEnc": secrets_enc})
    logger.info("search_console.disconnected", project_id=project_id)


def client_for_project(pb: Any, project_id: str) -> SearchConsoleClient:
    creds = credentials(pb, project_id)
    if not creds.get("refresh_token"):
        raise PermanentError("Connect Search Console before syncing.")
    return SearchConsoleClient(
        client_id=creds["client_id"],
        client_secret=creds["client_secret"],
        refresh_token=creds["refresh_token"],
    )


async def refresh_sites(pb: Any, project_id: str) -> list[dict[str, str]]:
    integration = _integration(pb, project_id)
    if not integration:
        raise PermanentError("Connect Search Console first.")
    client = client_for_project(pb, project_id)
    try:
        sites = await client.list_sites()
    finally:
        await client.aclose()
    config = dict(integration.get("configuration") or {})
    config["sites"] = sites
    if not config.get("property") and sites:
        config["property"] = sites[0]["siteUrl"]
    IntegrationRepo(pb).update(integration["id"], {"configuration": config})
    return sites


async def test_connection(pb: Any, project_id: str) -> dict[str, Any]:
    """Cheap authenticated call; used by the Connections test button."""
    client = client_for_project(pb, project_id)
    started = time.monotonic()
    try:
        sites = await client.list_sites()
    finally:
        await client.aclose()
    property_value = property_for(pb, project_id)
    return {
        "ok": True,
        "latency_ms": int((time.monotonic() - started) * 1000),
        "message": (
            f"{len(sites)} propert{'y' if len(sites) == 1 else 'ies'} visible"
            + (f", using {property_value}" if property_value else ", pick a property")
        ),
        "sites": sites,
    }
