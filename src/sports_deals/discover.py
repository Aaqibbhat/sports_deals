"""Discovery lanes: seeds, merged RSS/Tavily queries, keyword templates, and one EDGAR fetch."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from urllib.parse import quote_plus, urlparse, urlunparse

import feedparser
import httpx

from sports_deals.fetch import USER_AGENT
from sports_deals.keywords import merge_search_templates
from sports_deals.registry import Registry, load_registry
from sports_deals.settings import config_dir, tavily_key, tavily_queries_per_brand
from sports_deals.textutil import canonicalize_url

_SOCIAL_EXCLUDES = (
    "twitter.com",
    "x.com",
    "reddit.com",
    "instagram.com",
    "facebook.com",
)


@dataclass
class Candidate:
    """One URL to fetch, with brand, discovery lane, and optional search metadata."""

    brand: str
    url: str
    lane: str
    query: str = ""
    tavily_score: float | None = None


@dataclass
class DiscoveryLog:
    """Counters and notes written into coverage for a single pipeline run."""

    tavily_run: int = 0
    tavily_skipped: int = 0
    rss_reads: int = 0
    by_brand: dict = field(default_factory=dict)
    edgar: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)

    def bump(self, brand: str, key: str, amount: int = 1) -> None:
        """Increment a per-brand discovery counter (for example ``tavily_run``)."""
        bucket = self.by_brand.setdefault(
            brand, {"tavily_run": 0, "tavily_skipped": 0, "rss_reads": 0}
        )
        bucket[key] = bucket.get(key, 0) + amount


def load_discovery() -> dict:
    """Load ``config/discovery.json`` (seeds, RSS/Tavily templates, checklist)."""
    return json.loads((config_dir() / "discovery.json").read_text())


def _search_templates(config: dict) -> list[dict]:
    """Tavily templates; legacy config key `brave` still loads."""
    return config.get("tavily") or config.get("brave") or []


def _log_template_mix(log: DiscoveryLog, rss: list[dict], tavily: list[dict]) -> None:
    """Record how manual discovery.json queries complement keyword-generated ones."""
    gen_rss = sum(1 for row in rss if row.get("keyword_group"))
    gen_tav = sum(1 for row in tavily if row.get("keyword_group"))
    log.notes.append(
        f"Search templates after merge: {len(rss)} RSS ({gen_rss} from keywords.toml), "
        f"{len(tavily)} Tavily ({gen_tav} from keywords.toml). Manual entries run first; "
        "duplicates by brand+query are dropped."
    )


def _in_scope(brand: str, selected: set[str] | None) -> bool:
    """Return whether this legal name belongs on the current run."""
    return selected is None or brand in selected


def _edgar_in_scope(registry: Registry, selected: set[str] | None) -> bool:
    """Nike's 10-K is fetched only when Nike is part of the run."""
    for brand in registry.brands:
        if brand.brand_id == "brand_nike" or brand.legal_name == "Nike, Inc.":
            return _in_scope(brand.legal_name, selected)
    return False


def discover(
    refresh: bool,
    known_urls: list[dict],
    client: httpx.Client,
    registry: Registry | None = None,
    brands: list[str] | None = None,
) -> tuple[list[Candidate], DiscoveryLog]:
    """Build URL candidates for backfill or refresh, merging keyword-generated search templates.

    ``brands`` limits seeds, RSS, Tavily, and EDGAR to those legal names. A new-brand
    backfill uses that filter so the other companies are not searched again.
    """
    config = load_discovery()
    reg = registry or load_registry()
    selected = set(brands) if brands else None
    rss_templates = [
        row
        for row in merge_search_templates(config.get("rss") or [], reg, config)
        if _in_scope(row.get("brand") or "", selected)
    ]
    search_templates = [
        row
        for row in merge_search_templates(_search_templates(config), reg, config)
        if _in_scope(row.get("brand") or "", selected)
    ]
    log = DiscoveryLog()
    _log_template_mix(log, rss_templates, search_templates)
    if selected:
        log.notes.append("Discovery limited to: " + ", ".join(sorted(selected)) + ".")
    candidates: list[Candidate] = []
    if refresh:
        for item in known_urls:
            brand = item.get("brand") or ""
            if not brand or not _in_scope(brand, selected):
                continue
            candidates.append(
                Candidate(
                    brand=brand,
                    url=item["url"],
                    lane="refresh",
                )
            )
        candidates.extend(_rss(rss_templates, client, log, lookback_days=1))
        log.notes.append("Refresh skips Tavily backfill.")
        for template in search_templates:
            log.tavily_skipped += 1
            log.bump(template["brand"], "tavily_skipped")
    else:
        for seed in config["seeds"]:
            if not _in_scope(seed.get("brand") or "", selected):
                continue
            candidates.append(
                Candidate(
                    brand=seed["brand"],
                    url=seed["url"],
                    lane="seed",
                    query=seed.get("why", ""),
                )
            )
        candidates.extend(_rss(rss_templates, client, log, lookback_days=7))
        candidates.extend(_tavily(search_templates, config, log))
    if _edgar_in_scope(reg, selected):
        candidates.extend(_edgar(client, log))
    elif selected:
        log.notes.append("EDGAR skipped because Nike is not in this run.")
    return _dedupe(candidates), log


def _rss(
    templates: list[dict],
    client: httpx.Client,
    log: DiscoveryLog,
    *,
    lookback_days: int,
) -> list[Candidate]:
    """Query Google News RSS for each template and return recent article URLs."""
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
    """Parse a feed entry's published or updated time as UTC."""
    parsed = getattr(entry, "published_parsed", None) or getattr(entry, "updated_parsed", None)
    if not parsed:
        return None
    return datetime(*parsed[:6], tzinfo=UTC)


def _tavily_defaults(config: dict) -> dict:
    """Return ``tavily_defaults`` from discovery config, or an empty dict."""
    return config.get("tavily_defaults") or {}


def _tavily(templates: list[dict], config: dict, log: DiscoveryLog) -> list[Candidate]:
    """Historical web search via the Tavily SDK (advanced depth, richer ranking)."""
    key = tavily_key()
    defaults = _tavily_defaults(config)
    per_brand = tavily_queries_per_brand()
    used: dict[str, int] = {}
    found: list[Candidate] = []
    if not key:
        for template in templates:
            log.tavily_skipped += 1
            log.bump(template["brand"], "tavily_skipped")
        log.notes.append("TAVILY_API_KEY is not set. Historical search queries were skipped.")
        return found
    try:
        from tavily import TavilyClient
    except ImportError:
        log.notes.append("tavily package is not installed. Historical search was skipped.")
        for template in templates:
            log.tavily_skipped += 1
            log.bump(template["brand"], "tavily_skipped")
        return found

    client = TavilyClient(api_key=key)
    for template in templates:
        brand = template["brand"]
        if used.get(brand, 0) >= per_brand:
            log.tavily_skipped += 1
            log.bump(brand, "tavily_skipped")
            continue
        depth = template.get("search_depth", defaults.get("search_depth", "advanced"))
        max_results = int(template.get("max_results", defaults.get("max_results", 8)))
        include_raw = bool(
            template.get("include_raw_content", defaults.get("include_raw_content", False))
        )
        exclude = list(template.get("exclude_domains") or defaults.get("exclude_domains") or [])
        exclude = list(dict.fromkeys([*exclude, *_SOCIAL_EXCLUDES]))
        kwargs: dict = {
            "query": template["query"],
            "search_depth": depth,
            "max_results": max_results,
            "topic": template.get("topic", "news"),
            "include_answer": False,
            "include_raw_content": include_raw,
            "exclude_domains": exclude,
        }
        include = template.get("include_domains")
        if include:
            kwargs["include_domains"] = include
        try:
            payload = client.search(**kwargs)
        except Exception as exc:  # pylint: disable=broad-exception-caught
            log.notes.append(f"Tavily failed for {brand}: {type(exc).__name__}")
            log.tavily_skipped += 1
            log.bump(brand, "tavily_skipped")
            continue
        used[brand] = used.get(brand, 0) + 1
        log.tavily_run += 1
        log.bump(brand, "tavily_run")
        if depth == "advanced":
            log.bump(brand, "tavily_advanced", 1)
        for item in payload.get("results") or []:
            link = item.get("url")
            if link:
                score = item.get("score")
                found.append(
                    Candidate(
                        brand=brand,
                        url=link,
                        lane="tavily",
                        query=template["query"],
                        tavily_score=float(score) if score is not None else None,
                    )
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
    """Set ``discovery.edgar`` flags for kit/NFL/sponsor language in the 10-K body."""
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


def _dedupe_key(url: str) -> str:
    """Normalize host (drop www) and tracking params so discovery does not fetch twice."""
    canonical = canonicalize_url(url.split("#")[0])
    parsed = urlparse(canonical)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    return urlunparse((parsed.scheme, host, parsed.path or "/", "", parsed.query, ""))


def _dedupe(candidates: list[Candidate]) -> list[Candidate]:
    """One fetch per canonical URL; keep the highest Tavily score when duplicates differ."""
    best: dict[str, Candidate] = {}
    order: list[str] = []
    for candidate in candidates:
        key = _dedupe_key(candidate.url)
        if key not in best:
            best[key] = candidate
            order.append(key)
            continue
        prev = best[key]
        prev_score = prev.tavily_score or -1.0
        new_score = candidate.tavily_score or -1.0
        if new_score > prev_score:
            best[key] = candidate
    return [best[key] for key in order]
