from sports_deals.discover import load_discovery
from sports_deals.keywords import (
    hinted_deal_type,
    load_groups,
    matched_keyword_group,
    merge_search_templates,
    sentence_has_sponsorship_cue,
    sponsorship_cue_pattern,
)
from sports_deals.registry import load_registry
from sports_deals.textutil import fold


def test_load_groups_has_five_taxonomy_groups():
    groups = load_groups()
    assert set(groups) >= {
        "sponsorship_partnership",
        "equipment_apparel",
        "naming_venue",
        "lifecycle",
        "relationship_context",
    }


def test_sponsorship_cue_covers_taxonomy_and_legacy_terms():
    assert sentence_has_sponsorship_cue("Nike announced a new sponsorship with the league.")
    assert sentence_has_sponsorship_cue("They secured naming rights for the arena.")
    assert sentence_has_sponsorship_cue("The club named a kit supplier for 2026.")
    assert sponsorship_cue_pattern().search("teaming up with the Kings") is not None


def test_matched_keyword_group_prefers_lifecycle():
    group = matched_keyword_group("The parties renewed the multi-year agreement.")
    assert group == "lifecycle"


def test_merge_search_templates_manual_first_and_dedupes():
    registry = load_registry()
    config = load_discovery()
    manual = [
        {"brand": "Nike, Inc.", "query": "Nike NFL uniform partnership"},
        {"brand": "Nike, Inc.", "query": "nike nfl uniform partnership"},
    ]
    merged = merge_search_templates(manual, registry, config)
    nike_queries = [row["query"] for row in merged if row["brand"] == "Nike, Inc."]
    assert nike_queries[0] == "Nike NFL uniform partnership"
    assert len(nike_queries) == len({fold(q) for q in nike_queries})


def test_generated_queries_include_brand_anchor():
    registry = load_registry()
    config = load_discovery()
    merged = merge_search_templates([], registry, config)
    assert merged
    for row in merged:
        text = fold(row["query"])
        brand = registry.brand_by_legal(row["brand"])
        assert brand is not None
        assert fold(brand.canonical_name) in text or fold(brand.legal_name) in text


def test_generated_queries_cover_checklist_parties_and_brand_extras():
    registry = load_registry()
    config = load_discovery()
    merged = merge_search_templates([], registry, config)
    by_brand = {}
    for row in merged:
        by_brand.setdefault(row["brand"], []).append(fold(row["query"]))
    nike = " ".join(by_brand["Nike, Inc."])
    raleys = " ".join(by_brand["Raley's"])
    snc = " ".join(by_brand["Sierra Nevada Corporation"])
    assert "nfl" in nike
    assert "kingpin classic" in raleys
    assert "reno wheelmen" in snc


def test_hinted_deal_type_uses_entity_when_group_has_several_hints():
    assert (
        hinted_deal_type("Nike is the official partner of the club.", "team") == "team sponsorship"
    )
    assert hinted_deal_type("The parties renewed the agreement.", "team") == ""
