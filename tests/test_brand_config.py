import json
import shutil
from pathlib import Path

from sports_deals.brand_config import BrandCreateError, add_brand, load_brand_record, update_brand
from sports_deals.keywords import merge_search_templates, reload_keywords
from sports_deals.registry import load_registry
from sports_deals.settings import config_dir


def _copy_config(tmp_path: Path) -> Path:
    """Copy the live registry, discovery, and keyword files into a temp config dir."""
    source = config_dir()
    target = tmp_path / "config"
    target.mkdir()
    for name in ("registry.json", "discovery.json", "keywords.toml"):
        shutil.copy(source / name, target / name)
    return target


def test_add_brand_writes_registry_discovery_and_keywords(tmp_path):
    """A new brand is stored with the same metadata the other brands keep."""
    directory = _copy_config(tmp_path)
    record = add_brand(
        {
            "legal_name": "Acme Sports, Inc.",
            "canonical_name": "Acme",
            "website": "https://www.acme-sports.example",
            "domains": ["acme-sports.example"],
            "strong_aliases": ["Acme Sports"],
            "weak_aliases": ["Acme"],
            "negative_names": ["Acme Anvil"],
            "negative_domains": ["anvil.example"],
            "subsidiary_names": ["Acme Labs"],
            "extra_terms": ["Metro FC"],
            "seed_urls": ["https://www.acme-sports.example/news"],
            "rss_queries": ["Acme Metro FC sponsorship"],
            "tavily_queries": ["Acme official partner Metro FC"],
            "checklist": ["Metro FC | team sponsorship | kit deal"],
        },
        directory=directory,
    )

    assert record["brand_id"] == "brand_acme"
    registry = json.loads((directory / "registry.json").read_text())
    stored = next(item for item in registry["brands"] if item["brand_id"] == "brand_acme")
    assert stored["legal_name"] == "Acme Sports, Inc."
    assert stored["domains"] == ["acme-sports.example"]
    assert stored["subsidiary_names"] == ["Acme Labs"]
    assert any(
        row["from_id"] == "brand_acme" and row["to_name"] == "Acme Labs"
        for row in registry["relationships"]
    )

    discovery = json.loads((directory / "discovery.json").read_text())
    seeds = [row["url"] for row in discovery["seeds"] if row["brand"] == "Acme Sports, Inc."]
    assert "https://www.acme-sports.example" in seeds
    assert "https://www.acme-sports.example/news" in seeds
    assert any(
        row["brand"] == "Acme Sports, Inc." and row["query"] == "Acme Metro FC sponsorship"
        for row in discovery["rss"]
    )
    tavily = next(row for row in discovery["tavily"] if row["brand"] == "Acme Sports, Inc.")
    assert tavily["exclude_domains"] == ["anvil.example"]
    assert any(
        row["brand"] == "Acme Sports, Inc." and row["party"] == "Metro FC"
        for row in discovery["checklist"]
    )

    keywords = (directory / "keywords.toml").read_text()
    assert "[brand.brand_acme]" in keywords
    assert "Metro FC" in keywords


def test_add_brand_rejects_a_domain_already_in_the_registry(tmp_path):
    """Two brands cannot share a domain."""
    directory = _copy_config(tmp_path)
    try:
        add_brand(
            {
                "legal_name": "Nike Clone",
                "website": "https://www.nike.com",
            },
            directory=directory,
        )
    except BrandCreateError as exc:
        assert exc.status_code == 409
        assert "nike.com" in exc.message
    else:
        raise AssertionError("expected a duplicate-domain error")


def test_new_brand_gets_generated_search_templates(tmp_path, monkeypatch):
    """Keyword generation covers a brand that was just added to a copied config."""
    directory = _copy_config(tmp_path)
    add_brand(
        {
            "legal_name": "Acme Sports, Inc.",
            "canonical_name": "Acme",
            "website": "https://www.acme-sports.example",
            "extra_terms": ["Metro FC"],
        },
        directory=directory,
    )
    monkeypatch.setattr("sports_deals.keywords.config_dir", lambda: directory)
    reload_keywords()
    try:
        registry = load_registry(directory / "registry.json")
        discovery = json.loads((directory / "discovery.json").read_text())
        merged = merge_search_templates(discovery.get("tavily") or [], registry, discovery)
        acme = [row["query"] for row in merged if row["brand"] == "Acme Sports, Inc."]
        assert acme
        assert any("Metro FC" in query for query in acme)
    finally:
        monkeypatch.undo()
        reload_keywords()


def test_load_and_update_brand_rewrites_the_same_metadata(tmp_path):
    """Editing a brand keeps its id and rewrites registry, discovery, and keywords."""
    directory = _copy_config(tmp_path)
    add_brand(
        {
            "legal_name": "Acme Sports, Inc.",
            "canonical_name": "Acme",
            "website": "https://www.acme-sports.example",
            "extra_terms": ["Metro FC"],
            "rss_queries": ["Acme Metro FC sponsorship"],
            "tavily_queries": ["Acme official partner Metro FC"],
            "checklist": ["Metro FC | team sponsorship | kit deal"],
        },
        directory=directory,
    )
    loaded = load_brand_record("brand_acme", directory=directory)
    assert loaded["legal_name"] == "Acme Sports, Inc."
    assert "Metro FC" in loaded["extra_terms"]

    record = update_brand(
        "brand_acme",
        {
            **loaded,
            "canonical_name": "Acme Sports",
            "weak_aliases": ["Acme Co"],
            "extra_terms": ["Metro FC", "Harbor United"],
            "rss_queries": ["Acme Harbor United sponsorship"],
            "checklist": ["Harbor United | team sponsorship | shirt deal"],
        },
        directory=directory,
    )
    assert record["brand_id"] == "brand_acme"
    assert record["canonical_name"] == "Acme Sports"
    stored = load_brand_record("brand_acme", directory=directory)
    assert stored["weak_aliases"] == ["Acme Co"]
    assert stored["extra_terms"] == ["Metro FC", "Harbor United"]
    assert stored["rss_queries"] == ["Acme Harbor United sponsorship"]
    assert stored["checklist"][0]["party"] == "Harbor United"

    registry = json.loads((directory / "registry.json").read_text())
    matches = [item for item in registry["brands"] if item["brand_id"] == "brand_acme"]
    assert len(matches) == 1
    keywords = (directory / "keywords.toml").read_text()
    assert keywords.count("[brand.brand_acme]") == 1
    assert "Harbor United" in keywords


def test_update_brand_can_keep_its_own_domain_and_rejects_another(tmp_path):
    """An edit may keep the brand's domain and still cannot take another brand's."""
    directory = _copy_config(tmp_path)
    add_brand(
        {
            "legal_name": "Acme Sports, Inc.",
            "canonical_name": "Acme",
            "website": "https://www.acme-sports.example",
        },
        directory=directory,
    )
    loaded = load_brand_record("brand_acme", directory=directory)
    update_brand("brand_acme", loaded, directory=directory)
    try:
        update_brand(
            "brand_acme",
            {**loaded, "website": "https://www.nike.com", "domains": ["nike.com"]},
            directory=directory,
        )
    except BrandCreateError as exc:
        assert exc.status_code == 409
        assert "nike.com" in exc.message
    else:
        raise AssertionError("expected a duplicate-domain error")


def test_update_brand_renames_discovery_rows_with_the_legal_name(tmp_path):
    """A legal-name change moves discovery rows onto the new name."""
    directory = _copy_config(tmp_path)
    add_brand(
        {
            "legal_name": "Acme Sports, Inc.",
            "canonical_name": "Acme",
            "website": "https://www.acme-sports.example",
            "rss_queries": ["Acme sponsorship"],
        },
        directory=directory,
    )
    loaded = load_brand_record("brand_acme", directory=directory)
    update_brand(
        "brand_acme",
        {**loaded, "legal_name": "Acme Sports Company"},
        directory=directory,
    )
    discovery = json.loads((directory / "discovery.json").read_text())
    assert not any(row.get("brand") == "Acme Sports, Inc." for row in discovery["rss"])
    assert any(row.get("brand") == "Acme Sports Company" for row in discovery["rss"])
    stored = load_brand_record("brand_acme", directory=directory)
    assert stored["legal_name"] == "Acme Sports Company"


def test_update_brand_keeps_omitted_fields(tmp_path):
    """A partial edit keeps legal name, website, and the other stored metadata."""
    directory = _copy_config(tmp_path)
    add_brand(
        {
            "legal_name": "Acme Sports, Inc.",
            "canonical_name": "Acme",
            "website": "https://www.acme-sports.example",
            "weak_aliases": ["Acme"],
            "extra_terms": ["Metro FC"],
        },
        directory=directory,
    )
    record = update_brand("brand_acme", {"weak_aliases": ["Acme Co"]}, directory=directory)
    assert record["legal_name"] == "Acme Sports, Inc."
    assert record["website"] == "https://www.acme-sports.example"
    assert record["weak_aliases"] == ["Acme Co"]
    assert record["extra_terms"] == ["Metro FC"]
    stored = load_brand_record("brand_acme", directory=directory)
    assert stored["canonical_name"] == "Acme"
    assert stored["weak_aliases"] == ["Acme Co"]


def test_update_brand_rewrites_ledger_and_watermarks_on_legal_name_change(tmp_path, monkeypatch):
    """A live legal-name change rewrites claim, source, and watermark keys."""
    from sports_deals.ledger import append_jsonl, load_watermarks, read_jsonl, save_watermarks

    directory = _copy_config(tmp_path)
    data = tmp_path / "data"
    (data / "ledger").mkdir(parents=True)
    (data / "state").mkdir()
    monkeypatch.setattr("sports_deals.brand_config.config_dir", lambda: directory)
    monkeypatch.setattr("sports_deals.ledger.data_dir", lambda: data)
    monkeypatch.setattr("sports_deals.brand_config.reload_keywords", lambda: None)
    add_brand(
        {
            "legal_name": "Acme Sports, Inc.",
            "canonical_name": "Acme",
            "website": "https://www.acme-sports.example",
            "rss_queries": ["Acme sponsorship"],
        },
        directory=directory,
    )
    append_jsonl(
        "claims.jsonl",
        [
            {"claim_id": "c1", "brand": "Acme Sports, Inc.", "quote": "Acme partner"},
            {"claim_id": "c2", "brand": "Nike, Inc.", "quote": "Nike partner"},
        ],
    )
    append_jsonl(
        "sources.jsonl",
        [
            {"source_id": "s1", "brand": "Acme Sports, Inc.", "url": "https://example.com/acme"},
            {"source_id": "s2", "brand": "Nike, Inc.", "url": "https://example.com/nike"},
        ],
    )
    save_watermarks(
        {
            "Acme Sports, Inc.": {"watermark": "2026-01-01", "last_success": "2026-01-01"},
            "Nike, Inc.": {"watermark": "2026-01-02", "last_success": "2026-01-02"},
        }
    )
    loaded = load_brand_record("brand_acme", directory=directory)
    update_brand("brand_acme", {**loaded, "legal_name": "Acme Sports Company"})

    claims = {row["claim_id"]: row["brand"] for row in read_jsonl("claims.jsonl")}
    sources = {row["source_id"]: row["brand"] for row in read_jsonl("sources.jsonl")}
    marks = load_watermarks()
    assert claims == {"c1": "Acme Sports Company", "c2": "Nike, Inc."}
    assert sources == {"s1": "Acme Sports Company", "s2": "Nike, Inc."}
    assert "Acme Sports, Inc." not in marks
    assert marks["Acme Sports Company"]["watermark"] == "2026-01-01"
    assert marks["Nike, Inc."]["watermark"] == "2026-01-02"
