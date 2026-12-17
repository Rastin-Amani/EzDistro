"""Search Console OAuth client adapter (Connections tab category `search_console`).

Like Google Ads, this is not a data provider: it is the OAuth client used to
authorise a Search Console property. The project's integration row holds the
public configuration (`property`, `client_id`, `redirect_uri`) and the
encrypted client secret + refresh token; access tokens stay in memory.
"""

from __future__ import annotations

from typing import Any

from app.providers.base import PermanentError


class SearchConsoleOAuthProvider:
    category = "search_console"
    provider_name = "search_console"
    PROVIDER_META: dict[str, Any] = {
        "description": "Google Search Console OAuth client and property",
        "requires_api_key": True,
        "supports_model_listing": False,
        "configuration_fields": ["property", "client_id", "redirect_uri"],
        "secret_fields": ["client_secret"],
    }

    def __init__(
        self,
        *,
        property: str = "",
        client_id: str = "",
        client_secret: str = "",
        redirect_uri: str = "",
        refresh_token: str = "",
        timeout: float = 45.0,
    ) -> None:
        if not client_id or not client_secret:
            raise PermanentError(
                "Search Console needs a client ID and client secret. "
                "Add a Search Console connection on the Connections tab."
            )
        self.property = property
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self.refresh_token = refresh_token
        self.timeout = timeout
        self.provider_name = type(self).provider_name

    async def ping(self) -> bool:
        return bool(self.client_id and self.client_secret)

    async def aclose(self) -> None:
        return None
