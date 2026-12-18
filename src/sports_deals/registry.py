"""Brand and counterparty identity. Name similarity never merges two companies."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

from sports_deals.settings import config_dir
from sports_deals.textutil import fold, mentions, registrable_domain


@dataclass
class Brand:
    """One in-scope company, with aliases, domains, and negative identity rules."""

    brand_id: str
    legal_name: str
    canonical_name: str
    website: str
    tier: str
    strong_aliases: list[str]
    weak_aliases: list[str] = field(default_factory=list)
    domains: list[str] = field(default_factory=list)
    negative_names: list[str] = field(default_factory=list)
    negative_domains: list[str] = field(default_factory=list)
    subsidiary_names: list[str] = field(default_factory=list)

    @property
    def aliases(self) -> list[str]:
        """Strong aliases followed by weak aliases, without duplicates."""
        return list(dict.fromkeys([*self.strong_aliases, *self.weak_aliases]))


@dataclass
class Entity:
    """A counterparty such as a team, league, event, or venue."""

    entity_id: str
    canonical_name: str
    entity_type: str
    sport: str
    country: str
    aliases: list[str]
    domains: list[str] = field(default_factory=list)


@dataclass
class Registry:
    """Loaded brands and counterparties used for identity and matching."""

    brands: list[Brand]
    entities: list[Entity]

    def brand_by_legal(self, legal_name: str) -> Brand | None:
        """Return the brand with this legal name, or None."""
        for brand in self.brands:
            if brand.legal_name == legal_name:
                return brand
        return None

    def brand_by_id(self, brand_id: str) -> Brand | None:
        """Return the brand with this brand_id, or None."""
        for brand in self.brands:
            if brand.brand_id == brand_id:
                return brand
        return None


def load_registry(path=None) -> Registry:
    """Load brands and entities from config/registry.json."""
    raw = json.loads((path or (config_dir() / "registry.json")).read_text())
    brands = [
        Brand(
            brand_id=item["brand_id"],
            legal_name=item["legal_name"],
            canonical_name=item["canonical_name"],
            website=item["website"],
            tier=item.get("tier", "tier_1"),
            strong_aliases=item["strong_aliases"],
            weak_aliases=item.get("weak_aliases", []),
            domains=item.get("domains", []),
            negative_names=item.get("negative_names", []),
            negative_domains=item.get("negative_domains", []),
            subsidiary_names=item.get("subsidiary_names", []),
        )
        for item in raw["brands"]
    ]
    entities = [
        Entity(
            entity_id=item["entity_id"],
            canonical_name=item["canonical_name"],
            entity_type=item["entity_type"],
            sport=item.get("sport", ""),
            country=item.get("country", ""),
            aliases=item["aliases"],
            domains=item.get("domains", []),
        )
        for item in raw["entities"]
    ]
    return Registry(brands=brands, entities=entities)


def brand_mention(brand: Brand, text: str) -> str | None:
    """Return ok, wrong_entity, or None when the brand is not in the text.

    A strong alias is enough. A weak alias is enough only on the brand's own
    domain; anywhere else it is the namesake problem and stays a held row.
    A subsidiary name counts only together with a strong alias.
    """
    if not _any(text, brand.strong_aliases + brand.weak_aliases + brand.negative_names):
        # Subsidiary-only sentences are about another company. They are not rows.
        return None
    if _any(text, brand.negative_names):
        return "wrong_entity"
    if _any(text, brand.subsidiary_names) and not _any(text, brand.strong_aliases):
        return None
    if _any(text, brand.strong_aliases):
        return "ok"
    return "weak"


def identity_hold(brand: Brand, quote: str, page_domain: str) -> str | None:
    """Domain disagreement and namesakes block a match. None means identity passed."""
    domain = (page_domain or "").lower()
    if domain and domain in brand.negative_domains:
        return "wrong_entity"
    if _any(quote, brand.negative_names):
        return "wrong_entity"
    if _any(quote, brand.subsidiary_names) and not _any(quote, brand.strong_aliases):
        return "wrong_entity"
    if domain and domain not in brand.domains and domain in brand.negative_domains:
        return "wrong_entity"
    if _any(quote, brand.strong_aliases):
        return None
    if _any(quote, brand.weak_aliases) and domain in brand.domains:
        return None
    if _any(quote, brand.weak_aliases) or _any(quote, brand.strong_aliases):
        return "wrong_entity"
    return "wrong_entity"


def conflicting_domain(brand: Brand, page_domain: str, brands: list[Brand]) -> bool:
    """Return whether the page domain belongs to a different in-scope brand."""
    domain = (page_domain or "").lower()
    if not domain:
        return False
    if domain in brand.domains:
        return False
    if domain in brand.negative_domains:
        return True
    for other in brands:
        if other.brand_id != brand.brand_id and domain in other.domains:
            return True
    return False


def choose_entity(quote: str, entities: list[Entity]) -> Entity | None:
    """Pick one entity when the quote names the relationship. Two leftovers stay ambiguous."""
    if len(entities) <= 1:
        return entities[0] if entities else None
    folded = fold(quote)
    windows: list[str] = []
    for pattern in (
        r"official [\w' ]{0,24}partner of (?:the )?(.{0,48})",
        r"partnership with (?:the )?(.{0,48})",
        r"sponsor(?:ship|ing)? of (?:the )?(.{0,48})",
        r"(.{0,64}) (?:in partnership with|presented by)\b",
    ):
        found = re.search(pattern, folded)
        if found:
            windows.append(found.group(1))
    for window in windows:
        hits = [
            entity
            for entity in entities
            if any(mentions(window, alias) for alias in entity.aliases)
        ]
        if len(hits) == 1:
            return hits[0]
    non_league = [entity for entity in entities if entity.entity_type != "league"]
    leagues = [entity for entity in entities if entity.entity_type == "league"]
    if len(non_league) == 1:
        return non_league[0]
    if not non_league and len(leagues) == 1:
        return leagues[0]
    return None


def match_entities(quote: str, registry: Registry) -> list[Entity]:
    """Longest alias wins. Two aliases of one entity count once."""
    folded = fold(quote)
    found: dict[str, Entity] = {}
    ranked: list[tuple[int, Entity]] = []
    for entity in registry.entities:
        for alias in entity.aliases:
            if mentions(folded, alias):
                ranked.append((len(fold(alias)), entity))
                break
    ranked.sort(key=lambda item: item[0], reverse=True)
    for _, entity in ranked:
        found[entity.entity_id] = entity
    # If a short alias entity is fully contained in a longer match's alias, drop it
    # only when they are the same entity. Different entities both stay.
    return list(found.values())


def _any(text: str, aliases: list[str]) -> bool:
    """Return whether any alias is mentioned in the text."""
    return any(mentions(text, alias) for alias in aliases)


def page_domain(url: str) -> str:
    """Return the registrable domain of a URL."""
    return registrable_domain(url)
