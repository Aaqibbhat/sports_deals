"""Keyword taxonomy for discovery queries and extraction cues."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from functools import lru_cache

from sports_deals.registry import Brand, Registry
from sports_deals.settings import config_dir, prices
from sports_deals.textutil import fold

_GROUP_ORDER = (
    "sponsorship_partnership",
    "equipment_apparel",
    "naming_venue",
    "lifecycle",
    "relationship_context",
)


@dataclass(frozen=True)
class KeywordGroup:
    """One sponsorship keyword group from ``config/keywords.toml`` (groups A–E)."""

    group_id: str
    terms: tuple[str, ...]
    deal_type_hints: tuple[str, ...] = ()


@lru_cache(maxsize=1)
def _raw_keywords() -> dict:
    """Parse and cache ``config/keywords.toml``."""
    path = config_dir() / "keywords.toml"
    with path.open("rb") as handle:
        return tomllib.load(handle)


def load_groups() -> dict[str, KeywordGroup]:
    """Return taxonomy groups keyed by TOML section id (for example ``equipment_apparel``)."""
    raw = _raw_keywords()
    groups: dict[str, KeywordGroup] = {}
    for group_id, body in (raw.get("groups") or {}).items():
        terms = tuple(str(item).strip() for item in body.get("terms") or [] if str(item).strip())
        hints = tuple(
            str(item).strip() for item in body.get("deal_type_hints") or [] if str(item).strip()
        )
        groups[group_id] = KeywordGroup(group_id=group_id, terms=terms, deal_type_hints=hints)
    return groups


def _limits() -> dict:
    """Limits block from keywords.toml with defaults."""
    raw = _raw_keywords().get("limits") or {}
    per_brand = int(
        raw.get("max_generated_queries_per_brand") or prices()["budget"]["tavily_queries_per_brand"]
    )
    prefer = list(raw.get("prefer_groups") or _GROUP_ORDER)
    return {
        "max_generated_queries_per_brand": per_brand,
        "max_terms_per_query_build": int(raw.get("max_terms_per_query_build") or 1),
        "prefer_groups": prefer,
    }


def _brand_extra_terms(brand_id: str) -> list[str]:
    """Extra terms for a brand_id from keywords.toml."""
    block = (_raw_keywords().get("brand") or {}).get(brand_id) or {}
    return [str(item).strip() for item in block.get("extra_terms") or [] if str(item).strip()]


def _normalize_query(brand: str, query: str) -> str:
    """Fold brand and query into a single deduplication key."""
    return f"{fold(brand)}|{fold(query)}"


def _escape_phrase(phrase: str) -> str:
    """Regex fragment for a taxonomy phrase."""
    stripped = phrase.strip()
    if " " in stripped:
        return re.escape(stripped)
    return rf"\b{re.escape(stripped)}\w*"


@lru_cache(maxsize=1)
def sponsorship_cue_pattern() -> re.Pattern[str]:
    """Compiled regex: union of all taxonomy terms (word-boundary safe)."""
    groups = load_groups()
    parts: list[str] = []
    seen_fold: set[str] = set()
    for group in groups.values():
        for term in sorted(group.terms, key=len, reverse=True):
            key = fold(term)
            if key in seen_fold:
                continue
            seen_fold.add(key)
            parts.append(_escape_phrase(term))
    parts.extend([r"teaming", r"\bpartner\b", r"endorsement"])
    return re.compile("|".join(parts), re.IGNORECASE)


def matched_keyword_group(sentence: str) -> str | None:
    """Return the first taxonomy group id matching the sentence, or ``None``."""
    groups = load_groups()
    limits = _limits()
    folded = fold(sentence)
    for group_id in limits["prefer_groups"]:
        group = groups.get(group_id)
        if group is None:
            continue
        for term in group.terms:
            needle = fold(term)
            if " " in needle:
                if needle in folded:
                    return group_id
            elif re.search(rf"(?<!\w){re.escape(needle)}(?!\w)", folded):
                return group_id
    return None


def sentence_has_sponsorship_cue(sentence: str) -> bool:
    """Return whether the sentence matches the shared sponsorship cue regex."""
    return sponsorship_cue_pattern().search(sentence) is not None


def _checklist_parties(discovery_config: dict, brand_legal: str) -> list[str]:
    """Parties from discovery checklist for a brand."""
    parties = []
    for row in discovery_config.get("checklist") or []:
        if row.get("brand") == brand_legal and row.get("party"):
            parties.append(str(row["party"]))
    return parties


def _generated_queries_for_brand(
    brand: Brand,
    discovery_config: dict,
    *,
    slots: int,
) -> list[dict]:
    """Build up to `slots` search queries from taxonomy; brand anchor required."""
    if slots <= 0:
        return []
    limits = _limits()
    groups = load_groups()
    parties = _checklist_parties(discovery_config, brand.legal_name) or [""]
    anchor = brand.canonical_name or brand.legal_name
    extras = _brand_extra_terms(brand.brand_id)
    out: list[dict] = []
    seen: set[str] = set()

    def add(query: str, group_id: str) -> None:
        """Append one generated query when slots remain and the anchor is present."""
        if len(out) >= slots:
            return
        text = " ".join(query.split())
        if fold(anchor) not in fold(text) and fold(brand.legal_name) not in fold(text):
            return
        key = _normalize_query(brand.legal_name, text)
        if key in seen:
            return
        seen.add(key)
        out.append({"brand": brand.legal_name, "query": text, "keyword_group": group_id})

    for party in parties[:3]:
        for group_id in limits["prefer_groups"]:
            group = groups.get(group_id)
            if group is None or not group.terms:
                continue
            for term in group.terms[: limits["max_terms_per_query_build"]]:
                if party:
                    add(f'"{anchor}" {party} {term}', group_id)
                else:
                    add(f"{anchor} {term}", group_id)
                if len(out) >= slots:
                    return out
    for extra in extras:
        for group_id in limits["prefer_groups"][:2]:
            group = groups.get(group_id)
            if group is None or not group.terms:
                continue
            add(f'"{anchor}" {extra} {group.terms[0]}', group_id)
            if len(out) >= slots:
                return out
    return out


def merge_search_templates(
    manual: list[dict],
    registry: Registry,
    discovery_config: dict,
) -> list[dict]:
    """Merge manual RSS/Tavily rows with generated queries; manual first, dedupe by brand+query."""
    limits = _limits()
    seen: set[str] = set()
    merged: list[dict] = []

    def append(row: dict) -> None:
        """Add a template row when brand and query are set and not yet seen."""
        brand = row.get("brand") or ""
        query = row.get("query") or ""
        if not brand or not query:
            return
        key = _normalize_query(brand, query)
        if key in seen:
            return
        seen.add(key)
        merged.append(dict(row))

    manual_count: dict[str, int] = {}
    for row in manual:
        append(row)
        brand = row.get("brand") or ""
        manual_count[brand] = manual_count.get(brand, 0) + 1

    for brand in registry.brands:
        used = manual_count.get(brand.legal_name, 0)
        cap = limits["max_generated_queries_per_brand"]
        slots = max(0, cap - used)
        for row in _generated_queries_for_brand(brand, discovery_config, slots=slots):
            append(row)
    return merged
