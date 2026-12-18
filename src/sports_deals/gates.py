"""Deterministic verification gates. Confidence does not promote a held row."""

from __future__ import annotations

from sports_deals.constants import DEAL_TYPES
from sports_deals.facts import (
    extract_dates,
    extract_fee,
    fee_supported,
    infer_deal_type,
    is_athlete_endorsement,
    map_deal_type,
)
from sports_deals.keywords import hinted_deal_type
from sports_deals.registry import (
    Registry,
    choose_entity,
    conflicting_domain,
    identity_hold,
    match_entities,
    page_domain,
)
from sports_deals.settings import policy
from sports_deals.textutil import canonicalize_url, content_hash, digest, fold, mentions


def tier1_news_host(url: str) -> bool:
    """Return whether the URL host is a configured tier-1 sports or business outlet."""
    domain = page_domain(url)
    tier1 = set(policy()["source"].get("tier1_news_domains") or [])
    return domain in tier1 or any(domain.endswith("." + item) for item in tier1)


def make_claim_id(brand: str, source_url: str, quoted_line: str) -> str:
    """Stable claim id: same brand, URL, and quote always map to one ledger row."""
    return _claim_id(
        {
            "brand": brand,
            "source_url": canonicalize_url(source_url),
            "quoted_line": quoted_line,
        }
    )


def source_kind(url: str, brand_domains: list[str], counterparty_domains: list[str]) -> str:
    """Classify a source as official, news, or weak from registry and policy domains."""
    domain = page_domain(url)
    weak = set(policy()["source"]["weak_domains"])
    if domain in weak or any(domain.endswith("." + item) for item in weak):
        return "weak"
    if domain in brand_domains or domain in counterparty_domains:
        return "official"
    return "news"


def blank_unsupported(proposal: dict) -> dict:
    """Dates and fees are copied from the quote by code. A model value cannot add one."""
    quote = proposal.get("quoted_line") or ""
    start, end = extract_dates(quote)
    proposal["start_date"] = start
    proposal["end_date"] = end
    fee = extract_fee(quote)
    if fee and fee_supported(fee, quote):
        proposal["fee"] = fee
    else:
        proposal["fee"] = ""
    return proposal


def apply_gates(proposal: dict, page_text: str, registry: Registry) -> dict:
    """Return a claim dict. The first failing gate sets held_reason."""
    brand = registry.brand_by_legal(proposal["brand"])
    quote = (proposal.get("quoted_line") or "").strip()
    url = canonicalize_url(proposal["source_url"])
    claim = {
        "brand": proposal["brand"],
        "other_party": proposal.get("other_party") or "",
        "deal_type": map_deal_type(proposal.get("deal_type") or "")
        or (proposal.get("deal_type") or ""),
        "start_date": proposal.get("start_date") or "",
        "end_date": proposal.get("end_date") or "",
        "fee": proposal.get("fee") or "",
        "source_url": url,
        "quoted_line": quote,
        "confidence": "low",
        "confidence_reason": "",
        "status": "held",
        "claim_action": proposal.get("claim_action") or "unknown",
        "resolution": "",
        "resolution_reason": "",
        "held_reason": "",
        "entity_id": proposal.get("entity_id") or "",
        "entity_type": proposal.get("entity_type") or "",
        "sport": proposal.get("sport") or "",
        "source_kind": "",
        "extractor": proposal.get("extractor") or "rules",
        "page_hash": content_hash(page_text or ""),
        "ambiguous": bool(proposal.get("ambiguous")),
    }
    if claim["claim_action"] not in {"announced", "extended", "ended", "unknown"}:
        claim["claim_action"] = "unknown"

    if not quote:
        return _hold(claim, "missing_quote")
    if fold(quote) not in fold(page_text or ""):
        return _hold(claim, "quote_not_on_page")
    if brand is None:
        return _hold(claim, "wrong_entity")

    domain = page_domain(url)
    if conflicting_domain(brand, domain, registry.brands) or identity_hold(brand, quote, domain):
        return _finish_party(claim, quote, registry, _hold(claim, "wrong_entity"))

    if proposal.get("forced_hold") == "out_of_scope" or is_athlete_endorsement(
        quote, claim["entity_type"]
    ):
        return _hold(claim, "out_of_scope")

    entities = match_entities(quote, registry)
    chosen = choose_entity(quote, entities)
    if len(entities) > 1 and chosen is None:
        claim["ambiguous"] = True
    elif chosen is not None:
        _apply_entity(claim, chosen)
    elif claim["other_party"] and not mentions(quote, claim["other_party"]):
        claim["other_party"] = ""

    if claim["ambiguous"]:
        return _hold(claim, "ambiguous_party")

    mapped = map_deal_type(claim["deal_type"])
    if claim["deal_type"] and not mapped:
        return _hold(claim, "out_of_scope")
    claim["deal_type"] = (
        mapped
        or infer_deal_type(quote, claim["entity_type"])
        or hinted_deal_type(quote, claim["entity_type"])
    )

    kind = source_kind(url, brand.domains, _counterparty_domains(claim, registry))
    claim["source_kind"] = kind
    if kind == "weak":
        return _hold(claim, "weak_source")

    blank_unsupported(claim)
    if not claim["other_party"] or not _party_in_quote(claim, quote, registry):
        return _hold(claim, "party_not_in_quote")
    if claim["deal_type"] not in DEAL_TYPES:
        return _hold(claim, "type_not_established")

    claim["status"] = "verified"
    claim["held_reason"] = ""
    claim["claim_id"] = _claim_id(claim)
    return claim


def _counterparty_domains(claim: dict, registry: Registry) -> list[str]:
    """Return registry domains for the claim counterparty, if known."""
    for entity in registry.entities:
        if entity.entity_id == claim.get("entity_id"):
            return entity.domains
    return []


def _party_in_quote(claim: dict, quote: str, registry: Registry) -> bool:
    """Return whether the counterparty name or a registry alias appears in the quote."""
    if mentions(quote, claim["other_party"]):
        return True
    for entity in registry.entities:
        if (
            entity.canonical_name == claim["other_party"]
            or entity.entity_id == claim.get("entity_id")
        ) and any(mentions(quote, alias) for alias in entity.aliases):
            return True
    return False


def _apply_entity(claim: dict, entity) -> None:
    """Copy the chosen registry entity onto the claim."""
    claim["other_party"] = entity.canonical_name
    claim["entity_id"] = entity.entity_id
    claim["entity_type"] = entity.entity_type
    claim["sport"] = entity.sport


def _finish_party(claim: dict, quote: str, registry: Registry, held: dict) -> dict:
    """Attach a unique entity to a wrong-entity hold when the quote names one party."""
    entities = match_entities(quote, registry)
    if len(entities) == 1:
        _apply_entity(held, entities[0])
    return held


def _hold(claim: dict, reason: str) -> dict:
    """Mark the claim held with a reason and keep confidence at low."""
    claim["status"] = "held"
    claim["held_reason"] = reason
    claim["confidence"] = "low"
    claim["confidence_reason"] = (
        f"Low: held ({reason}). Confidence is not raised above verification."
    )
    if reason == "ambiguous_party":
        claim["other_party"] = ""
    claim["claim_id"] = _claim_id(claim)
    return claim


def _claim_id(claim: dict) -> str:
    """Stable id from folded brand, canonical URL, and folded quote."""
    return "clm_" + digest(fold(claim["brand"]), claim["source_url"], fold(claim["quoted_line"]))
