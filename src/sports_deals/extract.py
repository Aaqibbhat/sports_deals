"""Rule extraction. The model may add proposals later; it does not verify them."""

from __future__ import annotations

import json

from sports_deals.facts import (
    claim_action,
    infer_deal_type,
    is_athlete_endorsement,
    map_deal_type,
)
from sports_deals.keywords import hinted_deal_type, sentence_has_sponsorship_cue
from sports_deals.registry import Registry, brand_mention, choose_entity, match_entities
from sports_deals.textutil import sentences


def proposals_from_text(text: str, url: str, registry: Registry, limit: int = 40) -> list[dict]:
    """Return rule-based claim proposals from sponsorship-cue sentences on the page."""
    found: list[dict] = []
    seen: set[str] = set()
    for sentence in sentences(text):
        if not sentence_has_sponsorship_cue(sentence):
            continue
        for brand in registry.brands:
            mention = brand_mention(brand, sentence)
            if mention is None:
                continue
            key = (brand.legal_name, sentence.casefold())
            if key in seen:
                continue
            seen.add(key)
            found.append(_proposal(sentence, url, brand.legal_name, registry, mention))
            if len(found) >= limit:
                return found
    return found


def _proposal(sentence: str, url: str, legal_name: str, registry: Registry, mention: str) -> dict:
    """Build one rules proposal dict from a single sentence and brand mention result."""
    entities = match_entities(sentence, registry)
    entity = choose_entity(sentence, entities)
    ambiguous = len(entities) > 1 and entity is None
    entity_type = entity.entity_type if entity else ""
    deal_type = infer_deal_type(sentence, entity_type) or hinted_deal_type(sentence, entity_type)
    forced = ""
    if mention == "wrong_entity":
        forced = "wrong_entity"
    elif is_athlete_endorsement(sentence, entity_type):
        forced = "out_of_scope"
        deal_type = ""
    return {
        "brand": legal_name,
        "other_party": "" if ambiguous or entity is None else entity.canonical_name,
        "deal_type": deal_type,
        "start_date": "",
        "end_date": "",
        "fee": "",
        "source_url": url,
        "quoted_line": sentence,
        "claim_action": claim_action(sentence),
        "entity_id": "" if entity is None else entity.entity_id,
        "entity_type": entity_type,
        "sport": "" if entity is None else entity.sport,
        "ambiguous": ambiguous,
        "forced_hold": forced,
        "extractor": "rules",
    }


def llm_proposals(text: str, url: str, registry: Registry, meter: dict) -> list[dict]:
    """Ask a model for proposals. The quote is a sentence we already extracted.

    No key, no client, or a provider error returns nothing and leaves the rules in place.
    """
    from sports_deals.settings import openai_key, prices

    key = openai_key()
    if not key:
        meter["llm_skipped"] = meter.get("llm_skipped", 0) + 1
        return []
    try:
        from openai import OpenAI
    except ImportError:
        meter["llm_skipped"] = meter.get("llm_skipped", 0) + 1
        meter["llm_note"] = "openai package is not installed"
        return []

    indexed = []
    for index, sentence in enumerate(sentences(text)):
        if sentence_has_sponsorship_cue(sentence):
            indexed.append((index, sentence))
    if not indexed:
        return []
    indexed = indexed[:30]
    payload = "\n".join(f"[{index}] {sentence}" for index, sentence in indexed)
    brands = ", ".join(brand.legal_name for brand in registry.brands)
    schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "proposals": {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "sentence_index": {"type": "integer"},
                        "brand": {"type": "string"},
                        "deal_type": {"type": "string"},
                        "counterparty": {"type": "string"},
                    },
                    "required": [
                        "sentence_index",
                        "brand",
                        "deal_type",
                        "counterparty",
                    ],
                },
            }
        },
        "required": ["proposals"],
    }
    model = prices()["openai"]["model"]
    client = OpenAI(api_key=key)
    response = client.chat.completions.create(
        model=model,
        temperature=0,
        messages=[
            {
                "role": "system",
                "content": (
                    "You propose sports sponsorship claims. You must cite a sentence_index from the list. "
                    "Do not write a quote. Brands may only be: "
                    + brands
                    + ". deal_type must be one of: team sponsorship, league sponsorship, event sponsorship, "
                    "venue sponsorship, naming rights, kit or apparel, official supplier, or blank. "
                    "Individual athlete endorsements are not proposals."
                ),
            },
            {"role": "user", "content": payload},
        ],
        response_format={
            "type": "json_schema",
            "json_schema": {"name": "proposals", "strict": True, "schema": schema},
        },
    )
    usage = response.usage
    meter["input_tokens"] = meter.get("input_tokens", 0) + getattr(usage, "prompt_tokens", 0)
    meter["output_tokens"] = meter.get("output_tokens", 0) + getattr(usage, "completion_tokens", 0)
    meter["pages_sent_to_model"] = meter.get("pages_sent_to_model", 0) + 1
    by_index = dict(indexed)
    raw = json.loads(response.choices[0].message.content or "{}")
    proposals = []
    for item in raw.get("proposals", []):
        sentence = by_index.get(item.get("sentence_index"))
        if not sentence:
            continue
        brand = registry.brand_by_legal(item.get("brand", ""))
        if brand is None:
            continue
        deal_type = map_deal_type(item.get("deal_type") or "")
        proposals.append(
            {
                "brand": brand.legal_name,
                "other_party": item.get("counterparty") or "",
                "deal_type": deal_type,
                "start_date": "",
                "end_date": "",
                "fee": "",
                "source_url": url,
                "quoted_line": sentence,
                "claim_action": claim_action(sentence),
                "entity_id": "",
                "entity_type": "",
                "sport": "",
                "ambiguous": False,
                "forced_hold": "",
                "extractor": "llm",
            }
        )
    return proposals
