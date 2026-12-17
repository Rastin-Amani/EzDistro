"""Distribution domain: a maintained platform catalog + pure draft helpers.

A *distribution campaign* answers "what should I publish elsewhere, for whom,
and why is this link useful here?" — it is not a collection of generated posts.
The AI may only choose among the platforms below; the catalog carries the
honest constraints (link policy, submission requirements, account needs) so a
recommendation cannot pretend a community allows self-promotion when it does
not.

Facts first: the catalog is editorial research shipped in code, not a live
claim about any community. Anything that depends on current discussions or
current rules is marked provisional until a configured research source (SERP)
backs it up. Nothing here invents first-hand experience, statistics or URLs.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

LINK_PLACEHOLDER = "[[LINK]]"

BENEFITS = (
    "search_visibility",
    "referral_traffic",
    "audience_building",
    "editorial_link",
)
FITS = ("strong", "possible", "needs_research")
STATUSES = ("suggested", "preparing", "ready", "published", "dismissed")
DEPENDENCIES = ("none", "waiting_for_source", "needs_evidence", "needs_account")

BENEFIT_LABELS = {
    "search_visibility": "Search visibility",
    "referral_traffic": "Referral traffic",
    "audience_building": "Audience building",
    "editorial_link": "Editorial link opportunity",
}
FIT_LABELS = {
    "strong": "Strong fit",
    "possible": "Possible fit",
    "needs_research": "Needs research",
}


@dataclass(frozen=True)
class Platform:
    key: str
    name: str
    url: str
    description: str
    formats: tuple[str, ...]
    tags: tuple[str, ...]
    benefits: tuple[str, ...]
    link_policy: str
    requirements: str
    guidance_url: str = ""
    needs_specific_destination: bool = False
    requires_account: bool = True
    # How an account is connected (parasite publishing): oauth | api_key | manual.
    auth: str = "manual"
    # Formats a documented platform API can publish automatically. Empty means
    # every format for this platform stays a prepared, manually published draft.
    auto_formats: tuple[str, ...] = ()
    # Platform hard limit on the rendered body, where one exists (0 = unbounded).
    max_chars: int = 0
    notes: str = ""
    # Capability metadata: an honest expiry date and the checks a preflight
    # makes, instead of a "timeless" promise.
    api_version: str = ""
    api_sunset: str = ""  # ISO date; logged when within 90 days
    verified_at: str = ""
    preflight: str = ""  # adapter key used by the preflight job
    cost_per_post: float = 0.0
    cost_per_post_with_link: float = 0.0
    canonical_support: bool = False
    verification: str = "none"  # api | public_url | none
    rate_limit_per_hour: int = 0
    policy_note: str = ""
    # A link-bearing post or an automatic publish needs the account to opt in.
    link_opt_in: bool = False
    auto_opt_in: bool = False

    def as_candidate(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "name": self.name,
            "url": self.url,
            "description": self.description,
            "formats": list(self.formats),
            "benefits": list(self.benefits),
            "link_policy": self.link_policy,
            "requirements": self.requirements,
            "guidance_url": self.guidance_url,
            "needs_specific_destination": self.needs_specific_destination,
            "requires_account": self.requires_account,
            "auth": self.auth,
            "auto_formats": list(self.auto_formats),
            "max_chars": self.max_chars,
            "notes": self.notes,
            "api_version": self.api_version,
            "api_sunset": self.api_sunset,
            "verified_at": self.verified_at,
            "preflight": self.preflight,
            "cost_per_post": self.cost_per_post,
            "cost_per_post_with_link": self.cost_per_post_with_link,
            "canonical_support": self.canonical_support,
            "verification": self.verification,
            "rate_limit_per_hour": self.rate_limit_per_hour,
            "policy_note": self.policy_note,
            "link_opt_in": self.link_opt_in,
            "auto_opt_in": self.auto_opt_in,
        }


# A small catalog, on purpose. Every entry states where a link is acceptable
# and what the destination expects; host authority is never a reason to post.
PLATFORMS: tuple[Platform, ...] = (
    Platform(
        key="linkedin",
        name="LinkedIn",
        url="https://www.linkedin.com/",
        description="Professional network for practical analysis and industry perspective.",
        formats=("Short professional post", "LinkedIn article"),
        tags=("professional", "research", "founder"),
        benefits=("audience_building", "referral_traffic"),
        link_policy=(
            "External links are allowed in posts and articles, but a post that is only "
            "a link is usually treated as low value. Put the useful point in the post."
        ),
        requirements=(
            "A personal or company account. Original commentary performs better than a "
            "reposted article; do not claim first-hand results you cannot support."
        ),
        guidance_url="https://www.linkedin.com/help/linkedin/answer/a548457",
        auth="oauth",
        auto_formats=("Short professional post",),
        max_chars=3000,
        notes=(
            "Professional tone; the reader expects a point of view, not a summary. "
            "Image/video posts and native articles stay manual — only text and link-card "
            "posts use the Posts API."
        ),
        api_version="202611",
        api_sunset="2027-11-30",
        verified_at="2026-12-09",
        preflight="linkedin",
        verification="public_url",
        rate_limit_per_hour=20,
        policy_note="Posts API only; native articles stay manual.",
    ),
    Platform(
        key="devto",
        name="DEV Community",
        url="https://dev.to/",
        description="Developer publication for technical walkthroughs with real examples.",
        formats=("Technical tutorial", "Implementation write-up"),
        tags=("technical",),
        benefits=("referral_traffic", "search_visibility", "audience_building"),
        link_policy=(
            "Links are allowed, including to your own project, but the article must stand "
            "on its own. Pure promotion or link-only posts are removed."
        ),
        requirements=(
            "An account. Use the canonical URL setting when the same article is published "
            "on your own site so the two versions do not compete."
        ),
        guidance_url="https://dev.to/help",
        auth="api_key",
        auto_formats=("Technical tutorial", "Implementation write-up"),
        notes="Show code, setup and failure modes. Do not invent benchmark numbers.",
        api_version="v1",
        verified_at="2026-12-09",
        preflight="devto",
        canonical_support=True,
        verification="public_url",
        rate_limit_per_hour=10,
        policy_note="Set the canonical URL to the promoted original page.",
    ),
    Platform(
        key="x",
        name="X",
        url="https://x.com/",
        description="Short public post for timely observations and a direct link.",
        formats=("Short post", "Thread"),
        tags=("technical", "professional", "founder", "explainer"),
        benefits=("audience_building", "referral_traffic"),
        link_policy=(
            "Links are allowed and shortened by the platform. The post must still be "
            "useful on its own; link-only posts are ignored."
        ),
        requirements="A connected X account with posting permission.",
        guidance_url="https://developer.x.com/en/docs/x-api",
        auth="api_key",
        auto_formats=("Short post",),
        max_chars=280,
        notes="Automatic posting supports single posts, not long threads.",
        verified_at="2026-12-09",
        preflight="x",
        cost_per_post=0.01,
        cost_per_post_with_link=0.20,
        verification="public_url",
        rate_limit_per_hour=60,
        link_opt_in=True,
        policy_note="Metered API; a post with a URL costs more and needs explicit opt-in.",
    ),
    Platform(
        key="hashnode",
        name="Hashnode",
        url="https://hashnode.com/",
        description="Developer blogging community that supports canonical URLs.",
        formats=("Technical article", "Tutorial"),
        tags=("technical",),
        benefits=("referral_traffic", "search_visibility"),
        link_policy=(
            "Links are allowed in the body. Set the canonical URL to the original article "
            "when republishing."
        ),
        requirements="An account and a blog. Technical depth is expected.",
        guidance_url="https://hashnode.com/",
        auth="api_key",
        auto_formats=("Technical article", "Tutorial"),
        verified_at="2026-12-09",
        preflight="hashnode",
        canonical_support=True,
        verification="public_url",
        rate_limit_per_hour=10,
        policy_note="Write API is Pro-gated; preflight fails on 401/402 and disables the account.",
    ),
    Platform(
        key="medium",
        name="Medium",
        url="https://medium.com/",
        description="Broad publication for explanatory or opinion-led articles.",
        formats=("Self-contained article", "Response to a publication"),
        tags=("professional", "research", "explainer"),
        benefits=("audience_building", "search_visibility"),
        link_policy=(
            "Links are allowed. Republishing the same article without a canonical URL can "
            "create duplicate content; prefer a distinct angle or set the canonical."
        ),
        requirements="An account. Publications may have their own submission rules.",
        guidance_url="https://help.medium.com/hc/en-us/articles/360018834594",
        notes="A distinct angle is required; a shortened copy of the original adds little.",
    ),
    Platform(
        key="reddit",
        name="Reddit",
        url="https://www.reddit.com/",
        description=(
            "A specific community and discussion — never 'Reddit' in general. Rules differ "
            "per subreddit and often forbid self-promotion."
        ),
        formats=("Answer to an existing discussion", "Community post where rules allow"),
        tags=("technical", "professional", "research", "founder", "explainer"),
        benefits=("referral_traffic", "audience_building"),
        link_policy=(
            "Read the target subreddit's current rules before posting. Many communities "
            "remove self-promotion or require a minimum account age and karma. When links "
            "are not allowed, answer fully without one."
        ),
        requirements=(
            "A specific subreddit and an existing discussion, plus an account that meets "
            "that community's age/karma rules. Name the community, not just the platform."
        ),
        guidance_url="https://www.reddit.com/wiki/reddiquette/",
        needs_specific_destination=True,
        auth="api_key",
        auto_formats=("Community post where rules allow",),
        max_chars=40000,
        notes="The recommendation must name the subreddit and the thread's relevance.",
        verified_at="2026-12-09",
        preflight="reddit",
        verification="public_url",
        rate_limit_per_hour=5,
        auto_opt_in=True,
        policy_note=(
            "Per-subreddit rules; automated posting is a ban risk, so auto-publish "
            "needs an explicit opt-in on the account."
        ),
    ),
    Platform(
        key="hackernews",
        name="Hacker News",
        url="https://news.ycombinator.com/",
        description="Technical and entrepreneurial discussion with strict self-promotion norms.",
        formats=("Show HN", "Comment in a relevant discussion"),
        tags=("technical", "founder", "research"),
        benefits=("referral_traffic", "audience_building"),
        link_policy=(
            "Submitting your own work is allowed but must be disclosed in context. Link "
            "drops and marketing copy are rejected by the community."
        ),
        requirements=(
            "An account. Show HN needs something people can try or inspect; comments should "
            "add technical substance."
        ),
        guidance_url="https://news.ycombinator.com/newsguidelines.html",
        notes="Only useful when there is a real tool, data or engineering finding to show.",
    ),
    Platform(
        key="indiehackers",
        name="Indie Hackers",
        url="https://www.indiehackers.com/",
        description="Founder community for honest build and business lessons.",
        formats=("Founder discussion", "Milestone or lesson post"),
        tags=("founder", "professional"),
        benefits=("audience_building", "referral_traffic"),
        link_policy=(
            "Links are allowed when they support the story. Promotional posts without a "
            "real lesson are ignored or removed."
        ),
        requirements=(
            "An account. First-person claims must be true and specific; never invent "
            "revenue, customer counts or growth."
        ),
        guidance_url="https://www.indiehackers.com/",
        notes="The source material must contain a real lesson, not a generic how-to.",
    ),
    Platform(
        key="quora",
        name="Quora",
        url="https://www.quora.com/",
        description="Answer an existing question where the source genuinely helps.",
        formats=("Answer to an existing question",),
        tags=("explainer", "professional", "consumer"),
        benefits=("referral_traffic", "audience_building"),
        link_policy=(
            "Link only when it adds detail, evidence or a template the answer cannot carry. "
            "Answers that exist to host a link are downvoted or collapsed."
        ),
        requirements=(
            "A specific existing question and an account. Quote enough of the answer to be "
            "useful without the link."
        ),
        guidance_url="https://www.quora.com/",
        needs_specific_destination=True,
    ),
    Platform(
        key="stackoverflow",
        name="Stack Overflow",
        url="https://stackoverflow.com/",
        description="Answer a specific programming question with a minimal, correct solution.",
        formats=("Answer to an existing question",),
        tags=("technical",),
        benefits=("referral_traffic", "audience_building"),
        link_policy=(
            "Links are tolerated only as supporting references. An answer whose substance "
            "is a link to your site is removed as spam."
        ),
        requirements=(
            "A specific on-topic question and an account. The answer must solve the problem "
            "in the answer itself, with code where appropriate."
        ),
        guidance_url="https://stackoverflow.com/help/promotion",
        needs_specific_destination=True,
    ),
    Platform(
        key="editorial",
        name="Relevant industry publication",
        url="",
        description=(
            "An editorial pitch to a publication that covers this subject — a contributed "
            "article or a pointer to original findings."
        ),
        formats=("Editorial pitch", "Contributed article"),
        tags=("professional", "research", "technical", "explainer"),
        benefits=("editorial_link", "audience_building"),
        link_policy=(
            "Editors decide whether a link is included; never promise or assume one. The "
            "pitch must offer original material, not a rewritten post."
        ),
        requirements=(
            "Identify a real publication and its pitch guidelines. A byline and an original "
            "angle are normally required."
        ),
        guidance_url="",
        needs_specific_destination=True,
    ),
)

PLATFORM_BY_KEY: dict[str, Platform] = {platform.key: platform for platform in PLATFORMS}

# Source → platform affinity. Deterministic, so the same article gets the same
# candidate set even when the LLM is unavailable.
_TAG_PLATFORMS: dict[str, tuple[str, ...]] = {
    "technical": ("devto", "hashnode", "stackoverflow", "hackernews", "reddit"),
    "professional": ("linkedin", "medium", "reddit", "editorial", "indiehackers"),
    "research": ("editorial", "linkedin", "medium", "reddit", "hackernews"),
    "founder": ("indiehackers", "hackernews", "reddit", "linkedin"),
    "explainer": ("medium", "quora", "reddit", "linkedin", "editorial"),
    "consumer": ("quora", "medium", "reddit"),
}

_TAG_PATTERNS: dict[str, re.Pattern[str]] = {
    "technical": re.compile(
        r"\b(api|code|coding|developer|development|tutorial|how[- ]to|implement|implementation|"
        r"python|javascript|typescript|react|django|fastapi|sql|docker|kubernetes|wordpress|"
        r"automation|seo|engineering|architecture|debug|deploy|database)\b",
        re.IGNORECASE,
    ),
    "professional": re.compile(
        r"\b(b2b|business|strategy|marketing|sales|saas|product|management|leadership|"
        r"growth|pricing|crm|customer|client|agency|team|workflow)\b",
        re.IGNORECASE,
    ),
    "research": re.compile(
        r"\b(research|study|survey|data|analysis|report|benchmark|statistics|findings)\b",
        re.IGNORECASE,
    ),
    "founder": re.compile(
        r"\b(founder|startup|indie|bootstrapp|solopreneur|launch|revenue|milestone)\b",
        re.IGNORECASE,
    ),
    "explainer": re.compile(
        r"\b(guide|explain|why|what is|introduction|overview|opinion|compare|comparison)\b",
        re.IGNORECASE,
    ),
}


def detect_source_tags(*, title: str = "", keyword: str = "", content: str = "") -> list[str]:
    """Tags that describe the source material. Order is stable."""
    text = f"{title}\n{keyword}\n{content[:4000]}"
    tags = [tag for tag, pattern in _TAG_PATTERNS.items() if pattern.search(text)]
    return tags or ["explainer"]


def candidates_for_source(
    *, title: str = "", keyword: str = "", content: str = "", limit: int = 9
) -> list[dict[str, Any]]:
    """Ordered catalog candidates for a piece of content.

    Never invents a subreddit, question or publication: entries that need a
    specific destination are returned as a platform to research, not a made-up
    thread. The LLM chooses from this list; it cannot add a platform.
    """
    tags = detect_source_tags(title=title, keyword=keyword, content=content)
    ranked: list[str] = []
    for tag in tags:
        for key in _TAG_PLATFORMS.get(tag, ()):
            if key not in ranked:
                ranked.append(key)
    for entry in PLATFORMS:
        if entry.key not in ranked and any(tag in tags for tag in entry.tags):
            ranked.append(entry.key)
    # Always offer an editorial pitch as an option: it is the truthful route for
    # original material that no open community accepts.
    if "editorial" not in ranked:
        ranked.append("editorial")
    out: list[dict[str, Any]] = []
    for key in ranked[:limit]:
        candidate = PLATFORM_BY_KEY.get(key)
        if candidate:
            out.append(candidate.as_candidate())
    return out


def normalize_url(value: Any) -> str:
    """Return a safe http(s) URL or ''. Never accepts javascript:/data: URLs."""
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = urlparse(text)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return ""
    return text


def destination_key(*, platform_key: str, destination_name: str, destination_url: str) -> str:
    """Stable identity for dedupe: platform + named destination (or host)."""
    name = " ".join(str(destination_name or "").strip().lower().split())
    if not name:
        host = urlparse(normalize_url(destination_url)).netloc.lower()
        name = host.removeprefix("www.")
    return f"{platform_key}:{name or 'default'}"


def fingerprint(
    *,
    project: str,
    source_article: str = "",
    source_topic: str = "",
    platform_key: str,
    destination_name: str = "",
    destination_url: str = "",
) -> str:
    source = source_article or source_topic or "project"
    key = destination_key(
        platform_key=platform_key,
        destination_name=destination_name,
        destination_url=destination_url,
    )
    raw = f"{project}|{source}|{key}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()  # noqa: S324 - dedupe key, not security


def render_draft_text(body: str, link: dict[str, Any] | None) -> str:
    """Substitute the link token for display/copy.

    An unresolved link renders as plain anchor text (the planned fallback), so
    a future URL is never written into publish-ready copy. A resolved link
    renders as a Markdown link at the exact place the writer chose.
    """
    text = str(body or "")
    link = link or {}
    anchor = str(link.get("anchor") or "").strip()
    url = normalize_url(link.get("url") or "")
    replacement = f"[{anchor}]({url})" if link.get("include") and url and anchor else anchor
    if LINK_PLACEHOLDER in text:
        text = text.replace(LINK_PLACEHOLDER, replacement)
    return text.strip()


def link_snippet(link: dict[str, Any] | None) -> str:
    """A copyable Markdown link, or '' when no link belongs in the contribution."""
    link = link or {}
    if not link.get("include"):
        return ""
    anchor = str(link.get("anchor") or "").strip()
    url = normalize_url(link.get("url") or "")
    if not anchor:
        return ""
    return f"[{anchor}]({url})" if url else anchor


def platform_for(key: str) -> Platform | None:
    return PLATFORM_BY_KEY.get(str(key or "").strip())


def capability_warnings(today: dt.date | None = None, *, days: int = 90) -> list[str]:
    """Platform API versions that are close to their sunset date."""
    now = today or dt.date.today()
    warnings: list[str] = []
    for platform in PLATFORMS:
        if not platform.api_sunset:
            continue
        try:
            sunset = dt.date.fromisoformat(platform.api_sunset)
        except ValueError:
            continue
        if sunset <= now + dt.timedelta(days=days):
            warnings.append(
                f"{platform.name} API {platform.api_version or '?'} sunsets "
                f"{platform.api_sunset} — bump the version before then."
            )
    return warnings


def post_cost(platform: Platform, *, has_link: bool) -> float:
    """The amount a post costs, from the catalog; 0 means no known per-post fee."""
    if has_link and platform.cost_per_post_with_link:
        return float(platform.cost_per_post_with_link)
    return float(platform.cost_per_post or 0.0)


def tagged_url(url: str, *, platform_key: str, campaign: str) -> str:
    """Append parasite UTM parameters; keeps existing query values."""
    safe = normalize_url(url)
    if not safe:
        return ""
    parts = urlparse(safe)
    query = parse_qs(parts.query, keep_blank_values=True)
    query["utm_source"] = [platform_key or "parasite"]
    query["utm_medium"] = ["parasite"]
    if campaign:
        query["utm_campaign"] = [campaign]
    return urlunparse(parts._replace(query=urlencode(query, doseq=True)))


def source_summary(
    *,
    title: str,
    keyword: str,
    content: str,
    url: str,
    published: bool,
    max_chars: int = 7000,
) -> dict[str, Any]:
    """Compact, honest source material for a prompt (no HTML tags)."""
    from app.domain.chunker import strip_html

    plain = strip_html(content or "")
    plain = re.sub(r"\s+", " ", plain).strip()
    return {
        "title": title or "",
        "keyword": keyword or "",
        "url": url or "",
        "published": bool(published),
        "summary": plain[:max_chars],
        "truncated": len(plain) > max_chars,
    }
