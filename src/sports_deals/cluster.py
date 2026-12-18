"""Cluster claims and keep every version. One row is the winner."""

from __future__ import annotations

from collections import defaultdict

from sports_deals.gates import tier1_news_host
from sports_deals.registry import Registry
from sports_deals.textutil import digest, fold, registrable_domain

_TAVILY_HIGH = 0.75


def finalize(claims: list[dict], registry: Registry) -> list[dict]:
    """Assign cluster ids, resolve winners, and set confidence on every claim."""
    grouped: dict[str, list[dict]] = defaultdict(list)
    for claim in claims:
        claim["cluster_id"] = _cluster_id(claim)
        grouped[claim["cluster_id"]].append(claim)
    for cluster in grouped.values():
        _resolve(cluster, registry)
        _confidence(cluster)
    return claims


def _cluster_id(claim: dict) -> str:
    """Stable cluster id from brand, party, and deal type; orphans stay per claim."""
    party = fold(claim.get("other_party") or "")
    deal_type = fold(claim.get("deal_type") or "")
    if not party or not deal_type:
        return "clu_" + digest("orphan", claim["claim_id"])
    return "clu_" + digest(fold(claim["brand"]), party, deal_type)


def cluster_confidence(cluster: list[dict]) -> str:
    """Deal-level confidence: best verified claim in the cluster (README scale)."""
    return cluster_confidence_detail(cluster)[0]


def cluster_confidence_detail(cluster: list[dict]) -> tuple[str, str]:
    """Return deal-level confidence and the reason from the strongest verified claim."""
    verified = [claim for claim in cluster if claim["status"] == "verified"]
    if not verified:
        held = [claim for claim in cluster if claim["status"] != "verified"]
        if held:
            reasons = sorted({claim.get("held_reason") or "unverified" for claim in held})
            return (
                "low",
                "Low: no verified claim in this deal. Held reasons: " + ", ".join(reasons) + ".",
            )
        return "low", "Low: no verified claim in this deal."
    order = {"low": 0, "medium": 1, "high": 2}
    best = max(
        verified,
        key=lambda claim: order.get(claim.get("confidence") or "low", 0),
    )
    level = best.get("confidence") or "low"
    reason = best.get("confidence_reason") or (
        "Confidence follows the strongest verified source in this deal."
    )
    return level, reason


def _confidence(cluster: list[dict]) -> None:
    """Set claim confidence from official hosts, independent domains, tier-1 news, or Tavily score."""
    verified = [claim for claim in cluster if claim["status"] == "verified"]
    domains = sorted(
        {
            registrable_domain(claim["source_url"])
            for claim in verified
            if registrable_domain(claim["source_url"])
        }
    )
    multi = len(domains) >= 2
    shared_high = (
        "High: this deal has verified claims on "
        f"{len(domains)} independent registrable domains ({', '.join(domains)})."
        if multi
        else ""
    )
    for claim in cluster:
        if claim["status"] != "verified":
            claim["confidence"] = "low"
            held = claim.get("held_reason") or "unverified"
            claim["confidence_reason"] = (
                f"Low: held ({held}). Confidence is not raised above verification."
            )
            continue
        host = registrable_domain(claim["source_url"]) or "this host"
        tavily_score = claim.get("tavily_score")
        if claim.get("source_kind") == "official":
            claim["confidence"] = "high"
            claim["confidence_reason"] = f"High: official brand or counterparty page on {host}."
        elif multi:
            claim["confidence"] = "high"
            claim["confidence_reason"] = shared_high
        elif tier1_news_host(claim["source_url"]):
            claim["confidence"] = "high"
            claim["confidence_reason"] = (
                f"High: verified report on tier-1 outlet {host} "
                f"(see policy.toml tier1_news_domains)."
            )
        elif tavily_score is not None and float(tavily_score) >= _TAVILY_HIGH:
            claim["confidence"] = "high"
            claim["confidence_reason"] = (
                f"High: Tavily relevance {float(tavily_score):.2f} on {host} for this query."
            )
        else:
            claim["confidence"] = "medium"
            claim["confidence_reason"] = (
                f"Medium: single verified source on {host}. "
                "Tier-1 outlet, second domain, or strong Tavily match would raise to high."
            )


def _resolve(cluster: list[dict], registry: Registry) -> None:
    """Mark one winner, or contested leaders, and keep every other claim as history."""
    verified = [claim for claim in cluster if claim["status"] == "verified"]
    if not verified:
        for claim in cluster:
            claim["resolution"] = "contested"
            claim["resolution_reason"] = "No verified claim in the cluster. Nothing was promoted."
        return
    if len(verified) == 1:
        winner = verified[0]
        winner["resolution"] = "winner"
        winner["resolution_reason"] = "Only verified claim in the cluster."
        for claim in cluster:
            if claim is winner:
                continue
            claim["resolution"] = "superseded"
            claim["resolution_reason"] = (
                f"Held ({claim['held_reason']}). {winner['claim_id']} is the verified claim."
            )
        return

    ordered = sorted(verified, key=lambda claim: claim["claim_id"])
    ordered = sorted(ordered, key=lambda claim: _score(claim, verified, registry), reverse=True)
    best = ordered[0]
    second = ordered[1]
    if _score(best, verified, registry) == _score(
        second, verified, registry
    ) and _materially_different(best, second):
        top = _score(best, verified, registry)
        for claim in verified:
            if _score(claim, verified, registry) == top:
                claim["resolution"] = "contested"
                claim["resolution_reason"] = (
                    "Credible claims disagree and none outranks the others. Both are kept."
                )
            else:
                claim["resolution"] = "superseded"
                claim["resolution_reason"] = (
                    "Outranked while the leading claims are contested. Kept."
                )
        for claim in cluster:
            if claim["status"] != "verified":
                claim["resolution"] = "superseded"
                claim["resolution_reason"] = (
                    f"Held ({claim['held_reason']}) while verified claims are contested."
                )
        return

    best["resolution"] = "winner"
    best["resolution_reason"] = _winner_reason(best, second, registry)
    for claim in cluster:
        if claim is best:
            continue
        if claim["status"] != "verified":
            claim["resolution"] = "superseded"
            claim["resolution_reason"] = (
                f"Held ({claim['held_reason']}). {best['claim_id']} remains the winner."
            )
            continue
        claim["resolution"] = "superseded"
        if _materially_different(claim, best):
            claim["resolution_reason"] = (
                f"Corrected by {best['claim_id']}. {_winner_reason(best, claim, registry)} The older claim is kept."
            )
        else:
            claim["resolution_reason"] = (
                f"Same party, type, and dates as {best['claim_id']}. Kept as a second source, not deleted."
            )


def _score(claim: dict, verified: list[dict], registry: Registry) -> tuple:
    """Rank a verified claim by official host, dates, specificity, action, and corroboration."""
    official = 1 if _official(claim, registry) else 0
    dated = 1 if claim.get("end_date") or claim.get("start_date") else 0
    explicit = 1 if claim["claim_action"] in {"extended", "ended"} else 0
    same_end = [
        other
        for other in verified
        if other["end_date"] == claim["end_date"] and other["deal_type"] == claim["deal_type"]
    ]
    domains = {registrable_domain(other["source_url"]) for other in same_end}
    corroborated = 1 if len(domains) >= 2 else 0
    # A sentence with no date does not outrank a sentence that states one.
    # An official host still outranks a dated news report. Both rows stay.
    return (official, dated, _specificity(claim), explicit, corroborated)


def _winner_reason(winner: dict, other: dict, registry: Registry) -> str:
    """Explain in plain language why the winner outranks another verified claim."""
    if _official(winner, registry) and not _official(other, registry):
        return f"Official host {registrable_domain(winner['source_url'])} outranks {registrable_domain(other['source_url'])}."
    if _specificity(winner) > _specificity(other):
        return "The quote gives the more specific date."
    if winner["claim_action"] in {"extended", "ended"} and other["claim_action"] not in {
        "extended",
        "ended",
    }:
        return "The quote explicitly renews or ends the deal."
    return "Two independent domains back this reading, ahead of a single host."


def _official(claim: dict, registry: Registry) -> bool:
    """Return whether the claim source is an official brand or counterparty host."""
    if claim.get("source_kind") == "official":
        return True
    domain = registrable_domain(claim["source_url"])
    brand = registry.brand_by_legal(claim["brand"])
    if brand and domain in brand.domains:
        return True
    for entity in registry.entities:
        if entity.canonical_name == claim.get("other_party") and domain in entity.domains:
            return True
    return False


def _specificity(claim: dict) -> int:
    """Score date precision: full dates outrank month or bare year."""
    score = 0
    for value in (claim.get("start_date") or "", claim.get("end_date") or ""):
        score += {10: 3, 7: 2, 4: 1}.get(len(value), 0)
    return score


def _materially_different(left: dict, right: dict) -> bool:
    """Return whether two claims disagree on dates, fee, or deal type."""
    return any(
        (left.get(field) or "") != (right.get(field) or "")
        for field in ("end_date", "start_date", "fee", "deal_type")
    )
