# Evaluation

Generated 2026-12-18T13:38:32Z.

## Labelled set

The gold file `data/eval/gold.jsonl` is missing. The set is unlabelled. No precision number is invented. Hold counts are still published.

## Holds by reason

- `quote_not_on_page`: 0
- `wrong_entity`: 12
- `out_of_scope`: 3
- `party_not_in_quote`: 28
- `ambiguous_party`: 1
- `weak_source`: 24
- `unreadable`: 6
- `missing_quote`: 0
- `type_not_established`: 0

## Coverage method

Raley's and Sierra Nevada Corporation are scored against the short checklist in `config/discovery.json`. Nike has no recall percentage. Tavily queries, skipped queries, pages, and unspent budget are in `data/coverage.json`.

Correction clusters found: 1.

## Judge

Rubric `judge-v1`. The judge was not run because the human gold file is missing.

## Cost

Estimated total USD 0.194136. See `data/cost.json`.
