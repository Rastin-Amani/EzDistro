"""JSON bridge between the Svelte UI and the existing HTML route handlers.

The FastAPI routes stay the single source of truth for authorization, data
loading and mutations.  The Svelte app calls ``/api/ui/page`` to receive the
context of a page route as JSON, and ``/api/ui/action`` to submit a form to an
existing mutation route.  Responses (toasts, redirects, cookies, HTMX events,
partial template contexts) are translated to a small JSON envelope.

This keeps the server-rendered templates and their direct-route tests intact
while the browser uses only the Svelte shell.
"""

from __future__ import annotations

import dataclasses
import inspect
import json
import re
import urllib.parse
from collections.abc import Mapping
from datetime import date, datetime
from typing import Any, get_args, get_origin

from fastapi import APIRouter, Request
from fastapi import params as fastapi_params
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.requests import Request as StarletteRequest
from starlette.routing import Mount

from app.api.deps import is_hx_request
from app.middleware import PUBLIC_PATHS
from app.utils import error_response

router = APIRouter(prefix="/api/ui")

_SENSITIVE_KEYS = {
    "secretenc",
    "secretsenc",
    "password",
    "token",
    "accesstoken",
    "refreshtoken",
    "clientsecret",
    "developertoken",
    "apikey",
    "codeverifier",
    "verifier",
}

# HTML page routes rendered by the Svelte shell.  Everything else (exports,
# OAuth callbacks, key.txt downloads, redirect entry points) stays native.
PAGE_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"^/$",
        r"^/login$",
        r"^/signup$",
        r"^/dashboard$",
        r"^/projects$",
        r"^/projects/[^/]+$",
        r"^/projects/[^/]+/topics$",
        r"^/projects/[^/]+/tabs/[^/]+$",
        r"^/projects/[^/]+/research/[^/]+$",
        r"^/projects/[^/]+/distribution/[^/]+$",
        r"^/projects/[^/]+/distribution/[^/]+/opportunities/[^/]+$",
        r"^/projects/[^/]+/articles/[^/]+$",
        r"^/projects/[^/]+/articles/[^/]+/workspace$",
        r"^/projects/[^/]+/articles/[^/]+/review$",
        r"^/jobs$",
        r"^/failed$",
        r"^/jobs/[^/]+$",
        r"^/schedules$",
        r"^/workers$",
        r"^/logs$",
        r"^/billing$",
        r"^/billing/checkout/return$",
        r"^/billing/invoices/[^/]+$",
    )
)


PARTIAL_PATTERNS = tuple(
    re.compile(pattern)
    for pattern in (
        r"^/dashboard/partial/stats$",
        r"^/projects/[^/]+/status-toggle$",
        r"^/projects/[^/]+/topics/import$",
        r"^/projects/[^/]+/settings/landing-page/status$",
        r"^/projects/[^/]+/integrations/[^/]+/models$",
        r"^/projects/[^/]+/ai-models/[^/]+/models$",
        r"^/projects/[^/]+/prompts/compare$",
        r"^/projects/[^/]+/research/[^/]+/status$",
        r"^/projects/[^/]+/research/[^/]+/tab/[^/]+$",
        r"^/projects/[^/]+/research/[^/]+/keywords/[^/]+$",
        r"^/projects/[^/]+/links/fixes/[^/]+$",
        r"^/projects/[^/]+/opportunities/[^/]+/diff$",
        r"^/projects/[^/]+/articles/[^/]+/outline$",
        r"^/projects/[^/]+/articles/[^/]+/sections/[^/]+/status$",
        r"^/jobs/[^/]+/events$",
    )
)


def is_spa_page_path(path: str) -> bool:
    return any(pattern.match(path) for pattern in PAGE_PATTERNS)


def is_ui_data_path(path: str) -> bool:
    return is_spa_page_path(path) or any(pattern.match(path) for pattern in PARTIAL_PATTERNS)


def _walk_routes(routes: list[Any]) -> Any:
    from fastapi.routing import APIRoute

    for route in routes:
        if isinstance(route, APIRoute):
            yield route
        elif isinstance(route, Mount):
            continue
        else:
            inner = getattr(route, "routes", None)
            if not isinstance(inner, list):
                original = getattr(route, "original_router", None)
                inner = getattr(original, "routes", None) if original is not None else None
            if isinstance(inner, list):
                yield from _walk_routes(inner)


def _match_route(
    app: Any, method: str, path: str
) -> tuple[Any, dict[str, str]] | tuple[None, dict]:
    for route in _walk_routes(app.routes):
        methods = getattr(route, "methods", None) or set()
        if method not in methods:
            continue
        match = route.path_regex.match(path)
        if match:
            params = {
                key: urllib.parse.unquote(value)
                for key, value in match.groupdict().items()
                if value is not None
            }
            return route, params
    return None, {}


def _is_sensitive(key: object) -> bool:
    return str(key).lower().replace("_", "") in _SENSITIVE_KEYS


def _clean(value: Any, depth: int = 0) -> Any:
    if depth > 14:
        return None
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    if isinstance(value, (Request, Response, StarletteUploadFile)):
        return None
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if _is_sensitive(key):
                continue
            result[str(key)] = _clean(item, depth + 1)
        return result
    if isinstance(value, (list, tuple, set)):
        return [_clean(item, depth + 1) for item in value]
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _clean(dataclasses.asdict(value), depth + 1)
    if hasattr(value, "model_dump"):
        try:
            return _clean(value.model_dump(), depth + 1)
        except Exception:
            pass
    if hasattr(value, "dict"):
        try:
            return _clean(value.dict(), depth + 1)
        except Exception:
            pass
    return str(value)


def _copy_cookies(source: Response, target: Response) -> None:
    for cookie in source.headers.getlist("set-cookie"):
        target.headers.append("set-cookie", cookie)


def _json_response(payload: dict[str, Any], source: Response | None = None) -> JSONResponse:
    response = JSONResponse(payload)
    response.headers["Cache-Control"] = "no-store"
    if source is not None:
        _copy_cookies(source, response)
    return response


def _parse_events(response: Response) -> dict[str, Any]:
    events: dict[str, Any] = {}
    for header in ("HX-Trigger", "HX-Trigger-After-Swap"):
        raw = response.headers.get(header)
        if not raw:
            continue
        try:
            parsed = json.loads(raw)
        except (ValueError, TypeError):
            continue
        if isinstance(parsed, dict):
            events.update(parsed)
        elif isinstance(parsed, str):
            events[parsed] = True
    return events


def _serialize_response(response: Any) -> dict[str, Any]:
    """Translate a FastAPI response from an existing route into a JSON envelope."""
    # Jinja TemplateResponse (full page or partial fragment)
    if hasattr(response, "context") and hasattr(response, "template"):
        from app.config import settings

        name = getattr(response.template, "name", "") or ""
        raw_context = response.context if isinstance(response.context, Mapping) else {}
        context = _clean({k: v for k, v in raw_context.items() if k != "request"})
        if isinstance(context, dict):
            context.setdefault("pb_url", settings.pb_url)
        return {
            "kind": "template",
            "template": name,
            "status": getattr(response, "status_code", 200),
            "context": context,
        }
    # Login HTMLResponse annotates its own context for the bridge.
    ui_context = getattr(response, "ui_context", None)
    if ui_context is not None:
        return {
            "kind": "template",
            "template": "auth/login.html",
            "status": getattr(response, "status_code", 200),
            "context": _clean(ui_context),
        }
    location = response.headers.get("location")
    status_code = getattr(response, "status_code", 200)
    if location and 300 <= status_code < 400:
        return {
            "kind": "redirect",
            "location": location,
            "status": status_code,
        }
    events = _parse_events(response)
    hx_redirect = response.headers.get("HX-Redirect")
    hx_location_raw = response.headers.get("HX-Location")
    hx_location: str | None = None
    if hx_location_raw:
        try:
            parsed_location = json.loads(hx_location_raw)
            hx_location = (
                str(parsed_location.get("path") or "")
                if isinstance(parsed_location, dict)
                else str(parsed_location)
            )
        except (ValueError, TypeError):
            hx_location = hx_location_raw
    if events or hx_redirect or hx_location or response.headers.get("HX-Refresh"):
        return {
            "kind": "events",
            "status": status_code,
            "events": events,
            "redirect": hx_redirect,
            "location": hx_location,
            "refresh": bool(response.headers.get("HX-Refresh")),
        }
    body = getattr(response, "body", b"") or b""
    content_type = response.headers.get("content-type", "")
    if "json" in content_type:
        try:
            data = json.loads(body or b"null")
        except (ValueError, TypeError):
            data = None
        return {"kind": "json", "status": status_code, "data": _clean(data)}
    if body:
        return {
            "kind": "html",
            "status": status_code,
            "html": body.decode("utf-8", errors="replace"),
        }
    return {"kind": "empty", "status": status_code}


def _make_request(
    original: Request,
    method: str,
    path: str,
    query_string: str,
    body: bytes = b"",
) -> StarletteRequest:
    scope = dict(original.scope)
    scope["type"] = "http"
    scope["method"] = method
    scope["path"] = path
    scope["raw_path"] = urllib.parse.quote(path, safe="/%").encode("ascii")
    scope["query_string"] = query_string.encode("latin-1")
    scope["state"] = dict(original.scope.get("state") or {})
    headers = [
        (key, value)
        for key, value in original.scope.get("headers", [])
        if key.lower() not in (b"hx-request", b"content-length", b"content-type")
    ]
    if method not in ("GET", "HEAD"):
        headers.append((b"hx-request", b"true"))
        content_type = original.headers.get("content-type")
        if content_type and body:
            headers.append((b"content-type", content_type.encode("latin-1")))
            headers.append((b"content-length", str(len(body)).encode("ascii")))
    scope["headers"] = headers
    sent = {"done": False}

    async def receive() -> dict[str, Any]:
        if not sent["done"]:
            sent["done"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        return {"type": "http.disconnect"}

    return StarletteRequest(scope, receive)


def _cast(value: Any, annotation: Any) -> Any:
    if annotation in (inspect.Parameter.empty, Any, str, "str"):
        return value
    if annotation is bool or annotation == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"1", "true", "t", "yes", "on"}
    if annotation is int or annotation == "int":
        if isinstance(value, int):
            return value
        try:
            return int(str(value))
        except (ValueError, TypeError) as exc:
            raise ValueError("invalid integer") from exc
    if annotation is float or annotation == "float":
        if isinstance(value, float):
            return value
        try:
            return float(str(value))
        except (ValueError, TypeError) as exc:
            raise ValueError("invalid number") from exc
    return value


def _default_value(param: inspect.Parameter) -> tuple[Any, bool]:
    """Return (default, is_required) for a FastAPI parameter."""
    from pydantic_core import PydanticUndefined

    default = param.default
    if default is inspect.Parameter.empty:
        return None, True
    if hasattr(default, "default") and (
        isinstance(default, (fastapi_params.Param, fastapi_params.Body))
        or type(default).__module__.startswith(("fastapi", "pydantic"))
    ):
        value = default.default
        if value is Ellipsis or value is PydanticUndefined:
            return None, True
        return (list(value) if isinstance(value, list) else value), False
    if isinstance(default, list):
        return list(default), False
    return default, False


def _is_param(default: Any, cls: type) -> bool:
    return isinstance(default, fastapi_params.Param) and isinstance(default, cls)


def _bind_and_call(
    route: Any,
    request: StarletteRequest,
    path_params: dict[str, Any],
    query_params: Any,
    form_values: dict[str, list[Any]] | None,
    *,
    method: str,
) -> Any:
    signature = inspect.signature(route.endpoint)
    kwargs: dict[str, Any] = {}
    missing: list[str] = []
    invalid: list[str] = []
    for name, param in signature.parameters.items():
        if name == "request" or param.annotation is Request:
            continue
        annotation = param.annotation
        is_path = name in path_params
        if is_path:
            try:
                kwargs[name] = _cast(path_params[name], annotation)
            except ValueError:
                invalid.append(name)
            continue
        default, required = _default_value(param)
        origin = get_origin(annotation)
        is_list = origin is list or annotation is list
        if method in ("GET", "HEAD"):
            raw_list = query_params.getlist(name) if hasattr(query_params, "getlist") else None
            if raw_list:
                raw_items: list[Any] = list(raw_list)
            elif name in query_params:
                raw_items = [query_params.get(name)]
            else:
                raw_items = []
        else:
            assert form_values is not None
            raw_items = list(form_values.get(name, []))
        if not raw_items:
            if required:
                missing.append(name)
            else:
                kwargs[name] = default
            continue
        if is_list:
            try:
                if raw_items and isinstance(raw_items[0], StarletteUploadFile):
                    kwargs[name] = raw_items
                else:
                    inner = get_args(annotation)[0] if get_args(annotation) else str
                    kwargs[name] = [_cast(item, inner) for item in raw_items]
            except ValueError:
                invalid.append(name)
            continue
        raw = raw_items[-1]
        if isinstance(raw, StarletteUploadFile):
            kwargs[name] = raw
            continue
        try:
            kwargs[name] = _cast(raw, annotation)
        except ValueError:
            invalid.append(name)
    if missing or invalid:
        message = "Please check the form fields."
        if missing:
            message = f"Missing required fields: {', '.join(missing)}."
        elif invalid:
            message = f"Invalid value for: {', '.join(invalid)}."
        return error_response(message)
    if inspect.iscoroutinefunction(route.endpoint):
        return route.endpoint(request, **kwargs)
    return route.endpoint, kwargs


async def _invoke(
    route: Any,
    request: StarletteRequest,
    path_params: dict[str, Any],
    query_params: Any,
    form_values: dict[str, list[Any]] | None,
    method: str,
) -> Any:
    bound = _bind_and_call(route, request, path_params, query_params, form_values, method=method)
    if isinstance(bound, tuple) and len(bound) == 2 and callable(bound[0]):
        return await run_in_threadpool(bound[0], request, **bound[1])
    if inspect.isawaitable(bound):
        return await bound
    return bound


def _target_is_public(path: str) -> bool:
    if path == "/" or path == "/logout":
        return True
    return any(path.startswith(public) for public in PUBLIC_PATHS)


def _gate(request: Request, target_path: str, method: str) -> tuple[Response | None, str]:
    if target_path.startswith("/api/") and not target_path.startswith("/api/webhooks"):
        return _json_response({"kind": "error", "message": "Not available"}), method
    if target_path == "/api/webhooks":  # pragma: no cover - defensive
        return _json_response({"kind": "error", "message": "Not available"}), method
    if not _target_is_public(target_path) or method not in ("GET", "HEAD"):
        user = getattr(request.state, "user", None)
        if target_path == "/logout":
            user = user or {"id": ""}
        if not user:
            disabled = bool(getattr(request.state, "auth_disabled", False))
            location = "/login?error=disabled" if disabled else "/login"
            payload = {"kind": "redirect", "location": location, "status": 303}
            response = _json_response(payload)
            if disabled:
                response.delete_cookie("pb_auth")
            return response, method
    return None, method


@router.get("/page")
async def page(request: Request, path: str = "/"):
    """Return the data context of an existing GET page route as JSON."""
    target_path, _, query_string = path.partition("?")
    if not target_path.startswith("/"):
        target_path = "/" + target_path
    if target_path.startswith("/api/ui"):
        return _json_response({"kind": "error", "message": "Not available"})
    if not is_ui_data_path(target_path):
        return _json_response({"kind": "not_found"})
    gated, _ = _gate(request, target_path, "GET")
    if gated is not None:
        return gated
    route, path_params = _match_route(request.app, "GET", target_path)
    if route is None:
        return _json_response({"kind": "not_found"})
    synthetic = _make_request(request, "GET", target_path, query_string)
    response = await _invoke(route, synthetic, path_params, synthetic.query_params, None, "GET")
    if response is None:
        return _json_response({"kind": "empty", "status": 204})
    return _json_response(_serialize_response(response), response)


@router.post("/action")
async def action(request: Request):
    """Submit a form (multipart or JSON) to an existing POST mutation route."""
    if not is_hx_request(request) and request.headers.get("x-ez-ui") != "1":
        return _json_response({"kind": "error", "message": "Bad request"}, None)
    raw_body = await request.body()
    content_type = request.headers.get("content-type", "")
    form_values: dict[str, list[Any]] = {}
    target_path = ""
    target_method = "POST"
    if "application/json" in content_type:
        try:
            payload = json.loads(raw_body or b"{}")
        except (ValueError, TypeError):
            payload = {}
        if not isinstance(payload, dict):
            payload = {}
        target_path = str(payload.pop("_path", "") or "")
        target_method = str(payload.pop("_method", "POST") or "POST").upper()
        for key, value in payload.items():
            if isinstance(value, list):
                form_values[str(key)] = value
            else:
                form_values[str(key)] = [value]
    else:
        form = await request.form()
        target_path = str(form.get("_path") or "")
        target_method = str(form.get("_method") or "POST").upper()
        for key, value in form.multi_items():
            if key in ("_path", "_method"):
                continue
            form_values.setdefault(key, []).append(value)
    path, _, query_string = target_path.partition("?")
    if not path.startswith("/"):
        path = "/" + path
    gated, _ = _gate(request, path, target_method)
    if gated is not None:
        return gated
    route, path_params = _match_route(request.app, target_method, path)
    if route is None:
        return _json_response({"kind": "error", "message": "Not found", "status": 404})
    synthetic = _make_request(request, target_method, path, query_string, body=raw_body)
    response = await _invoke(
        route, synthetic, path_params, synthetic.query_params, form_values, target_method
    )
    if response is None:
        return _json_response({"kind": "empty", "status": 200})
    return _json_response(_serialize_response(response), response)
