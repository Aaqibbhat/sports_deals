"""Add or edit a registry brand and the discovery and keyword files that brand needs."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path
from urllib.parse import urlparse

from sports_deals.constants import DEAL_TYPES
from sports_deals.keywords import reload_keywords
from sports_deals.ledger import load_watermarks, read_jsonl, save_watermarks, write_jsonl
from sports_deals.registry import Brand, load_registry
from sports_deals.settings import config_dir
from sports_deals.textutil import fold, registrable_domain

_WRITE_LOCK = threading.Lock()
_BRAND_ID = re.compile(r"^brand_[a-z0-9_]+$")
_TIERS = {"tier_1", "tier_2", "tier_3"}


class BrandCreateError(Exception):
    """Validation or conflict while adding or editing a brand."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def add_brand(payload: dict, directory: Path | None = None) -> dict:
    """Persist one brand across registry, discovery, and keywords, then return it.

    ``directory`` defaults to ``config/``. Tests pass a temporary copy so the
    repo config stays unchanged.
    """
    root = directory or config_dir()
    with _WRITE_LOCK:
        record = _normalized_brand(payload, root)
        _write_registry(root, record)
        _write_discovery(root, record, payload)
        _write_keywords(root, record, payload)
        if directory is None:
            reload_keywords()
        return record


def load_brand_record(brand_id: str, directory: Path | None = None) -> dict:
    """Return the editable identity, discovery, and keyword metadata for one brand."""
    root = directory or config_dir()
    registry = load_registry(root / "registry.json")
    brand = registry.brand_by_id(brand_id)
    if brand is None:
        raise BrandCreateError("Brand not found.", 404)
    discovery = json.loads((root / "discovery.json").read_text())
    legal = brand.legal_name
    return {
        "brand_id": brand.brand_id,
        "legal_name": brand.legal_name,
        "canonical_name": brand.canonical_name,
        "website": brand.website,
        "tier": brand.tier,
        "strong_aliases": list(brand.strong_aliases),
        "weak_aliases": list(brand.weak_aliases),
        "domains": list(brand.domains),
        "negative_names": list(brand.negative_names),
        "negative_domains": list(brand.negative_domains),
        "subsidiary_names": list(brand.subsidiary_names),
        "extra_terms": _extra_terms_from_file(root, brand.brand_id),
        "seed_urls": [
            row["url"]
            for row in discovery.get("seeds") or []
            if row.get("brand") == legal and row.get("url")
        ],
        "rss_queries": [
            row["query"]
            for row in discovery.get("rss") or []
            if row.get("brand") == legal and row.get("query")
        ],
        "tavily_queries": [
            row["query"]
            for row in discovery.get("tavily") or []
            if row.get("brand") == legal and row.get("query")
        ],
        "checklist": [
            {
                "party": row.get("party") or "",
                "deal_type": row.get("deal_type") or "",
                "note": row.get("note") or "",
            }
            for row in discovery.get("checklist") or []
            if row.get("brand") == legal
        ],
    }


def update_brand(brand_id: str, payload: dict, directory: Path | None = None) -> dict:
    """Rewrite one brand across registry, discovery, and keywords, then return it.

    ``brand_id`` stays stable so exports and SQLite keep the same key. Omitted
    payload fields keep the values already stored for that brand. A legal-name
    change rewrites live ledger rows when ``directory`` is omitted.
    """
    root = directory or config_dir()
    with _WRITE_LOCK:
        existing = load_brand_record(brand_id, directory)
        merged = {**existing, **payload, "brand_id": brand_id}
        record = _normalized_brand(merged, root, editing_id=brand_id)
        _replace_registry(root, record)
        _replace_discovery(root, existing["legal_name"], record, payload)
        _replace_keywords(root, record)
        if directory is None:
            reload_keywords()
            if existing["legal_name"] != record["legal_name"]:
                _rename_live_brand(existing["legal_name"], record["legal_name"])
        return record


def _normalized_brand(payload: dict, directory: Path, editing_id: str | None = None) -> dict:
    """Validate admin input and fill defaults used by the other brands."""
    legal_name = _required(payload.get("legal_name"), "Enter a legal name.")
    canonical_name = _clean(payload.get("canonical_name")) or legal_name
    website = _website(payload.get("website"))
    brand_id = editing_id or _clean(payload.get("brand_id")) or f"brand_{_slug(canonical_name)}"
    if not _BRAND_ID.match(brand_id):
        raise BrandCreateError("Brand id must look like brand_example.")
    tier = _clean(payload.get("tier")) or "tier_1"
    if tier not in _TIERS:
        raise BrandCreateError("Tier must be tier_1, tier_2, or tier_3.")
    domains = _domains(payload.get("domains"), website)
    if not domains:
        raise BrandCreateError("Enter at least one domain.")
    strong_aliases = _unique([legal_name, canonical_name, *_strings(payload.get("strong_aliases"))])
    record = {
        "brand_id": brand_id,
        "legal_name": legal_name,
        "canonical_name": canonical_name,
        "website": website,
        "tier": tier,
        "strong_aliases": strong_aliases,
        "weak_aliases": _unique(_strings(payload.get("weak_aliases"))),
        "domains": domains,
        "negative_names": _unique(_strings(payload.get("negative_names"))),
        "negative_domains": _unique(
            [_domain_token(item) for item in _strings(payload.get("negative_domains"))]
        ),
        "subsidiary_names": _unique(_strings(payload.get("subsidiary_names"))),
        "extra_terms": _unique(_strings(payload.get("extra_terms"))),
        "seed_urls": _seed_urls(payload.get("seed_urls"), website),
        "rss_queries": _unique(_strings(payload.get("rss_queries"))),
        "tavily_queries": _unique(_strings(payload.get("tavily_queries"))),
        "checklist": _checklist(payload.get("checklist"), legal_name),
    }
    _reject_duplicates(record, directory, editing_id=editing_id)
    if not record["rss_queries"]:
        record["rss_queries"] = [f"{canonical_name} sponsorship"]
        if record["extra_terms"]:
            record["rss_queries"].append(f"{canonical_name} {record['extra_terms'][0]} sponsorship")
    if not record["tavily_queries"]:
        record["tavily_queries"] = [f"{canonical_name} official partner sponsorship"]
        if record["extra_terms"]:
            record["tavily_queries"].append(
                f'"{canonical_name}" {record["extra_terms"][0]} official partner'
            )
    return record


def _reject_duplicates(record: dict, directory: Path, editing_id: str | None = None) -> None:
    """Refuse a brand id, legal name, or domain that another brand already uses."""
    registry = load_registry(directory / "registry.json")
    legal = fold(record["legal_name"])
    for brand in registry.brands:
        if editing_id and brand.brand_id == editing_id:
            continue
        if brand.brand_id == record["brand_id"]:
            raise BrandCreateError("That brand id is already in the registry.", 409)
        if fold(brand.legal_name) == legal:
            raise BrandCreateError("That legal name is already in the registry.", 409)
        overlap = set(record["domains"]) & set(brand.domains)
        if overlap:
            raise BrandCreateError(
                f"Domain {min(overlap)} already belongs to {brand.legal_name}.",
                409,
            )


def _write_registry(directory: Path, record: dict) -> None:
    """Append the brand and subsidiary relationships to registry.json."""
    path = directory / "registry.json"
    raw = json.loads(path.read_text())
    raw["brands"].append(
        {
            "brand_id": record["brand_id"],
            "legal_name": record["legal_name"],
            "canonical_name": record["canonical_name"],
            "website": record["website"],
            "tier": record["tier"],
            "strong_aliases": record["strong_aliases"],
            "weak_aliases": record["weak_aliases"],
            "domains": record["domains"],
            "negative_names": record["negative_names"],
            "negative_domains": record["negative_domains"],
            "subsidiary_names": record["subsidiary_names"],
        }
    )
    for name in record["subsidiary_names"]:
        raw.setdefault("relationships", []).append(
            {
                "from_id": record["brand_id"],
                "to_name": name,
                "relationship": "subsidiary_not_implied",
                "note": (
                    f"A {name} deal counts for {record['canonical_name']} only when "
                    f"the quote names {record['canonical_name']}."
                ),
            }
        )
    _atomic_write(path, json.dumps(raw, indent=2, ensure_ascii=False) + "\n")


def _write_discovery(directory: Path, record: dict, payload: dict) -> None:
    """Append seeds, queries, and checklist rows for the new brand."""
    path = directory / "discovery.json"
    raw = json.loads(path.read_text())
    legal = record["legal_name"]
    for url in record["seed_urls"]:
        why = "Official website supplied when the brand was added."
        if url != record["website"]:
            why = _seed_why(payload, url)
        raw.setdefault("seeds", []).append({"brand": legal, "url": url, "why": why})
    for query in record["rss_queries"]:
        raw.setdefault("rss", []).append({"brand": legal, "query": query})
    for query in record["tavily_queries"]:
        row = {"brand": legal, "query": query}
        if record["negative_domains"]:
            row["exclude_domains"] = list(record["negative_domains"])
        raw.setdefault("tavily", []).append(row)
    for item in record["checklist"]:
        raw.setdefault("checklist", []).append(item)
    _atomic_write(path, json.dumps(raw, indent=2, ensure_ascii=False) + "\n")


def _write_keywords(directory: Path, record: dict, payload: dict) -> None:
    """Append a brand extra_terms block to keywords.toml."""
    path = directory / "keywords.toml"
    text = path.read_text() if path.exists() else ""
    if f"[brand.{record['brand_id']}]" in text:
        raise BrandCreateError("That brand already has keyword terms.", 409)
    terms = record["extra_terms"] or _unique(_strings(payload.get("extra_terms")))
    rendered = ", ".join(_toml_string(item) for item in terms)
    block = f"\n[brand.{record['brand_id']}]\nextra_terms = [{rendered}]\n"
    if text and not text.endswith("\n"):
        text += "\n"
    _atomic_write(path, text + block)


def _replace_registry(directory: Path, record: dict) -> None:
    """Overwrite one brand and its subsidiary relationships in registry.json."""
    path = directory / "registry.json"
    raw = json.loads(path.read_text())
    replaced = False
    brands = []
    for item in raw.get("brands") or []:
        if item.get("brand_id") != record["brand_id"]:
            brands.append(item)
            continue
        brands.append(
            {
                "brand_id": record["brand_id"],
                "legal_name": record["legal_name"],
                "canonical_name": record["canonical_name"],
                "website": record["website"],
                "tier": record["tier"],
                "strong_aliases": record["strong_aliases"],
                "weak_aliases": record["weak_aliases"],
                "domains": record["domains"],
                "negative_names": record["negative_names"],
                "negative_domains": record["negative_domains"],
                "subsidiary_names": record["subsidiary_names"],
            }
        )
        replaced = True
    if not replaced:
        raise BrandCreateError("Brand not found.", 404)
    raw["brands"] = brands
    relationships = [
        row for row in raw.get("relationships") or [] if row.get("from_id") != record["brand_id"]
    ]
    for name in record["subsidiary_names"]:
        relationships.append(
            {
                "from_id": record["brand_id"],
                "to_name": name,
                "relationship": "subsidiary_not_implied",
                "note": (
                    f"A {name} deal counts for {record['canonical_name']} only when "
                    f"the quote names {record['canonical_name']}."
                ),
            }
        )
    raw["relationships"] = relationships
    _atomic_write(path, json.dumps(raw, indent=2, ensure_ascii=False) + "\n")


def _replace_discovery(directory: Path, old_legal: str, record: dict, payload: dict) -> None:
    """Replace seeds, queries, and checklist rows for one brand."""
    path = directory / "discovery.json"
    raw = json.loads(path.read_text())
    previous_why = {
        row.get("url"): row.get("why")
        for row in raw.get("seeds") or []
        if row.get("brand") == old_legal and row.get("url")
    }
    raw["seeds"] = [row for row in raw.get("seeds") or [] if row.get("brand") != old_legal]
    raw["rss"] = [row for row in raw.get("rss") or [] if row.get("brand") != old_legal]
    raw["tavily"] = [row for row in raw.get("tavily") or [] if row.get("brand") != old_legal]
    raw["checklist"] = [row for row in raw.get("checklist") or [] if row.get("brand") != old_legal]
    legal = record["legal_name"]
    for url in record["seed_urls"]:
        why = previous_why.get(url) or "Official website supplied when the brand was added."
        if url != record["website"]:
            if _payload_has_seed(payload, url):
                why = _seed_why(payload, url)
            else:
                why = previous_why.get(url) or "Seed URL supplied when the brand was added."
        raw["seeds"].append({"brand": legal, "url": url, "why": why})
    for query in record["rss_queries"]:
        raw["rss"].append({"brand": legal, "query": query})
    for query in record["tavily_queries"]:
        row = {"brand": legal, "query": query}
        if record["negative_domains"]:
            row["exclude_domains"] = list(record["negative_domains"])
        raw["tavily"].append(row)
    for item in record["checklist"]:
        raw["checklist"].append(item)
    _atomic_write(path, json.dumps(raw, indent=2, ensure_ascii=False) + "\n")


def _replace_keywords(directory: Path, record: dict) -> None:
    """Replace or append the extra_terms block for one brand."""
    path = directory / "keywords.toml"
    text = path.read_text() if path.exists() else ""
    rendered = ", ".join(_toml_string(item) for item in record["extra_terms"])
    block = f"[brand.{record['brand_id']}]\nextra_terms = [{rendered}]\n"
    pattern = re.compile(
        rf"(?m)^\[brand\.{re.escape(record['brand_id'])}\]\nextra_terms = \[.*?\]\n?"
    )
    if pattern.search(text):
        text = pattern.sub(block, text, count=1)
    else:
        if text and not text.endswith("\n"):
            text += "\n"
        text += "\n" + block
    _atomic_write(path, text if text.endswith("\n") else text + "\n")


def _extra_terms_from_file(directory: Path, brand_id: str) -> list[str]:
    """Read extra_terms for a brand_id from a keywords.toml path."""
    path = directory / "keywords.toml"
    if not path.exists():
        return []
    text = path.read_text()
    match = re.search(
        rf"(?m)^\[brand\.{re.escape(brand_id)}\]\nextra_terms = \[(.*?)\]",
        text,
    )
    if not match:
        return []
    return _unique(re.findall(r'"((?:\\.|[^"\\])*)"', match.group(1)))


def _rename_live_brand(old_legal: str, new_legal: str) -> None:
    """Rewrite ledger and watermark keys after a legal-name change."""
    for name in ("claims.jsonl", "sources.jsonl"):
        rows = read_jsonl(name)
        changed = False
        for row in rows:
            if row.get("brand") == old_legal:
                row["brand"] = new_legal
                changed = True
        if changed:
            write_jsonl(name, rows)
    marks = load_watermarks()
    if old_legal in marks:
        marks[new_legal] = marks.pop(old_legal)
        save_watermarks(marks)


def _payload_has_seed(payload: dict, url: str) -> bool:
    """True when the admin payload named this seed URL."""
    for item in payload.get("seed_urls") or []:
        value = item.get("url") if isinstance(item, dict) else item
        if _clean(value) == url:
            return True
    return False


def _checklist(raw, legal_name: str) -> list[dict]:
    """Normalize optional expected-deal rows."""
    items = []
    for item in raw or []:
        row = item
        if isinstance(row, str):
            parts = [part.strip() for part in row.split("|")]
            row = {
                "party": parts[0] if parts else "",
                "deal_type": parts[1] if len(parts) > 1 else "",
                "note": parts[2] if len(parts) > 2 else "",
            }
        party = _clean(row.get("party"))
        if not party:
            continue
        deal_type = _clean(row.get("deal_type"))
        if deal_type and deal_type not in DEAL_TYPES:
            raise BrandCreateError(f"Checklist deal type must be one of: {', '.join(DEAL_TYPES)}.")
        items.append(
            {
                "brand": legal_name,
                "party": party,
                "deal_type": deal_type,
                "note": _clean(row.get("note")),
            }
        )
    return items


def _seed_urls(raw, website: str) -> list[str]:
    """Official website first, then any extra seed URLs."""
    urls = [website]
    for item in raw or []:
        value = item.get("url") if isinstance(item, dict) else item
        url = _http_url(value, "Seed URLs must start with http:// or https://.")
        if url not in urls:
            urls.append(url)
    return urls


def _seed_why(payload: dict, url: str) -> str:
    """Use an admin-supplied reason when a seed row includes one."""
    for item in payload.get("seed_urls") or []:
        if isinstance(item, dict) and _clean(item.get("url")) == url:
            return _clean(item.get("why")) or "Seed URL supplied when the brand was added."
    return "Seed URL supplied when the brand was added."


def _domains(raw, website: str) -> list[str]:
    """Registry domains, defaulting to the website host."""
    values = [_domain_token(item) for item in _strings(raw)]
    host = registrable_domain(website)
    if host and host not in values:
        values.insert(0, host)
    return _unique([item for item in values if item])


def _domain_token(value: str) -> str:
    """Accept a bare domain or a URL and return the registrable domain."""
    cleaned = _clean(value).lower().removeprefix("www.")
    if not cleaned:
        return ""
    if "://" not in cleaned:
        cleaned = "https://" + cleaned
    return registrable_domain(cleaned)


def _website(value) -> str:
    """Require an http(s) website."""
    return _http_url(value, "Enter a website that starts with http:// or https://.")


def _http_url(value, message: str) -> str:
    """Return a stripped URL or raise."""
    url = _clean(value)
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise BrandCreateError(message)
    return url


def _strings(raw) -> list[str]:
    """Split a list or a comma/newline separated string into cleaned values."""
    if raw is None:
        return []
    if isinstance(raw, str):
        parts = re.split(r"[\n,]", raw)
        return [_clean(item) for item in parts if _clean(item)]
    values = []
    for item in raw:
        if isinstance(item, dict):
            values.append(_clean(item.get("url") or item.get("query") or item.get("party")))
        else:
            values.append(_clean(item))
    return [item for item in values if item]


def _unique(values: list[str]) -> list[str]:
    """Keep first occurrence of each folded value."""
    seen: set[str] = set()
    out: list[str] = []
    for item in values:
        key = fold(item)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(item)
    return out


def _slug(value: str) -> str:
    """Brand id fragment from a display name."""
    slug = re.sub(r"[^a-z0-9]+", "_", fold(value)).strip("_")
    return slug or "brand"


def _required(value, message: str) -> str:
    """Non-empty cleaned string."""
    cleaned = _clean(value)
    if not cleaned:
        raise BrandCreateError(message)
    return cleaned


def _clean(value) -> str:
    """Strip and collapse internal whitespace."""
    return " ".join(str(value or "").split())


def _toml_string(value: str) -> str:
    """Quote a TOML basic string."""
    escaped = value.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


def _atomic_write(path: Path, text: str) -> None:
    """Write a sibling temp file and replace the target."""
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(text)
    temporary.replace(path)


def brand_from_record(record: dict) -> Brand:
    """Build a Brand dataclass from an add_brand or update_brand record."""
    return Brand(
        brand_id=record["brand_id"],
        legal_name=record["legal_name"],
        canonical_name=record["canonical_name"],
        website=record["website"],
        tier=record["tier"],
        strong_aliases=record["strong_aliases"],
        weak_aliases=record["weak_aliases"],
        domains=record["domains"],
        negative_names=record["negative_names"],
        negative_domains=record["negative_domains"],
        subsidiary_names=record["subsidiary_names"],
    )
