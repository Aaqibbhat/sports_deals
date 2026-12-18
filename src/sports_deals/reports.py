"""Coverage, depth, cost, and the evaluation report. Numbers are measured, not assumed."""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, datetime

from sports_deals.constants import HOLD_REASONS, RUBRIC_VERSION
from sports_deals.discover import load_discovery
from sports_deals.registry import load_registry
from sports_deals.settings import data_dir, prices, reports_dir
from sports_deals.textutil import fold, mentions

_LEGACY_DISCOVERY_KEYS = {
    "tavily_run": "brave_run",
    "tavily_skipped": "brave_skipped",
}


def _discovery_count(run: dict, brand: str, key: str) -> int:
    """Read a per-brand discovery counter, accepting legacy Brave field names."""
    bucket = run["discovery"]["by_brand"].get(brand, {})
    if key in bucket:
        return bucket[key]
    legacy = _LEGACY_DISCOVERY_KEYS.get(key)
    if legacy:
        return bucket.get(legacy, 0)
    return 0


def write_reports(claims: list[dict], run: dict) -> None:
    """Write coverage.json, cost.json, and reports/eval.md for this run."""
    coverage = build_coverage(claims, run)
    cost = build_cost(run)
    (data_dir() / "coverage.json").write_text(json.dumps(coverage, indent=2) + "\n")
    (data_dir() / "cost.json").write_text(json.dumps(cost, indent=2) + "\n")
    (reports_dir() / "eval.md").write_text(build_eval(claims, coverage, cost))


def build_coverage(claims: list[dict], run: dict) -> dict:
    """Build the coverage report: checklist recall, holds, Tavily/RSS counts, EDGAR."""
    checklist = load_discovery()["checklist"]
    held = Counter(claim["held_reason"] for claim in claims if claim["status"] == "held")
    brands = {}
    for brand in load_registry().brands:
        legal = brand.legal_name
        rows = [claim for claim in claims if claim["brand"] == legal]
        verified = [claim for claim in rows if claim["status"] == "verified"]
        expected = [item for item in checklist if item["brand"] == legal]
        matched = []
        for item in expected:
            hit = any(
                claim["status"] == "verified"
                and mentions(claim["other_party"], item["party"])
                and claim["deal_type"] == item["deal_type"]
                for claim in rows
            )
            matched.append({**item, "found": hit})
        entry = {
            "claims": len(rows),
            "verified": len(verified),
            "held_by_reason": dict(
                Counter(claim["held_reason"] for claim in rows if claim["status"] == "held")
            ),
            "deals_found": sorted(
                {claim["other_party"] for claim in verified if claim["other_party"]}
            ),
            "tavily_queries_run": _discovery_count(run, legal, "tavily_run"),
            "tavily_queries_skipped": _discovery_count(run, legal, "tavily_skipped"),
            "rss_reads": run["discovery"]["by_brand"].get(legal, {}).get("rss_reads", 0),
            "pages_fetched": run["pages"].get(legal, {}).get("fetched", 0),
            "pages_unreadable": run["pages"].get(legal, {}).get("unreadable", 0),
        }
        if expected:
            found = sum(1 for item in matched if item["found"])
            entry["expected_checklist"] = matched
            entry["checklist_recall"] = round(found / len(matched), 3)
            entry["recall_method"] = (
                "Verified claims matched to the short expected-deal checklist in config/discovery.json."
            )
        else:
            entry["checklist_recall"] = None
            if legal == "Nike, Inc.":
                entry["recall_method"] = (
                    "Nike is not given a recall percentage. The Wikipedia sponsorship list is a seed and a checklist, "
                    "not a finished dataset. Athlete lines are held as out_of_scope."
                )
            else:
                entry["recall_method"] = (
                    "No expected-deal checklist is configured for this brand, so recall is not scored."
                )
        brands[legal] = entry
    corrections = _corrections(claims)
    return {
        "generated_at": _now(),
        "method": "Counts come from pages this run fetched. A missing correction is reported, not invented.",
        "held_by_reason": {reason: held.get(reason, 0) for reason in HOLD_REASONS},
        "brands": brands,
        "corrections": corrections,
        "edgar": run["discovery"].get("edgar", {}),
        "notes": run["discovery"].get("notes", []),
        "budget_unspent_usd": run["cost"]["budget_unspent_usd"],
        "depth": depth(claims),
    }


def depth(claims: list[dict]) -> dict:
    """Share of verified rows that fill party, type, quote, URL, dates, and fee."""
    verified = [claim for claim in claims if claim["status"] == "verified"]
    fields = [
        "other_party",
        "deal_type",
        "quoted_line",
        "source_url",
        "start_date",
        "end_date",
        "fee",
    ]
    shares = {}
    for field in fields:
        filled = sum(1 for claim in verified if claim.get(field))
        shares[field] = round(filled / len(verified), 3) if verified else None
    return {
        "verified_rows": len(verified),
        "share_filled": shares,
        "note": "A blank date or a blank fee is unknown, not a failure, when the quote does not state it.",
    }


def build_cost(run: dict) -> dict:
    """Return the cost payload already estimated by the pipeline run."""
    return {
        "generated_at": _now(),
        "currency": "USD",
        "prices_source": "config/prices.toml",
        "note": "USD is estimated from config/prices.toml. It is not an invoice.",
        "totals": run["cost"],
        "by_brand": run["cost_by_brand"],
        "by_step": run["cost_by_step"],
    }


def build_eval(claims: list[dict], coverage: dict, cost: dict) -> str:
    """Render the evaluation markdown, including gold precision when labels exist."""
    gold_path = data_dir() / "eval" / "gold.jsonl"
    labelled = _read_gold(gold_path)
    held = coverage["held_by_reason"]
    accuracy = _accuracy(claims, labelled)
    judge = run_judge(claims, labelled)
    lines = [
        "# Evaluation",
        "",
        f"Generated {coverage['generated_at']}.",
        "",
        "## Labelled set",
        "",
    ]
    if not labelled:
        lines.append(
            "The gold file `data/eval/gold.jsonl` is missing. The set is unlabelled. "
            "No precision number is invented. Hold counts are still published."
        )
    else:
        lines.append(f"Human gold file: `data/eval/gold.jsonl`, {len(labelled)} labelled claims.")
        lines.append("")
        lines.append("## Accuracy")
        lines.append("")
        lines.append(
            "Accuracy is precision of verified rows against that human file. "
            "A verified row is correct only when the human said it should be verified and the field marks pass. "
            "The judge does not decide this number."
        )
        lines.append("")
        lines.append(f"Labelled verified rows in this run: {accuracy['labelled_verified']}.")
        lines.append(f"Precision: {accuracy['precision']}.")
        lines.append(f"Field marks: {json.dumps(accuracy['fields'])}.")
    lines.extend(["", "## Holds by reason", ""])
    for reason, count in held.items():
        lines.append(f"- `{reason}`: {count}")
    lines.extend(
        [
            "",
            "## Coverage method",
            "",
            (
                "Brands with a checklist in `config/discovery.json` are scored against it. "
                "Nike has no recall percentage. Brands without a checklist are not scored. "
                "Tavily queries, skipped queries, pages, and unspent budget are in "
                "`data/coverage.json`."
            ),
            "",
            f"Correction clusters found: {len(coverage['corrections'])}.",
            "",
            "## Judge",
            "",
            f"Rubric `{RUBRIC_VERSION}`. {judge['summary']}",
            "",
            "## Cost",
            "",
            f"Estimated total USD {cost['totals']['estimated_usd']}. See `data/cost.json`.",
            "",
        ]
    )
    return "\n".join(lines)


def _accuracy(claims: list[dict], labelled: dict[str, dict]) -> dict:
    """Compare verified claims to the human gold file without inventing a score."""
    if not labelled:
        return {"precision": None, "labelled_verified": 0, "fields": {}}
    fields = [
        "brand",
        "other_party",
        "deal_type",
        "start_date",
        "end_date",
        "fee",
        "quoted_line",
    ]
    verified = [
        claim for claim in claims if claim["status"] == "verified" and claim["claim_id"] in labelled
    ]
    field_hits = {field: 0 for field in fields}
    correct = 0
    for claim in verified:
        gold = labelled[claim["claim_id"]]
        marks = gold.get("fields") or {}
        ok = gold.get("should_status") == "verified" and all(
            marks.get(field, False) for field in fields
        )
        if ok:
            correct += 1
        for field in fields:
            if marks.get(field):
                field_hits[field] += 1
    precision = round(correct / len(verified), 3) if verified else None
    return {
        "precision": precision,
        "labelled_verified": len(verified),
        "fields": field_hits,
        "correct": correct,
    }


def run_judge(claims: list[dict], labelled: dict[str, dict]) -> dict:
    """Optional model judge against gold labels. Does not verify claims."""
    from sports_deals.settings import openai_key

    if not labelled:
        return {
            "ran": False,
            "summary": "The judge was not run because the human gold file is missing.",
        }
    if not openai_key():
        return {
            "ran": False,
            "summary": "The judge was not run because OPENAI_API_KEY is not set. Agreement with the human labels is not invented.",
        }
    try:
        from openai import OpenAI
    except ImportError:
        return {
            "ran": False,
            "summary": "The judge was not run because the openai package is not installed.",
        }
    model = prices()["openai"]["model"]
    client = OpenAI(api_key=openai_key())
    agreements = 0
    judged = 0
    sample = [claim for claim in claims if claim["claim_id"] in labelled][:40]
    for claim in sample:
        prompt = {
            "quote": claim["quoted_line"],
            "brand": claim["brand"],
            "other_party": claim["other_party"],
            "deal_type": claim["deal_type"],
            "start_date": claim["start_date"],
            "end_date": claim["end_date"],
            "fee": claim["fee"],
        }
        response = client.chat.completions.create(
            model=model,
            temperature=0,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Score whether the quote supports every filled field. "
                        'Reply with JSON {"supported": true or false}. Do not approve a row.'
                    ),
                },
                {"role": "user", "content": json.dumps(prompt)},
            ],
            response_format={"type": "json_object"},
        )
        raw = json.loads(response.choices[0].message.content or "{}")
        human_verified = labelled[claim["claim_id"]].get("should_status") == "verified"
        if bool(raw.get("supported")) == human_verified:
            agreements += 1
        judged += 1
    rate = round(agreements / judged, 3) if judged else None
    path = data_dir() / "eval" / "judge.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "model": model,
                "prompt_version": "extract-v1",
                "rubric_version": RUBRIC_VERSION,
                "judged": judged,
                "agreement": rate,
            },
            indent=2,
        )
        + "\n"
    )
    return {
        "ran": True,
        "summary": f"Judge model `{model}` agreed with the human labels on {agreements} of {judged} labelled claims ({rate}).",
    }


def _corrections(claims: list[dict]) -> list[dict]:
    """Find clusters where a later verified claim corrects an earlier end date."""
    clusters: dict[str, list[dict]] = {}
    for claim in claims:
        clusters.setdefault(claim["cluster_id"], []).append(claim)
    found = []
    for cluster_id, rows in clusters.items():
        winner = next(
            (row for row in rows if row["resolution"] == "winner" and row["status"] == "verified"),
            None,
        )
        if winner is None:
            continue
        older = [
            row
            for row in rows
            if row["claim_id"] != winner["claim_id"]
            and row["resolution"] == "superseded"
            and row["end_date"]
            and row["end_date"] != winner["end_date"]
        ]
        if older and winner.get("end_date"):
            found.append(
                {
                    "cluster_id": cluster_id,
                    "brand": winner["brand"],
                    "other_party": winner["other_party"],
                    "deal_type": winner["deal_type"],
                    "winner_claim_id": winner["claim_id"],
                    "winner_end_date": winner["end_date"],
                    "earlier_claim_ids": [row["claim_id"] for row in older],
                    "earlier_end_dates": [row["end_date"] for row in older],
                }
            )
    return found


def _read_gold(path) -> dict[str, dict]:
    """Load gold.jsonl keyed by claim_id, or an empty dict if the file is missing."""
    if not path.exists():
        return {}
    rows = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            item = json.loads(line)
            rows[item["claim_id"]] = item
    return rows


def _now() -> str:
    """Return the current UTC timestamp for report headers."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def mentions_party(party: str, expected: str) -> bool:
    """Return whether a found party name matches the expected checklist party."""
    return mentions(party, expected) or fold(expected) in fold(party)
