"""Turn gated claims into the hand-in files and the later per-brand export."""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from datetime import UTC, datetime

import jsonschema

from sports_deals.cluster import cluster_confidence_detail
from sports_deals.constants import PUBLIC_COLUMNS, SCHEMA_VERSION
from sports_deals.registry import Registry
from sports_deals.settings import data_dir
from sports_deals.textutil import fold


def public_row(claim: dict) -> dict:
    """Project a claim onto the public hand-in columns."""
    return {column: claim.get(column) or "" for column in PUBLIC_COLUMNS}


def write_handin(claims: list[dict]) -> tuple[int, int]:
    """Write data/deals.csv and data/deals.jsonl from the latest claim set."""
    rows = [
        public_row(claim)
        for claim in sorted(
            claims,
            key=lambda item: (item["brand"], item["cluster_id"], item["claim_id"]),
        )
    ]
    csv_path = data_dir() / "deals.csv"
    jsonl_path = data_dir() / "deals.jsonl"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PUBLIC_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")
    return len(rows), sum(1 for row in rows if row["status"] == "verified")


def write_brand_exports(claims: list[dict], registry: Registry) -> list[dict]:
    """Write one schema-validated JSON export per brand, with unique deals."""
    schema_path = _schema_path()
    schema = json.loads(schema_path.read_text())
    generated_at = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    by_brand: dict[str, list[dict]] = defaultdict(list)
    for claim in claims:
        by_brand[claim["brand"]].append(claim)
    written = []
    index = []
    for brand in registry.brands:
        document = _brand_document(brand, by_brand.get(brand.legal_name, []), generated_at)
        jsonschema.validate(document, schema)
        target = _export_root() / "brands"
        target.mkdir(parents=True, exist_ok=True)
        final = target / f"{brand.brand_id}.json"
        temporary = final.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
        temporary.replace(final)
        written.append(
            {
                "brand_id": brand.brand_id,
                "path": str(final),
                "deal_count": document["summary"]["deal_count"],
            }
        )
        index.append(
            {
                "brand_id": brand.brand_id,
                "legal_name": brand.legal_name,
                "path": f"brands/{brand.brand_id}.json",
                "deal_count": document["summary"]["deal_count"],
                "verified_claim_count": document["summary"]["verified_claim_count"],
            }
        )
    manifest = {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "brands": index,
    }
    (_export_root() / "index.json").write_text(json.dumps(manifest, indent=2) + "\n")
    (_export_root() / "schema-version.json").write_text(
        json.dumps({"schema_version": SCHEMA_VERSION, "generated_at": generated_at}, indent=2)
        + "\n"
    )
    return written


def _export_root():
    """Return the exports directory, honoring SPORTS_DEALS_DATA when set."""
    import os

    from sports_deals.settings import ROOT, data_dir

    path = data_dir() / "exports" if os.environ.get("SPORTS_DEALS_DATA") else ROOT / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _schema_path():
    """Return the brand-export JSON Schema path, writing it if missing."""
    path = _export_root() / "schema" / "brand-export.schema.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        path.write_text(json.dumps(_schema(), indent=2) + "\n")
    return path


def _brand_document(brand, claims: list[dict], generated_at: str) -> dict:
    """Build one brand export: unique deals, terms, events, and claim history."""
    clusters: dict[str, list[dict]] = defaultdict(list)
    for claim in claims:
        if claim.get("other_party") and claim.get("deal_type"):
            clusters[claim["cluster_id"]].append(claim)
    deals = []
    for cluster_id, rows in sorted(clusters.items()):
        winner = next((row for row in rows if row["resolution"] == "winner"), None)
        verified = any(row["status"] == "verified" for row in rows)
        party = (winner or rows[0])["other_party"]
        entity_id = (winner or rows[0]).get("entity_id") or ""
        entity_type = (winner or rows[0]).get("entity_type") or ""
        sport = (winner or rows[0]).get("sport") or ""
        terms = _terms(cluster_id, rows)
        current = next((term for term in terms if term["term_status"] == "current"), None)
        deal_confidence, deal_confidence_reason = cluster_confidence_detail(rows)
        deals.append(
            {
                "deal_id": cluster_id,
                "counterparty": {
                    "entity_id": entity_id or f"entity_{cluster_id}",
                    "canonical_name": party,
                    "entity_type": entity_type or "organization",
                    "sport": sport or None,
                },
                "deal_category": rows[0]["deal_type"],
                "relationship_name": rows[0]["deal_type"],
                "current_status": _current_status(winner),
                "verification_status": "verified" if verified else "held",
                "confidence": deal_confidence,
                "confidence_reason": deal_confidence_reason,
                "current_term": current,
                "terms": terms,
                "lifecycle_events": _events(cluster_id, rows),
                "claims": [
                    public_row(row) for row in sorted(rows, key=lambda item: item["claim_id"])
                ],
                "sources": sorted({row["source_url"] for row in rows}),
            }
        )
    deals = _unique_deals(deals)
    counterparties = {deal["counterparty"]["canonical_name"] for deal in deals}
    active = sum(1 for deal in deals if deal["current_status"] == "active")
    return {
        "schema_version": SCHEMA_VERSION,
        "generated_at": generated_at,
        "brand": {
            "brand_id": brand.brand_id,
            "canonical_name": brand.canonical_name,
            "legal_name": brand.legal_name,
            "aliases": brand.aliases,
        },
        "summary": {
            "deal_count": len(deals),
            "active_deal_count": active,
            "counterparty_count": len(counterparties),
            "verified_claim_count": sum(1 for claim in claims if claim["status"] == "verified"),
            "held_claim_count": sum(1 for claim in claims if claim["status"] == "held"),
        },
        "deals": deals,
    }


def _unique_deals(deals: list[dict]) -> list[dict]:
    """Keep one deal per counterparty and category, preferring verified then higher confidence."""
    rank = {"low": 0, "medium": 1, "high": 2}
    best: dict[tuple[str, str], dict] = {}
    order: list[tuple[str, str]] = []
    for deal in deals:
        key = (fold(deal["counterparty"]["canonical_name"]), fold(deal["deal_category"]))
        current = best.get(key)
        if current is None:
            best[key] = deal
            order.append(key)
            continue
        challenger = (
            deal["verification_status"] == "verified",
            rank.get(deal.get("confidence") or "low", 0),
        )
        incumbent = (
            current["verification_status"] == "verified",
            rank.get(current.get("confidence") or "low", 0),
        )
        if challenger > incumbent:
            best[key] = deal
    return [best[key] for key in order]


def _terms(cluster_id: str, rows: list[dict]) -> list[dict]:
    """Build verified contract terms for one deal, collapsing identical date pairs."""
    winner_id = next((row["claim_id"] for row in rows if row["resolution"] == "winner"), "")
    distinct = []
    seen = set()
    for row in sorted(rows, key=lambda item: (item.get("end_date") or "9999", item["claim_id"])):
        if row["status"] != "verified":
            continue
        key = (row.get("start_date") or "", row.get("end_date") or "")
        if key in seen:
            continue
        seen.add(key)
        distinct.append(row)
    terms = []
    for index, row in enumerate(distinct, start=1):
        current = row["claim_id"] == winner_id or (not winner_id and index == len(distinct))
        terms.append(
            {
                "term_id": f"term_{cluster_id}_{index}",
                "term_sequence": index,
                "effective_from": _date_obj(row.get("start_date") or ""),
                "effective_until": _date_obj(row.get("end_date") or ""),
                "term_status": "current" if current else "historical",
                "source_claim_ids": [row["claim_id"]],
            }
        )
    return terms


def _events(_cluster_id: str, rows: list[dict]) -> list[dict]:
    """Build lifecycle events from verified claims in the cluster."""
    events = []
    for row in sorted(rows, key=lambda item: item["claim_id"]):
        if row["status"] != "verified":
            continue
        event_type = {
            "announced": "new_deal",
            "extended": "extension",
            "ended": "early_termination",
        }.get(row["claim_action"], "uncertain")
        if (
            row["claim_action"] == "extended"
            and "renew" in (row.get("quoted_line") or "").casefold()
        ):
            event_type = "renewal"
        if row["claim_action"] == "ended" and "expir" in (row.get("quoted_line") or "").casefold():
            event_type = "confirmed_expiry"
        events.append(
            {
                "event_id": f"evt_{row['claim_id']}",
                "event_type": event_type,
                "claim_id": row["claim_id"],
                "status": "confirmed",
            }
        )
    return events


def _current_status(winner: dict | None) -> str:
    """Return active, ended, or unverified from the winning claim."""
    if winner is None or winner["status"] != "verified":
        return "unverified"
    if winner["claim_action"] == "ended":
        return "ended"
    return "active"


def _date_obj(value: str) -> dict | None:
    """Wrap a date string with day, month, or year precision."""
    if not value:
        return None
    precision = {10: "day", 7: "month", 4: "year"}.get(len(value), "unknown")
    return {"value": value, "precision": precision}


def _schema() -> dict:
    """Return the built-in JSON Schema for a brand export document."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "required": ["schema_version", "generated_at", "brand", "summary", "deals"],
        "properties": {
            "schema_version": {"type": "string"},
            "generated_at": {"type": "string"},
            "brand": {"type": "object"},
            "summary": {"type": "object"},
            "deals": {"type": "array"},
        },
    }
