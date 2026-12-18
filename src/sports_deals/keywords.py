"""Keyword taxonomy for discovery queries and extraction cues."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from functools import lru_cache

from sports_deals.registry import Brand, Registry
from sports_deals.settings import config_dir, tavily_queries_per_brand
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


def reload_keywords() -> None:
    """Drop cached taxonomy after ``config/keywords.toml`` is rewritten."""
    _raw_keywords.cache_clear()
    sponsorship_cue_pattern.cache_clear()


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
    per_brand = int(raw.get("max_generated_queries_per_brand") or tavily_queries_per_brand())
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


def hinted_deal_type(sentence: str, entity_type: str) -> str:
    """Map a taxonomy group to a deal type when quote rules leave the type blank.

    Lifecycle cues never assign a type. Ambiguous multi-hint groups need an entity type.
    """
    group_id = matched_keyword_group(sentence)
    if not group_id:
        return ""
    hints = load_groups()[group_id].deal_type_hints
    if not hints:
        return ""
    by_entity = {
        "team": "team sponsorship",
        "league": "league sponsorship",
        "event": "event sponsorship",
        "competition": "event sponsorship",
        "venue": "venue sponsorship",
        "federation": "league sponsorship",
    }
    mapped = by_entity.get(entity_type, "")
    if mapped and mapped in hints:
        return mapped
    if entity_type == "venue" and "naming rights" in hints and "naming" in fold(sentence):
        return "naming rights"
    if len(hints) == 1:
        return hints[0]
    return ""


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


def _search_anchors(brand: Brand, discovery_config: dict) -> list[str]:
    """Checklist parties first, then brand extra_terms that are not already parties."""
    anchors: list[str] = []
    seen: set[str] = set()
    parties = _checklist_parties(discovery_config, brand.legal_name)
    extras = _brand_extra_terms(brand.brand_id)
    for item in [*parties, *extras]:
        key = fold(item)
        if not key or key in seen:
            continue
        seen.add(key)
        anchors.append(item)
    return anchors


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
    anchors = _search_anchors(brand, discovery_config) or [""]
    brand_anchor = brand.canonical_name or brand.legal_name
    out: list[dict] = []
    seen: set[str] = set()

    def add(query: str, group_id: str) -> None:
        """Append one generated query when slots remain and the anchor is present."""
        if len(out) >= slots:
            return
        text = " ".join(query.split())
        if fold(brand_anchor) not in fold(text) and fold(brand.legal_name) not in fold(text):
            return
        key = _normalize_query(brand.legal_name, text)
        if key in seen:
            return
        seen.add(key)
        out.append({"brand": brand.legal_name, "query": text, "keyword_group": group_id})

    def query_for(party: str, term: str) -> str:
        """Brand plus optional party/extra plus one taxonomy term."""
        if party:
            return f'"{brand_anchor}" {party} {term}'
        return f"{brand_anchor} {term}"

    # Cover every checklist party / extra_term before repeating the first party.
    first_group_id = next(
        (
            group_id
            for group_id in limits["prefer_groups"]
            if groups.get(group_id) and groups[group_id].terms
        ),
        "",
    )
    first_group = groups.get(first_group_id)
    if first_group is not None:
        for party in anchors:
            add(query_for(party, first_group.terms[0]), first_group_id)
            if len(out) >= slots:
                return out

    for group_id in limits["prefer_groups"]:
        group = groups.get(group_id)
        if group is None or not group.terms:
            continue
        for term in group.terms[: limits["max_terms_per_query_build"]]:
            for party in anchors:
                add(query_for(party, term), group_id)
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

    for row in manual:
        append(row)

    for brand in registry.brands:
        slots = limits["max_generated_queries_per_brand"]
        for row in _generated_queries_for_brand(brand, discovery_config, slots=slots):
            append(row)
    return merged
