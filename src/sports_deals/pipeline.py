"""One command runs discovery, fetch, extraction, gates, and publication."""

from __future__ import annotations

import sys
import threading
import traceback
from datetime import UTC, datetime
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser

import httpx

from sports_deals.cluster import finalize
from sports_deals.discover import DiscoveryLog, discover, inspect_edgar_text
from sports_deals.extract import llm_proposals, proposals_from_text
from sports_deals.fetch import USER_AGENT, fetch_url, maybe_render, polite_wait
from sports_deals.gates import apply_gates
from sports_deals.ledger import (
    append_jsonl,
    latest_by_id,
    load_watermarks,
    read_jsonl,
    save_watermarks,
)
from sports_deals.publish import write_brand_exports, write_handin
from sports_deals.registry import Registry, load_registry
from sports_deals.reports import write_reports
from sports_deals.settings import max_pages, prices, snapshot_dir
from sports_deals.textutil import canonicalize_url, digest, fold, registrable_domain

_CANCEL = False
_RUN_LOCK = threading.Lock()


def try_begin_run() -> bool:
    """One pipeline at a time, shared by the API and the refresh cron."""
    return _RUN_LOCK.acquire(blocking=False)


def end_run() -> None:
    """Release the pipeline lock after a run finishes or fails."""
    _RUN_LOCK.release()


def request_cancel() -> None:
    """Ask the in-flight pipeline to stop at the next candidate."""
    global _CANCEL
    _CANCEL = True


def clear_cancel() -> None:
    """Reset the cancel flag at the start of a new run."""
    global _CANCEL
    _CANCEL = False


def ingest_text(url: str, text: str, registry=None, brand: str | None = None) -> list[dict]:
    """Gate proposals from text that is already in memory. Used by tests and by the fetch loop."""
    registry = registry or load_registry()
    proposals = proposals_from_text(text, url, registry)
    claims = []
    for proposal in proposals:
        if brand and proposal["brand"] != brand:
            continue
        claims.append(apply_gates(proposal, text, registry))
    return claims


def run_pipeline(
    refresh: bool = False,
    brands: list[str] | None = None,
    fail_brand: str | None = None,
    show_progress: bool | None = None,
) -> dict:
    """Run discovery, fetch, gates, and publish. Failed brands do not advance watermarks."""
    clear_cancel()
    registry = load_registry()
    selected = set(brands or [brand.legal_name for brand in registry.brands])
    started = _now()
    run_id = "run_" + digest(started, "refresh" if refresh else "backfill")
    watermarks = load_watermarks()
    known = latest_by_id(read_jsonl("sources.jsonl"), "canonical_url")
    known_by_url: dict[str, dict] = {}
    for row in known:
        known_by_url[row["canonical_url"]] = row
        if row.get("url"):
            known_by_url[canonicalize_url(row["url"])] = row
    meter = {
        "input_tokens": 0,
        "output_tokens": 0,
        "pages_sent_to_model": 0,
        "pages_fetched": 0,
        "pages_skipped_hash": 0,
        "llm_skipped": 0,
    }
    pages: dict[str, dict] = {
        brand: {"fetched": 0, "unreadable": 0, "robots": 0, "skipped_hash": 0} for brand in selected
    }
    new_claims: list[dict] = []
    new_sources: list[dict] = []
    errors: dict[str, str] = {}
    rendered = 0
    robots_cache: dict[str, RobotFileParser | None] = {}
    last_hit: dict[str, float] = {}
    seen_final: set[str] = set()
    existing_ids = {row["claim_id"] for row in latest_by_id(read_jsonl("claims.jsonl"), "claim_id")}
    progress = show_progress if show_progress is not None else sys.stderr.isatty()

    with httpx.Client(headers={"User-Agent": USER_AGENT}) as client:
        candidates, discovery = discover(
            refresh=refresh,
            known_urls=[
                {
                    "brand": row.get("brand") or _brand_for_url(row.get("url") or "", registry),
                    "url": row["url"],
                }
                for row in known
            ],
            client=client,
            registry=registry,
            brands=list(selected) if brands else None,
        )
        candidates = [item for item in candidates if item.brand in selected]
        cap = max_pages()
        fetched_pages = 0
        if progress:
            kind = "refresh" if refresh else "backfill"
            cap_label = "no page cap" if cap is None else f"page cap {cap}"
            print(
                f"Pipeline ({kind}): {len(candidates)} URL(s) queued ({cap_label}).",
                file=sys.stderr,
            )
        url_iter: object = candidates
        progress_bar = None
        if progress:
            from tqdm import tqdm

            progress_bar = tqdm(
                candidates,
                desc="Fetch",
                unit="url",
                file=sys.stderr,
                dynamic_ncols=True,
            )
            url_iter = progress_bar
        for candidate in url_iter:
            if _CANCEL:
                break
            if cap is not None and fetched_pages >= cap and candidate.lane not in {"seed", "edgar"}:
                if f"Stopped at the page cap ({cap})." not in discovery.notes:
                    discovery.notes.append(f"Stopped at the page cap ({cap}).")
                continue
            if fail_brand and candidate.brand == fail_brand:
                errors[candidate.brand] = "forced failure before watermark advance"
                continue
            try:
                claim_batch, source, rendered, skipped = _handle_candidate(
                    candidate,
                    client,
                    registry,
                    known_by_url,
                    robots_cache,
                    last_hit,
                    seen_final,
                    meter,
                    discovery,
                    rendered,
                    existing_ids,
                )
            except Exception as exc:  # pylint: disable=broad-exception-caught
                errors[candidate.brand] = f"{type(exc).__name__}: {exc}"
                traceback.print_exc()
                continue
            fetched_pages += 0 if skipped else 1
            pages[candidate.brand]["fetched"] += 0 if skipped else 1
            if skipped:
                pages[candidate.brand]["skipped_hash"] += 1
            if source and source["fetch_status"] in {
                "blocked",
                "paywalled",
                "empty_shell",
                "unreadable",
            }:
                pages[candidate.brand]["unreadable"] += 1
            if source and source["fetch_status"] == "robots_disallowed":
                pages[candidate.brand]["robots"] += 1
            if source:
                new_sources.append(source)
            new_claims.extend(claim_batch)
            if progress_bar is not None:
                progress_bar.set_postfix_str(
                    f"{candidate.lane} | {candidate.brand[:20]}",
                    refresh=True,
                )
        if progress_bar is not None:
            progress_bar.close()

    run_deduped: dict[str, dict] = {}
    for claim in new_claims:
        cid = claim["claim_id"]
        if cid in existing_ids or cid in run_deduped:
            continue
        run_deduped[cid] = claim
    fresh = list(run_deduped.values())
    append_jsonl("claims.jsonl", fresh)
    append_jsonl("sources.jsonl", new_sources)
    claims = latest_by_id(read_jsonl("claims.jsonl"), "claim_id")
    claims = [
        claim
        for claim in claims
        if claim["brand"] in {brand.legal_name for brand in registry.brands}
    ]
    if progress:
        print("Clustering, exports, and database sync…", file=sys.stderr)
    finalize(claims, registry)
    write_handin(claims)
    write_brand_exports(claims, registry)
    cost, cost_by_brand, cost_by_step = _cost(discovery, meter, pages)
    finished = _now()
    for brand in selected:
        if brand in errors or _CANCEL:
            continue
        watermarks[brand] = {
            "watermark": finished[:10],
            "last_success": finished,
            "last_error": "",
        }
    for brand, message in errors.items():
        current = watermarks.get(brand, {})
        current["last_error"] = message
        watermarks[brand] = current
    save_watermarks(watermarks)
    run = {
        "run_id": run_id,
        "kind": "refresh" if refresh else "backfill",
        "status": "cancelled" if _CANCEL else ("failed" if errors else "succeeded"),
        "started_at": started,
        "finished_at": finished,
        "errors": errors,
        "discovery": {
            "tavily_run": discovery.tavily_run,
            "tavily_skipped": discovery.tavily_skipped,
            "rss_reads": discovery.rss_reads,
            "by_brand": discovery.by_brand,
            "edgar": discovery.edgar,
            "notes": discovery.notes,
        },
        "pages": pages,
        "cost": cost,
        "cost_by_brand": cost_by_brand,
        "cost_by_step": cost_by_step,
        "claims": len(claims),
        "verified": sum(1 for claim in claims if claim["status"] == "verified"),
    }
    append_jsonl(
        "runs.jsonl",
        [
            {
                key: value
                for key, value in run.items()
                if key not in {"cost_by_brand", "cost_by_step"}
            }
        ],
    )
    write_reports(claims, run)
    from sports_deals.store import sync_run

    sync_run(claims, new_sources, run, registry)
    return run


def _handle_candidate(
    candidate,
    client,
    registry,
    known_by_url,
    robots_cache,
    last_hit,
    seen_final,
    meter,
    discovery: DiscoveryLog,
    rendered: int,
    existing_ids: set[str],
):
    """Fetch one candidate, extract proposals, and return gated claims plus a source row."""
    url = candidate.url
    if not _robots_allowed(url, client, robots_cache):
        source = _source(candidate, url, "robots_disallowed", "", "", "", 0)
        return (
            [_unreadable(candidate.brand, url, "robots_disallowed")],
            source,
            rendered,
            False,
        )
    domain = registrable_domain(url)
    polite_wait(domain, last_hit)
    previous = known_by_url.get(canonicalize_url(url))
    result = fetch_url(url, client, previous=previous)
    if result.fetch_status == "empty_shell":
        before = rendered
        result = maybe_render(result, rendered)
        if result.rendered:
            rendered = before + 1
    final = canonicalize_url(result.final_url or url)
    if final in seen_final and result.fetch_status == "ok":
        return [], None, rendered, True
    seen_final.add(final)
    if result.fetch_status == "not_modified":
        meter["pages_skipped_hash"] += 1
        return (
            [],
            _source(
                candidate,
                final,
                "not_modified",
                result.content_hash,
                result.etag,
                result.last_modified,
                304,
            ),
            rendered,
            True,
        )
    if result.fetch_status != "ok":
        meter["pages_fetched"] += 1
        _save_snapshot(result.content_hash, result.text or result.error)
        return (
            [_unreadable(candidate.brand, final, result.fetch_status)],
            _source(
                candidate,
                final,
                result.fetch_status,
                result.content_hash,
                result.etag,
                result.last_modified,
                result.status_code,
            ),
            rendered,
            False,
        )
    meter["pages_fetched"] += 1
    if previous and previous.get("content_hash") == result.content_hash:
        meter["pages_skipped_hash"] += 1
        return (
            [],
            _source(
                candidate,
                final,
                "unchanged",
                result.content_hash,
                result.etag,
                result.last_modified,
                result.status_code,
            ),
            rendered,
            True,
        )
    _save_snapshot(result.content_hash, result.text)
    if candidate.lane == "edgar":
        inspect_edgar_text(result.text, discovery)
    proposals = proposals_from_text(result.text, final, registry)
    try:
        proposals.extend(llm_proposals(result.text, final, registry, meter))
    except Exception as exc:  # pylint: disable=broad-exception-caught
        discovery.notes.append(f"Model proposal failed: {type(exc).__name__}")
    claims = []
    seen = set()
    for proposal in proposals:
        claim = apply_gates(proposal, result.text, registry)
        claim["observed_at"] = _now()
        claim["document_version"] = int((previous or {}).get("document_version") or 1) + (
            1 if previous else 0
        )
        cid = claim["claim_id"]
        if cid in seen or cid in existing_ids:
            continue
        seen.add(cid)
        if getattr(candidate, "tavily_score", None) is not None:
            claim["tavily_score"] = candidate.tavily_score
        claims.append(claim)
    source = _source(
        candidate,
        final,
        "ok",
        result.content_hash,
        result.etag,
        result.last_modified,
        result.status_code,
    )
    source["document_version"] = int((previous or {}).get("document_version") or 0) + 1
    return claims, source, rendered, False


def _robots_allowed(url: str, client: httpx.Client, cache: dict) -> bool:
    """Return whether robots.txt allows this user agent to fetch the URL."""
    parsed = urlparse(url)
    origin = f"{parsed.scheme}://{parsed.netloc}"
    if origin not in cache:
        parser = RobotFileParser()
        robots_url = origin + "/robots.txt"
        try:
            response = client.get(
                robots_url,
                timeout=10,
                follow_redirects=True,
                headers={"User-Agent": USER_AGENT},
            )
            if response.status_code >= 400:
                cache[origin] = None
            else:
                parser.parse(response.text.splitlines())
                cache[origin] = parser
        except httpx.HTTPError:
            cache[origin] = None
    parser = cache[origin]
    if parser is None:
        return True
    return parser.can_fetch(USER_AGENT, url)


def _unreadable(brand: str, url: str, status: str) -> dict:
    """Build a held claim for a page that could not be read or was robots-blocked."""
    canonical = canonicalize_url(url)
    return {
        "claim_id": "clm_" + digest(fold(brand), canonical, status),
        "brand": brand,
        "other_party": "",
        "deal_type": "",
        "start_date": "",
        "end_date": "",
        "fee": "",
        "source_url": canonical,
        "quoted_line": "",
        "confidence": "low",
        "confidence_reason": "Low: held (unreadable). The page could not be extracted.",
        "status": "held",
        "claim_action": "unknown",
        "resolution": "",
        "resolution_reason": "",
        "held_reason": "unreadable",
        "entity_id": "",
        "entity_type": "",
        "sport": "",
        "source_kind": "unreadable",
        "extractor": "fetch",
        "page_hash": "",
        "observed_at": _now(),
        "fetch_status": status,
    }


def _source(
    candidate,
    url: str,
    status: str,
    content_hash: str,
    etag: str,
    last_modified: str,
    http_status: int,
) -> dict:
    """Build one sources.jsonl row for a fetched or skipped candidate."""
    canonical = canonicalize_url(url)
    return {
        "source_id": "src_" + digest(canonical),
        "brand": candidate.brand,
        "url": candidate.url,
        "canonical_url": canonical,
        "lane": candidate.lane,
        "query": candidate.query,
        "fetch_status": status,
        "content_hash": content_hash,
        "etag": etag,
        "last_modified": last_modified,
        "http_status": http_status,
        "fetched_at": _now(),
        "publisher": registrable_domain(canonical),
        "tavily_score": getattr(candidate, "tavily_score", None),
    }


def _save_snapshot(content_hash: str, text: str) -> None:
    """Persist page text under data/snapshots for later review re-gating."""
    if not content_hash:
        return
    path = snapshot_dir() / f"{content_hash}.txt"
    if not path.exists():
        path.write_text(text or "", encoding="utf-8")


def _cost(discovery: DiscoveryLog, meter: dict, pages: dict) -> tuple[dict, dict, dict]:
    """Estimate USD from Tavily searches, token meters, and config/prices.toml."""
    rate = prices()
    basic = discovery.tavily_run
    advanced = sum(bucket.get("tavily_advanced", 0) for bucket in discovery.by_brand.values())
    basic_only = max(0, basic - advanced)
    mult = float(rate["tavily"].get("advanced_credit_multiplier", 2))
    tavily_usd = (
        basic_only * float(rate["tavily"]["usd_per_search"])
        + advanced * float(rate["tavily"]["usd_per_search"]) * mult
    )
    token_usd = meter["input_tokens"] / 1_000_000 * float(
        rate["openai"]["usd_per_million_input_tokens"]
    ) + meter["output_tokens"] / 1_000_000 * float(rate["openai"]["usd_per_million_output_tokens"])
    estimated = round(tavily_usd + token_usd, 6)
    budget = float(rate["budget"]["max_usd"])
    totals = {
        "rss_reads": discovery.rss_reads,
        "tavily_searches": discovery.tavily_run,
        "tavily_searches_skipped": discovery.tavily_skipped,
        "pages_fetched": meter["pages_fetched"],
        "pages_sent_to_model": meter["pages_sent_to_model"],
        "pages_skipped_hash": meter["pages_skipped_hash"],
        "input_tokens": meter["input_tokens"],
        "output_tokens": meter["output_tokens"],
        "estimated_usd": estimated,
        "budget_usd": budget,
        "budget_unspent_usd": round(max(0.0, budget - estimated), 6),
    }
    by_brand = {}
    for brand, counts in pages.items():
        tavily = discovery.by_brand.get(brand, {}).get("tavily_run", 0)
        brand_usd = round(tavily * float(rate["tavily"]["usd_per_search"]), 6)
        by_brand[brand] = {
            "rss_reads": discovery.by_brand.get(brand, {}).get("rss_reads", 0),
            "tavily_searches": tavily,
            "tavily_searches_skipped": discovery.by_brand.get(brand, {}).get("tavily_skipped", 0),
            "pages_fetched": counts["fetched"],
            "pages_unreadable": counts["unreadable"],
            "pages_robots_disallowed": counts["robots"],
            "pages_skipped_hash": counts["skipped_hash"],
            "pages_sent_to_model": 0,
            "input_tokens": 0,
            "output_tokens": 0,
            "estimated_usd": brand_usd,
        }
    by_step = {
        "rss": {"reads": discovery.rss_reads, "estimated_usd": 0},
        "tavily": {
            "searches": discovery.tavily_run,
            "skipped": discovery.tavily_skipped,
            "estimated_usd": round(tavily_usd, 6),
        },
        "fetch": {
            "pages": meter["pages_fetched"],
            "skipped_hash": meter["pages_skipped_hash"],
            "estimated_usd": 0,
        },
        "extract": {
            "pages_sent_to_model": meter["pages_sent_to_model"],
            "input_tokens": meter["input_tokens"],
            "output_tokens": meter["output_tokens"],
            "estimated_usd": round(token_usd, 6),
        },
    }
    return totals, by_brand, by_step


def _brand_for_url(url: str, registry: Registry) -> str:
    """Infer a registry brand from a source URL when the ledger row has no brand."""
    domain = registrable_domain(url)
    if not domain:
        return ""
    for brand in registry.brands:
        if domain in brand.domains:
            return brand.legal_name
    return ""


def _now() -> str:
    """Return the current UTC timestamp used on claims, sources, and runs."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
