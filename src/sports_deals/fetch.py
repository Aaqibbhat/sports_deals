"""Fetch pages with httpx and trafilatura. A browser is not the default."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

import httpx
import trafilatura

from sports_deals.settings import policy
from sports_deals.textutil import content_hash, squash

USER_AGENT = "sports-deals/0.1 (research; contact=sports-deals@localhost)"


@dataclass
class FetchResult:
    """Outcome of one HTTP fetch and text extraction."""

    url: str
    final_url: str
    status_code: int
    fetch_status: str
    text: str
    title: str
    content_hash: str
    etag: str
    last_modified: str
    raw_html: str = ""
    error: str = ""
    rendered: bool = False
    headers: dict = field(default_factory=dict)


def fetch_url(
    url: str,
    client: httpx.Client,
    previous: dict | None = None,
    timeout: float | None = None,
) -> FetchResult:
    """GET a URL, extract main text, and map HTTP or extract failures to fetch_status."""
    timeout = timeout or float(policy()["run"]["fetch_timeout_seconds"])
    headers = {"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
    if previous:
        if previous.get("etag"):
            headers["If-None-Match"] = previous["etag"]
        if previous.get("last_modified"):
            headers["If-Modified-Since"] = previous["last_modified"]
    try:
        response = client.get(url, headers=headers, timeout=timeout, follow_redirects=True)
    except httpx.HTTPError as exc:
        return FetchResult(
            url=url,
            final_url=url,
            status_code=0,
            fetch_status="unreadable",
            text="",
            title="",
            content_hash="",
            etag="",
            last_modified="",
            error=type(exc).__name__,
        )
    etag = response.headers.get("etag", "")
    last_modified = response.headers.get("last-modified", "")
    if response.status_code == 304:
        return FetchResult(
            url=url,
            final_url=str(response.url),
            status_code=304,
            fetch_status="not_modified",
            text="",
            title="",
            content_hash=(previous or {}).get("content_hash", ""),
            etag=etag or (previous or {}).get("etag", ""),
            last_modified=last_modified or (previous or {}).get("last_modified", ""),
        )
    if response.status_code in {401, 403, 429, 451}:
        return FetchResult(
            url=url,
            final_url=str(response.url),
            status_code=response.status_code,
            fetch_status="blocked",
            text="",
            title="",
            content_hash="",
            etag=etag,
            last_modified=last_modified,
        )
    if response.status_code >= 400:
        return FetchResult(
            url=url,
            final_url=str(response.url),
            status_code=response.status_code,
            fetch_status="unreadable",
            text="",
            title="",
            content_hash="",
            etag=etag,
            last_modified=last_modified,
            error=f"http {response.status_code}",
        )
    html = response.text
    lowered = html.casefold()
    if _blocked_body(lowered):
        status = "paywalled" if _paywalled(lowered) else "blocked"
        return FetchResult(
            url=url,
            final_url=str(response.url),
            status_code=response.status_code,
            fetch_status=status,
            text="",
            title="",
            content_hash=content_hash(html[:2000]),
            etag=etag,
            last_modified=last_modified,
            raw_html=html[:5000],
        )
    extracted = trafilatura.extract(html, include_comments=False, include_tables=True) or ""
    title = _title(html)
    text = squash(title + "\n" + extracted) if title else squash(extracted)
    if len(text) < int(policy()["run"]["min_text_chars"]):
        return FetchResult(
            url=url,
            final_url=str(response.url),
            status_code=response.status_code,
            fetch_status="empty_shell",
            text=text,
            title=title,
            content_hash=content_hash(text or html[:2000]),
            etag=etag,
            last_modified=last_modified,
            raw_html=html[:20000],
        )
    if _paywalled(lowered) and len(text) < 800:
        return FetchResult(
            url=url,
            final_url=str(response.url),
            status_code=response.status_code,
            fetch_status="paywalled",
            text=text,
            title=title,
            content_hash=content_hash(text),
            etag=etag,
            last_modified=last_modified,
        )
    return FetchResult(
        url=url,
        final_url=str(response.url),
        status_code=response.status_code,
        fetch_status="ok",
        text=text,
        title=title,
        content_hash=content_hash(text),
        etag=etag,
        last_modified=last_modified,
    )


def maybe_render(result: FetchResult, rendered_so_far: int) -> FetchResult:
    """Crawl4AI may render at most five empty shells per run. It is not the default."""
    cap = int(policy()["run"]["crawl4ai_max_pages"])
    if result.fetch_status != "empty_shell" or rendered_so_far >= cap:
        return result
    try:
        from crawl4ai import AsyncWebCrawler  # type: ignore
    except ImportError:
        return result
    import asyncio

    async def _run() -> str:
        """Render the page with Crawl4AI and return extracted text."""
        async with AsyncWebCrawler() as crawler:
            crawled = await crawler.arun(url=result.final_url)
            return getattr(crawled, "markdown", "") or getattr(crawled, "cleaned_html", "") or ""

    try:
        rendered = asyncio.run(_run())
    except (ImportError, OSError, RuntimeError, TypeError, ValueError):
        return result
    text = squash(rendered)
    if len(text) < int(policy()["run"]["min_text_chars"]):
        return result
    result.text = text
    result.fetch_status = "ok"
    result.content_hash = content_hash(text)
    result.rendered = True
    return result


def polite_wait(domain: str, last_hit: dict[str, float]) -> None:
    """Sleep so consecutive hits to the same registrable domain respect the policy delay."""
    delay = float(policy()["run"]["per_domain_delay_seconds"])
    previous = last_hit.get(domain, 0.0)
    remaining = delay - (time.monotonic() - previous)
    if remaining > 0:
        time.sleep(remaining)
    last_hit[domain] = time.monotonic()


def _blocked_body(lowered: str) -> bool:
    """A challenge page is blocked. The word captcha inside a normal article is not."""
    if "cf-browser-verification" in lowered or "just a moment..." in lowered:
        return True
    head = lowered[:1200]
    return "access denied" in head and "sponsor" not in head


def _paywalled(lowered: str) -> bool:
    """Return whether the HTML looks like a paywall or login wall."""
    markers = (
        "subscribe to read",
        "subscribers only",
        "sign in to continue reading",
        "this article is for subscribers",
    )
    return any(marker in lowered for marker in markers)


def _title(html: str) -> str:
    """Extract the HTML title, or an empty string."""
    start = html.lower().find("<title>")
    end = html.lower().find("</title>")
    if start == -1 or end == -1:
        return ""
    return squash(html[start + 7 : end])
