"""Discovery lanes: configured seeds, Google News RSS, Tavily, and one EDGAR fetch."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import quote_plus

import feedparser
import httpx

from sports_deals.fetch import USER_AGENT
from sports_deals.settings import config_dir, prices, tavily_key


@dataclass
class Candidate:
    brand: str
    url: str
    lane: str
    query: str = ""


@dataclass
class DiscoveryLog:
    tavily_run: int = 0
    tavily_skipped: int = 0
    rss_reads: int = 0
    by_brand: dict = field(default_factory=dict)
    edgar: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def bump(self, brand: str, key: str, amount: int = 1) -> None:
        """bump for DiscoveryLog."""
        bucket = self.by_brand.setdefault(
            brand, {"tavily_run": 0, "tavily_skipped": 0, "rss_reads": 0}
        )
        bucket[key] = bucket.get(key, 0) + amount


def load_discovery() -> dict:
    """Load discovery."""
    return json.loads((config_dir() / "discovery.json").read_text())


def _search_templates(config: dict) -> list[dict]:
    """Tavily templates; legacy config key `brave` still loads."""
    return config.get("tavily") or config.get("brave") or []


def discover(
    refresh: bool, known_urls: list[dict], client: httpx.Client
) -> tuple[list[Candidate], DiscoveryLog]:
    """Discover the requested resource."""
    config = load_discovery()
    search_templates = _search_templates(config)
    log = DiscoveryLog()
    candidates: list[Candidate] = []
    if refresh:
        for item in known_urls:
            candidates.append(
                Candidate(
                    brand=item.get("brand") or "Nike, Inc.",
                    url=item["url"],
                    lane="refresh",
                )
            )
        candidates.extend(_rss(config["rss"], client, log, lookback_days=1))
        log.notes.append("Refresh skips Tavily backfill.")
        for template in search_templates:
            log.tavily_skipped += 1
            log.bump(template["brand"], "tavily_skipped")
    else:
        for seed in config["seeds"]:
            candidates.append(
                Candidate(
                    brand=seed["brand"],
                    url=seed["url"],
                    lane="seed",
                    query=seed.get("why", ""),
                )
            )
        candidates.extend(_rss(config["rss"], client, log, lookback_days=7))
        candidates.extend(_tavily(search_templates, client, log))
    candidates.extend(_edgar(client, log))
    return _dedupe(candidates), log


def _rss(
    templates: list[dict],
    client: httpx.Client,
    log: DiscoveryLog,
    *,
    lookback_days: int,
) -> list[Candidate]:
    """rss (internal)."""
    cutoff = datetime.now(UTC) - timedelta(days=lookback_days)
    found: list[Candidate] = []
    for template in templates:
        brand = template["brand"]
        query = template["query"]
        feed_url = (
            f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-US&gl=US&ceid=US:en"
        )
        try:
            response = client.get(
                feed_url,
                headers={"User-Agent": USER_AGENT},
                timeout=25,
                follow_redirects=True,
            )
            response.raise_for_status()
            parsed = feedparser.parse(response.text)
        except httpx.HTTPError as exc:
            log.notes.append(f"RSS failed for {brand}: {type(exc).__name__}")
            continue
        log.rss_reads += 1
        log.bump(brand, "rss_reads")
        for entry in parsed.entries or []:
            published = _entry_time(entry)
            if published and published < cutoff:
                continue
            link = getattr(entry, "link", "") or ""
            if link:
                found.append(Candidate(brand=brand, url=link, lane="rss", query=query))
    return found


def _entry_time(entry: object) -> datetime | None:
    """entry time (internal)."""
    parsed = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not parsed:
        return None
    return datetime(*parsed[:6], tzinfo=UTC)


def _tavily(templates: list[dict], client: httpx.Client, log: DiscoveryLog) -> list[Candidate]:
    """tavily (internal)."""
    key = tavily_key()
    per_brand = int(prices()["budget"]["tavily_queries_per_brand"])
    used: dict[str, int] = {}
    found: list[Candidate] = []
    if not key:
        for template in templates:
            log.tavily_skipped += 1
            log.bump(template["brand"], "tavily_skipped")
        log.notes.append("TAVILY_API_KEY is not set. Historical search queries were skipped.")
        return found
    for template in templates:
        brand = template["brand"]
        if used.get(brand, 0) >= per_brand:
            log.tavily_skipped += 1
            log.bump(brand, "tavily_skipped")
            continue
        body: dict = {
            "api_key": key,
            "query": template["query"],
            "search_depth": "basic",
            "max_results": 8,
            "topic": template.get("topic", "news"),
            "include_answer": False,
            "include_raw_content": False,
        }
        exclude = template.get("exclude_domains")
        if exclude:
            body["exclude_domains"] = exclude
        include = template.get("include_domains")
        if include:
            body["include_domains"] = include
        try:
            response = client.post(
                "https://api.tavily.com/search",
                headers={
                    "User-Agent": USER_AGENT,
                    "Content-Type": "application/json",
                },
                json=body,
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
        except httpx.HTTPError as exc:
            log.notes.append(f"Tavily failed for {brand}: {type(exc).__name__}")
            log.tavily_skipped += 1
            log.bump(brand, "tavily_skipped")
            continue
        used[brand] = used.get(brand, 0) + 1
        log.tavily_run += 1
        log.bump(brand, "tavily_run")
        for item in payload.get("results") or []:
            link = item.get("url")
            if link:
                found.append(
                    Candidate(brand=brand, url=link, lane="tavily", query=template["query"])
                )
    return found


def _edgar(client: httpx.Client, log: DiscoveryLog) -> list[Candidate]:
    """One free EDGAR fetch for Nike. The 10-K is evidence about coverage, not a kit-deal source we assume."""
    submissions = "https://data.sec.gov/submissions/CIK0000320187.json"
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    try:
        response = client.get(submissions, headers=headers, timeout=25)
        response.raise_for_status()
        payload = response.json()
    except httpx.HTTPError as exc:
        log.edgar = {"fetched": False, "error": type(exc).__name__}
        return []
    recent = payload.get("filings", {}).get("recent", {})
    forms = recent.get("form", [])
    accessions = recent.get("accessionNumber", [])
    documents = recent.get("primaryDocument", [])
    filing_url = ""
    for form, accession, document in zip(forms, accessions, documents):
        if form == "10-K":
            bare = accession.replace("-", "")
            filing_url = f"https://www.sec.gov/Archives/edgar/data/320187/{bare}/{document}"
            break
    log.edgar = {
        "fetched": True,
        "submissions_url": submissions,
        "filing_url": filing_url,
        "cik": "0000320187",
        "kit_deals_named": None,
    }
    if not filing_url:
        log.edgar["note"] = "No 10-K primary document was listed."
        return []
    return [Candidate(brand="Nike, Inc.", url=filing_url, lane="edgar", query="Nike 10-K")]


def inspect_edgar_text(text: str, log: DiscoveryLog) -> None:
    """Inspect edgar text."""
    folded = text.casefold()
    mentions_kit = any(token in folded for token in ("uniform", "jersey", "on-field apparel"))
    mentions_nfl = "nfl" in folded or "national football league" in folded
    log.edgar["kit_deals_named"] = bool(mentions_kit and mentions_nfl)
    log.edgar["mentions_sponsorship"] = "sponsor" in folded
    log.edgar["mentions_nfl"] = "nfl" in folded or "national football league" in folded
    log.edgar["note"] = (
        "The fetched 10-K text names kit or NFL apparel language."
        if log.edgar["kit_deals_named"]
        else "The fetched 10-K text does not name the kit deals. The demand-creation dollar figure is not a denominator."
    )


def _dedupe(candidates: list[Candidate]) -> list[Candidate]:
    """dedupe (internal)."""
    seen: set[str] = set()
    ordered: list[Candidate] = []
    for candidate in candidates:
        key = candidate.url.split("#")[0]
        if key in seen:
            continue
        seen.add(key)
        ordered.append(candidate)
    return ordered
