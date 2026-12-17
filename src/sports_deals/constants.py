"""Public claim columns and the enumerations the hand-in is allowed to use."""

from __future__ import annotations

BRAND_VALUES = (
    "Nike, Inc.",
    "Raley's",
    "Sierra Nevada Corporation",
)

DEAL_TYPES = (
    "team sponsorship",
    "league sponsorship",
    "event sponsorship",
    "venue sponsorship",
    "naming rights",
    "kit or apparel",
    "official supplier",
)

HOLD_REASONS = (
    "quote_not_on_page",
    "wrong_entity",
    "out_of_scope",
    "party_not_in_quote",
    "ambiguous_party",
    "weak_source",
    "unreadable",
    "missing_quote",
    "type_not_established",
)

PUBLIC_COLUMNS = [
    "brand",
    "other_party",
    "deal_type",
    "start_date",
    "end_date",
    "fee",
    "source_url",
    "quoted_line",
    "confidence",
    "confidence_reason",
    "status",
    "claim_id",
    "cluster_id",
    "claim_action",
    "resolution",
    "resolution_reason",
    "held_reason",
]

SCHEMA_VERSION = "1.0.0"
PROMPT_VERSION = "extract-v1"
RUBRIC_VERSION = "judge-v1"
