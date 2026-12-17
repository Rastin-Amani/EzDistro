"""Serve the built Svelte shell for browser page routes."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import HTMLResponse, Response

from app.api.ui import is_spa_page_path
from app.config import settings

_INDEX_PATH = Path(__file__).resolve().parent / "static" / "ui" / "index.html"

_FALLBACK = """<!doctype html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover" />
  <title>Sign in to EzDistro</title>
  <!--EZ_BOOT-->
</head>
<body>
  <div id="app"></div>
  <noscript>EzDistro requires JavaScript.</noscript>
</body>
</html>
"""

_INDEX_CACHE: tuple[float, str] = (0.0, "")


def _index_html() -> str:
    global _INDEX_CACHE
    try:
        mtime = _INDEX_PATH.stat().st_mtime
    except OSError:
        return _FALLBACK
    if _INDEX_CACHE[0] != mtime:
        try:
            _INDEX_CACHE = (mtime, _INDEX_PATH.read_text(encoding="utf-8"))
        except OSError:
            return _FALLBACK
    return _INDEX_CACHE[1]


def _boot_user(request: Request) -> dict[str, Any] | None:
    user = getattr(request.state, "user", None)
    if not user:
        return None
    getter = (
        user.get
        if isinstance(user, dict)
        else lambda key, default=None: getattr(user, key, default)
    )
    return {
        "id": getter("id", ""),
        "email": getter("email", ""),
        "role": getter("role", "member"),
        "name": getter("displayName", "") or getter("name", "") or "",
    }


def _boot_script(request: Request) -> str:
    boot = {
        "user": _boot_user(request),
        "appName": settings.app_name,
        "appVersion": settings.app_version,
        "umami": {
            "enabled": settings.umami_enabled,
            "scriptUrl": settings.umami_script_url,
            "websiteId": settings.umami_website_id,
        },
    }
    payload = json.dumps(boot).replace("<", "\\u003c").replace(">", "\\u003e")
    return f"<script>window.__EZ_BOOT__={payload};</script>"


def render_spa(request: Request) -> Response:
    html = _index_html()
    boot = _boot_script(request)
    if "<!--EZ_BOOT-->" in html:
        html = html.replace("<!--EZ_BOOT-->", boot)
    else:
        html = html.replace("</head>", boot + "</head>", 1)
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


class SpaMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        accepts_html = "text/html" in request.headers.get("accept", "")
        if (
            accepts_html
            and request.method in ("GET", "HEAD")
            and is_spa_page_path(request.url.path)
        ):
            return render_spa(request)
        return await call_next(request)
