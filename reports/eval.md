# Evaluation

Generated 2026-12-17T21:35:54Z.

## Labelled set

The gold file `data/eval/gold.jsonl` is missing. The set is unlabelled. No precision number is invented. Hold counts are still published.

## Holds by reason

- `quote_not_on_page`: 0
- `wrong_entity`: 7
- `out_of_scope`: 4
- `party_not_in_quote`: 59
- `ambiguous_party`: 0
- `weak_source`: 24
- `unreadable`: 26
- `missing_quote`: 0
- `type_not_established`: 0

## Coverage method

Raley's and Sierra Nevada Corporation are scored against the short checklist in `config/discovery.json`. Nike has no recall percentage. Tavily queries, skipped queries, pages, and unspent budget are in `data/coverage.json`.

Correction clusters found: 1.

## Judge

Rubric `judge-v1`. The judge was not run because the human gold file is missing.

## Cost

Estimated total USD 0.048. See `data/cost.json`.
