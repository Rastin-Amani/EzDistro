"""Google Search Console data adapter (Search Analytics + sites list).

OAuth client credentials and the refresh token live on the project's
`integrations` row (`category="search_console"`); this module only speaks to
Google. It copies the token-refresh pattern from the Google Ads client on
purpose — the Ads keyword path is load-bearing and does not need a refactor to
serve Search Console.

Search Console returns top rows only and lags two to three days; the ingestion
window (28 complete days ending today−3) is applied by the job, not here.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any
from urllib.parse import quote

import httpx

from app.providers.base import PermanentError, TransientError

_TOKEN_URL = "https://oauth2.googleapis.com/token"
_API_HOST = "https://www.googleapis.com/webmasters/v3"
MAX_ROW_LIMIT = 25_000

_HUMAN_ERRORS = {
    401: "Search Console authorization was rejected — reconnect Search Console.",
    403: (
        "This Google account cannot read that Search Console property. "
        "Check the property and the account's access."
    ),
    429: "Search Console quota is exhausted for now. EZDistro will retry automatically.",
}


class SearchConsoleClient:
    provider_name = "search_console"

    def __init__(
        self,
        *,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        timeout: float = 60.0,
        attempts: int = 3,
    ) -> None:
        if not client_id or not client_secret:
            raise PermanentError("Search Console OAuth client is not configured")
        if not refresh_token:
            raise PermanentError(
                "Search Console connection has no refresh token — connect it first"
            )
        self._client_id = client_id
        self._client_secret = client_secret
        self._refresh_token = refresh_token
        self.timeout = timeout
        self.attempts = max(1, attempts)
        self._token = ""
        self._token_expiry = 0.0
        self._token_lock = asyncio.Lock()
        self._http = httpx.AsyncClient(
            timeout=httpx.Timeout(timeout, connect=15.0),
            limits=httpx.Limits(max_connections=10, max_keepalive_connections=5),
        )

    async def _access_token(self) -> str:
        async with self._token_lock:
            if self._token and time.monotonic() < self._token_expiry:
                return self._token
            async with httpx.AsyncClient(timeout=httpx.Timeout(30.0)) as client:
                response = await client.post(
                    _TOKEN_URL,
                    data={
                        "client_id": self._client_id,
                        "client_secret": self._client_secret,
                        "refresh_token": self._refresh_token,
                        "grant_type": "refresh_token",
                    },
                    headers={"Accept": "application/json"},
                )
            if response.status_code in (400, 401):
                raise PermanentError(
                    "Search Console access was revoked or expired — reconnect Search Console.",
                    {"status": response.status_code},
                )
            if not response.is_success:
                raise TransientError(
                    f"Search Console token refresh failed with HTTP {response.status_code}",
                    {"status": response.status_code},
                )
            data = response.json()
            token = str(data.get("access_token") or "")
            if not token:
                raise PermanentError("Search Console token refresh returned no access_token")
            self._token = token
            expires_in = int(data.get("expires_in") or 3600)
            self._token_expiry = time.monotonic() + max(60, expires_in - 60)
            return token

    async def _request(self, method: str, path: str, *, json: dict[str, Any] | None = None) -> Any:
        from app.providers.http import with_retry

        async def call() -> Any:
            token = await self._access_token()
            response = await self._http.request(
                method,
                f"{_API_HOST}{path}",
                json=json,
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/json",
                    "Content-Type": "application/json",
                },
            )
            if not response.is_success:
                text = _HUMAN_ERRORS.get(
                    response.status_code, f"Search Console returned HTTP {response.status_code}"
                )
                details: dict[str, Any] = {"status": response.status_code}
                try:
                    body = response.json() or {}
                    details["google_message"] = (body.get("error") or {}).get(
                        "message"
                    ) or response.text[:300]
                except (ValueError, AttributeError):
                    details["google_message"] = response.text[:300]
                if response.status_code in (401, 403) or response.status_code == 400:
                    raise PermanentError(text, details)
                if response.status_code == 429 or response.status_code >= 500:
                    raise TransientError(text, details)
                raise PermanentError(text, details)
            return response.json() if response.content else {}

        return await with_retry(call, attempts=self.attempts, what="search_console")

    async def list_sites(self) -> list[dict[str, str]]:
        data = await self._request("GET", "/sites")
        return [
            {
                "siteUrl": str(entry.get("siteUrl") or ""),
                "permissionLevel": str(entry.get("permissionLevel") or ""),
            }
            for entry in data.get("siteEntry") or []
        ]

    async def search_analytics(
        self,
        site_url: str,
        *,
        start_date: str,
        end_date: str,
        dimensions: list[str],
        row_limit: int = MAX_ROW_LIMIT,
        start_row: int = 0,
    ) -> dict[str, Any]:
        path = f"/sites/{quote(site_url, safe='')}/searchAnalytics/query"
        return await self._request(
            "POST",
            path,
            json={
                "startDate": start_date,
                "endDate": end_date,
                "dimensions": dimensions,
                "rowLimit": min(MAX_ROW_LIMIT, max(1, int(row_limit))),
                "startRow": max(0, int(start_row)),
                "dataState": "final",
            },
        )

    async def ping(self) -> bool:
        await self.list_sites()
        return True

    async def aclose(self) -> None:
        await self._http.aclose()
