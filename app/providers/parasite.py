"""Parasite publishing adapters — table-driven, one per platform API.

An adapter is used only when a project has a connected account for the platform
and the chosen format is listed in the catalog's `auto_formats`. Everything
else stays a prepared draft. Adapters never invent content, accounts or URLs;
they publish exactly the rendered piece the workspace shows.

Ambiguity matters: if a request may have reached the platform but the response
was lost (read timeout, connection reset mid-body), the job marks the piece
`uncertain` instead of posting it again.
"""

from __future__ import annotations

import base64
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.providers.base import PermanentError, ProviderError, TransientError

LINKEDIN_VERSION = "202611"
_USER_AGENT = "EzDistroParasite/1.0"
_MARKDOWN_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")


class AmbiguousPublishError(ProviderError):
    """The platform may have accepted the post; never retry automatically."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, retryable=False, details=details)


class PublishAuthError(ProviderError):
    """The connection's credentials or token are no longer valid."""

    def __init__(self, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message, retryable=False, details=details)


@dataclass
class ParasitePost:
    title: str
    body: str
    url: str = ""
    tags: list[str] = field(default_factory=list)
    format: str = ""
    destination: str = ""


@dataclass
class ParasiteResult:
    external_id: str
    url: str
    status_code: int = 200


def _plain(text: str) -> str:
    """Markdown → platform text (anchors keep their URL in parentheses)."""
    return _MARKDOWN_LINK.sub(lambda m: f"{m.group(1)} ({m.group(2)})", str(text or "")).strip()


def _raise_for(response: httpx.Response, platform: str) -> None:
    if 200 <= response.status_code < 300:
        return
    detail = response.text[:300]
    if response.status_code in (401, 403):
        raise PublishAuthError(
            f"{platform} rejected the credentials (HTTP {response.status_code}) — reconnect the account."
        )
    if response.status_code == 429 or response.status_code >= 500:
        raise TransientError(f"{platform} returned HTTP {response.status_code}: {detail}")
    raise PermanentError(f"{platform} rejected the request (HTTP {response.status_code}): {detail}")


def _timeout(platform: str, exc: Exception) -> Exception:
    if isinstance(exc, httpx.ConnectError | httpx.ConnectTimeout):
        return TransientError(f"could not reach {platform}: {exc}")
    if isinstance(exc, httpx.TimeoutException | httpx.ReadError | httpx.RemoteProtocolError):
        return AmbiguousPublishError(
            f"{platform} did not confirm the request; it may have been accepted. "
            "Check the account before retrying."
        )
    if isinstance(exc, httpx.HTTPError):
        return TransientError(f"{platform} request failed: {exc}")
    return exc


def _tags(values: list[str] | None, *, max_tags: int = 4) -> list[str]:
    out: list[str] = []
    for value in values or []:
        clean = re.sub(r"[^a-z0-9]", "", str(value).lower())
        if clean and clean not in out:
            out.append(clean)
        if len(out) >= max_tags:
            break
    return out


# --------------------------------------------------------------------------- #
# LinkedIn (OAuth 2.0 — Posts API; native articles remain manual)
# --------------------------------------------------------------------------- #
async def _linkedin_publish(
    config: dict[str, Any], secrets: dict[str, Any], post: ParasitePost
) -> ParasiteResult:
    token = str(secrets.get("access_token") or "")
    author = str(config.get("account_urn") or "")
    if not token or not author:
        raise PermanentError("LinkedIn is not connected for this account")
    commentary = _plain(post.body)
    if not commentary:
        raise PermanentError("the LinkedIn post is empty")
    if len(commentary) > 3000:
        raise PermanentError(
            "LinkedIn feed posts allow 3000 characters — shorten the piece or use a manual article."
        )
    payload: dict[str, Any] = {
        "author": author,
        "commentary": commentary,
        "visibility": "PUBLIC",
        "distribution": {
            "feedDistribution": "MAIN_FEED",
            "targetEntities": [],
            "thirdPartyDistributionChannels": [],
        },
        "lifecycleState": "PUBLISHED",
        "isReshareDisabledByAuthor": False,
    }
    if post.url:
        payload["content"] = {
            "article": {
                "source": post.url,
                "title": (post.title or "")[:200],
                "description": _plain(post.body).split("\n")[0][:300],
            }
        }
    headers = {
        "Authorization": f"Bearer {token}",
        "LinkedIn-Version": LINKEDIN_VERSION,
        "X-Restli-Protocol-Version": "2.0.0",
        "Content-Type": "application/json",
    }
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                "https://api.linkedin.com/rest/posts", headers=headers, json=payload
            )
    except Exception as exc:
        raise _timeout("LinkedIn", exc) from exc
    _raise_for(response, "LinkedIn")
    post_id = response.headers.get("x-restli-id") or response.headers.get("X-Restli-Id") or ""
    if not post_id:
        raise AmbiguousPublishError(
            "LinkedIn accepted the request but returned no post id. Check the account "
            "before retrying."
        )
    return ParasiteResult(
        external_id=post_id,
        url=f"https://www.linkedin.com/feed/update/{post_id}",
        status_code=response.status_code,
    )


async def _linkedin_check(config: dict[str, Any], secrets: dict[str, Any]) -> dict[str, Any]:
    token = str(secrets.get("access_token") or "")
    if not token:
        return {"ok": False, "message": "No access token — reconnect the account."}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                "https://api.linkedin.com/v2/userinfo",
                headers={
                    "Authorization": f"Bearer {token}",
                    # An unsupported pinned version is the failure this catches.
                    "LinkedIn-Version": LINKEDIN_VERSION,
                },
            )
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"Could not reach LinkedIn: {exc}"}
    if response.status_code == 200:
        return {"ok": True, "message": "Connected"}
    return {"ok": False, "message": f"LinkedIn returned HTTP {response.status_code} — reconnect."}


# --------------------------------------------------------------------------- #
# DEV Community (API key)
# --------------------------------------------------------------------------- #
async def _devto_publish(
    config: dict[str, Any], secrets: dict[str, Any], post: ParasitePost
) -> ParasiteResult:
    key = str(secrets.get("api_key") or "")
    if not key:
        raise PermanentError("DEV Community is not connected")
    body: dict[str, Any] = {
        "article": {
            "title": post.title or "Untitled",
            "body_markdown": post.body,
            "published": True,
            "tags": _tags(post.tags),
            # DEV's enum: not_disclosed | no_ai | some_ai | fully_autonomous.
            # The copy is model-written and a human runs the campaign.
            "ai_disclosure_level": "some_ai",
        }
    }
    if post.url:
        body["article"]["canonical_url"] = post.url
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                "https://dev.to/api/articles",
                headers={"api-key": key, "Content-Type": "application/json"},
                json=body,
            )
    except Exception as exc:
        raise _timeout("DEV Community", exc) from exc
    _raise_for(response, "DEV Community")
    data = response.json() if response.content else {}
    url = str(data.get("url") or "")
    external = str(data.get("id") or "")
    if not url:
        raise AmbiguousPublishError(
            "DEV Community accepted the request but returned no URL. Check the account."
        )
    return ParasiteResult(external_id=external, url=url, status_code=response.status_code)


async def _devto_check(config: dict[str, Any], secrets: dict[str, Any]) -> dict[str, Any]:
    key = str(secrets.get("api_key") or "")
    if not key:
        return {"ok": False, "message": "No API key — add one."}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get("https://dev.to/api/users/me", headers={"api-key": key})
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"Could not reach DEV Community: {exc}"}
    if response.status_code == 200:
        return {"ok": True, "message": "Connected"}
    return {"ok": False, "message": f"DEV Community returned HTTP {response.status_code}"}


# --------------------------------------------------------------------------- #
# Hashnode (GraphQL API key)
# --------------------------------------------------------------------------- #
_HASHNODE_PUBLISH = """
mutation PublishPost($input: PublishPostInput!) {
  publishPost(input: $input) { post { id url } }
}
"""


async def _hashnode_publish(
    config: dict[str, Any], secrets: dict[str, Any], post: ParasitePost
) -> ParasiteResult:
    key = str(secrets.get("api_key") or "")
    publication = str(config.get("publication_id") or "")
    if not key or not publication:
        raise PermanentError("Hashnode needs an API key and a publication id")
    variables = {
        "input": {
            "title": post.title or "Untitled",
            "contentMarkdown": post.body,
            "publicationId": publication,
            **({"originalArticleURL": post.url} if post.url else {}),
        }
    }
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                "https://gql.hashnode.com",
                headers={"Authorization": key, "Content-Type": "application/json"},
                json={"query": _HASHNODE_PUBLISH, "variables": variables},
            )
    except Exception as exc:
        raise _timeout("Hashnode", exc) from exc
    _raise_for(response, "Hashnode")
    data = (response.json() or {}).get("data") or {}
    result = data.get("publishPost") or {}
    node = result.get("post") or {}
    if result.get("post") is None:
        errors = (response.json() or {}).get("errors") or []
        message = errors[0].get("message") if errors else "unknown error"
        raise PermanentError(f"Hashnode rejected the post: {message}")
    return ParasiteResult(
        external_id=str(node.get("id") or ""),
        url=str(node.get("url") or ""),
        status_code=response.status_code,
    )


async def _hashnode_check(config: dict[str, Any], secrets: dict[str, Any]) -> dict[str, Any]:
    key = str(secrets.get("api_key") or "")
    if not key:
        return {"ok": False, "message": "No API key — add one."}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.post(
                "https://gql.hashnode.com",
                headers={"Authorization": key, "Content-Type": "application/json"},
                json={"query": "{ me { username } }"},
            )
            if response.status_code != 200 or (response.json() or {}).get("errors"):
                return {"ok": False, "message": "Hashnode rejected the token"}
            # The write API is Pro-gated: `publication` returns FORBIDDEN on a
            # free plan. Probing it is the only non-destructive entitlement check.
            publication = str(config.get("publication_id") or "")
            if publication:
                probe = await client.post(
                    "https://gql.hashnode.com",
                    headers={"Authorization": key, "Content-Type": "application/json"},
                    json={
                        "query": "query ($id: ObjectId!) { publication(id: $id) { id } }",
                        "variables": {"id": publication},
                    },
                )
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"Could not reach Hashnode: {exc}"}
    if not publication:
        return {"ok": True, "message": "Token valid — add the publication id to publish"}
    if (
        probe.status_code == 200
        and not (probe.json() or {}).get("errors")
        and ((probe.json() or {}).get("data") or {}).get("publication")
    ):
        return {"ok": True, "message": "Connected"}
    errors = (probe.json() or {}).get("errors") or []
    message = str(errors[0].get("message") if errors else f"HTTP {probe.status_code}")
    return {
        "ok": False,
        "message": f"Hashnode publication is not writable: {message[:200]} (Pro is required)",
    }


# --------------------------------------------------------------------------- #
# X (OAuth 2.0 user token used as an API key)
# --------------------------------------------------------------------------- #
async def _x_publish(
    config: dict[str, Any], secrets: dict[str, Any], post: ParasitePost
) -> ParasiteResult:
    token = str(secrets.get("api_key") or secrets.get("access_token") or "")
    if not token:
        raise PermanentError("X is not connected")
    text = _plain(post.body)
    if len(text) > 280:
        raise PermanentError("X posts allow 280 characters — shorten the piece.")
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.post(
                "https://api.x.com/2/tweets",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
                json={"text": text},
            )
    except Exception as exc:
        raise _timeout("X", exc) from exc
    _raise_for(response, "X")
    data = (response.json() or {}).get("data") or {}
    tweet_id = str(data.get("id") or "")
    if not tweet_id:
        raise AmbiguousPublishError("X accepted the request but returned no post id.")
    return ParasiteResult(
        external_id=tweet_id,
        url=f"https://x.com/i/web/status/{tweet_id}",
        status_code=response.status_code,
    )


async def _x_check(config: dict[str, Any], secrets: dict[str, Any]) -> dict[str, Any]:
    token = str(secrets.get("api_key") or secrets.get("access_token") or "")
    if not token:
        return {"ok": False, "message": "No token — add one."}
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                "https://api.x.com/2/users/me",
                headers={"Authorization": f"Bearer {token}"},
            )
    except httpx.HTTPError as exc:
        return {"ok": False, "message": f"Could not reach X: {exc}"}
    if response.status_code == 200:
        return {"ok": True, "message": "Connected"}
    return {"ok": False, "message": f"X returned HTTP {response.status_code}"}


# --------------------------------------------------------------------------- #
# Reddit (script app: client id/secret + account; self-post)
# --------------------------------------------------------------------------- #
async def _reddit_token(config: dict[str, Any], secrets: dict[str, Any]) -> str:
    client_id = str(secrets.get("client_id") or config.get("client_id") or "")
    client_secret = str(secrets.get("client_secret") or "")
    username = str(secrets.get("username") or config.get("username") or "")
    password = str(secrets.get("password") or "")
    if not (client_id and client_secret and username and password):
        raise PermanentError(
            "Reddit needs a client id, client secret, username and password "
            "(script app with the 'submit' scope)."
        )
    auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode("ascii")
    async with httpx.AsyncClient(timeout=20.0) as client:
        response = await client.post(
            "https://www.reddit.com/api/v1/access_token",
            headers={"Authorization": f"Basic {auth}", "User-Agent": _USER_AGENT},
            data={"grant_type": "password", "username": username, "password": password},
        )
    _raise_for(response, "Reddit")
    token = str((response.json() or {}).get("access_token") or "")
    if not token:
        raise PermanentError("Reddit did not return an access token")
    return token


async def _reddit_publish(
    config: dict[str, Any], secrets: dict[str, Any], post: ParasitePost
) -> ParasiteResult:
    token = await _reddit_token(config, secrets)
    subreddit = str(config.get("subreddit") or post.destination or "").strip().removeprefix("r/")
    if not subreddit:
        raise PermanentError("Choose the subreddit for this Reddit account first")
    try:
        async with httpx.AsyncClient(timeout=45.0) as client:
            response = await client.post(
                "https://oauth.reddit.com/api/submit",
                headers={"Authorization": f"Bearer {token}", "User-Agent": _USER_AGENT},
                data={
                    "sr": subreddit,
                    "title": (post.title or "Untitled")[:300],
                    "kind": "self",
                    "text": post.body,
                    "api_type": "json",
                    "resubmit": "false",
                },
            )
    except Exception as exc:
        raise _timeout("Reddit", exc) from exc
    _raise_for(response, "Reddit")
    body = response.json() or {}
    data = ((body.get("json") or {}).get("data") or {}) if isinstance(body, dict) else {}
    url = str(data.get("url") or "")
    if not url:
        errors = (body.get("json") or {}).get("errors") or []
        message = errors[0][1] if errors else "unknown error"
        raise PermanentError(f"Reddit rejected the post: {message}")
    return ParasiteResult(external_id=str(data.get("id") or ""), url=url, status_code=200)


async def _reddit_check(config: dict[str, Any], secrets: dict[str, Any]) -> dict[str, Any]:
    try:
        await _reddit_token(config, secrets)
    except (PermanentError, TransientError, httpx.HTTPError) as exc:
        return {"ok": False, "message": str(exc)[:300]}
    return {"ok": True, "message": "Connected"}


# --------------------------------------------------------------------------- #
# Table
# --------------------------------------------------------------------------- #
PUBLISHERS: dict[str, tuple[Callable[..., Any], Callable[..., Any]]] = {
    "linkedin": (_linkedin_publish, _linkedin_check),
    "devto": (_devto_publish, _devto_check),
    "hashnode": (_hashnode_publish, _hashnode_check),
    "x": (_x_publish, _x_check),
    "reddit": (_reddit_publish, _reddit_check),
}

# Fields the connection form asks for, per platform (all optional unless set).
CONNECTION_FIELDS: dict[str, tuple[str, ...]] = {
    "linkedin": ("account_urn", "account_name"),
    "devto": ("account_name",),
    "hashnode": ("publication_id", "account_name"),
    "x": ("account_name",),
    "reddit": ("subreddit", "username"),
}


def adapter_for(platform_key: str) -> tuple[Callable[..., Any], Callable[..., Any]] | None:
    return PUBLISHERS.get(str(platform_key or "").strip())


async def publish(
    platform_key: str, config: dict[str, Any], secrets: dict[str, Any], post: ParasitePost
) -> ParasiteResult:
    adapter = adapter_for(platform_key)
    if adapter is None:
        raise PermanentError(
            f"{platform_key} has no automatic publishing adapter — keep this piece manual."
        )
    return await adapter[0](config, secrets, post)


async def check(
    platform_key: str, config: dict[str, Any], secrets: dict[str, Any]
) -> dict[str, Any]:
    adapter = adapter_for(platform_key)
    if adapter is None:
        return {"ok": False, "message": "This platform is manual-only."}
    return await adapter[1](config, secrets)
