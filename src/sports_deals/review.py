"""Human review. A decision is appended. It cannot verify a claim the gates reject."""

from __future__ import annotations

import json

from sports_deals.cluster import finalize
from sports_deals.gates import apply_gates
from sports_deals.ledger import append_jsonl, latest_by_id, read_jsonl
from sports_deals.publish import write_brand_exports, write_handin
from sports_deals.registry import load_registry
from sports_deals.settings import snapshot_dir
from sports_deals.store import audit_log, engine, one, review_cases, review_decisions


class ReviewError(Exception):
    """Review action failed; carries an HTTP status and a public message."""

    def __init__(self, status_code: int, message: str):
        """Store the HTTP status and message for the API error body."""
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def act(
    review_id: str,
    action: str,
    actor: str,
    reason: str = "",
    edits: dict | None = None,
    version: int | None = None,
) -> dict:
    """Apply a review action. Approve paths re-run gates and cannot force a verify."""
    case = one(
        "SELECT * FROM review_cases WHERE review_id = :review_id",
        {"review_id": review_id},
    )
    if case is None:
        raise ReviewError(404, "Review case not found.")
    if version is not None and int(case["version"]) != int(version):
        raise ReviewError(409, "The review case changed. Reload it and try again.")
    claim = _claim(case["claim_id"])
    if claim is None:
        raise ReviewError(404, "Claim not found.")
    before = dict(claim)
    if action == "assign":
        _update_case(
            case,
            status=case["status"],
            assignee=edits.get("assignee", "") if edits else "",
            actor=actor,
            action=action,
            before=before,
            after=before,
            reason=reason,
        )
        return {"review_id": review_id, "status": case["status"]}
    if action == "defer":
        _update_case(
            case,
            status="deferred",
            assignee=case["assignee"],
            actor=actor,
            action=action,
            before=before,
            after=before,
            reason=reason,
        )
        return {"review_id": review_id, "status": "deferred"}
    if action == "escalate":
        _update_case(
            case,
            status="escalated",
            assignee=case["assignee"],
            actor=actor,
            action=action,
            before=before,
            after=before,
            reason=reason,
        )
        return {"review_id": review_id, "status": "escalated"}
    if action == "reject":
        _update_case(
            case,
            status="rejected",
            assignee=case["assignee"],
            actor=actor,
            action=action,
            before=before,
            after=before,
            reason=reason or "Rejected as unsupported.",
        )
        return {"review_id": review_id, "status": "rejected"}
    if action not in {"approve", "edit-and-approve"}:
        raise ReviewError(400, "Unknown review action.")
    revised = dict(claim)
    for field in (
        "other_party",
        "deal_type",
        "start_date",
        "end_date",
        "fee",
        "quoted_line",
    ):
        if edits and field in edits and edits[field] is not None:
            revised[field] = edits[field]
    page = _page_text(revised["source_url"])
    if not page:
        raise ReviewError(
            422,
            "The fetched page is not on disk, so the quote cannot be checked again.",
        )
    gated = apply_gates(revised, page, load_registry())
    if gated["status"] != "verified":
        raise ReviewError(422, f"Gates still hold this claim: {gated['held_reason']}.")
    gated["observed_at"] = claim.get("observed_at") or gated.get("observed_at")
    gated["extractor"] = claim.get("extractor") or "review"
    append_jsonl("claims.jsonl", [gated])
    _republish()
    _update_case(
        case,
        status="approved",
        assignee=case["assignee"],
        actor=actor,
        action=action,
        before=before,
        after=gated,
        reason=reason or "Approved after the gates passed.",
    )
    return {"review_id": review_id, "status": "approved", "claim_id": gated["claim_id"]}


def _claim(claim_id: str) -> dict | None:
    """Load the latest claim payload from the ledger or SQLite."""
    for claim in latest_by_id(read_jsonl("claims.jsonl"), "claim_id"):
        if claim["claim_id"] == claim_id:
            return claim
    row = one(
        "SELECT payload_json FROM claims WHERE claim_id = :claim_id",
        {"claim_id": claim_id},
    )
    if row and row.get("payload_json"):
        return json.loads(row["payload_json"])
    return None


def _page_text(url: str) -> str:
    """Reload snapshot text for a source URL so gates can run again."""
    source = one(
        "SELECT content_hash FROM sources WHERE canonical_url = :url OR url = :url ORDER BY last_fetched DESC LIMIT 1",
        {"url": url},
    )
    if not source or not source.get("content_hash"):
        return ""
    path = snapshot_dir() / f"{source['content_hash']}.txt"
    if not path.exists():
        return ""
    return path.read_text(encoding="utf-8")


def _republish() -> None:
    """Recluster claims and rewrite hand-in files, brand exports, and SQLite."""
    registry = load_registry()
    claims = latest_by_id(read_jsonl("claims.jsonl"), "claim_id")
    finalize(claims, registry)
    write_handin(claims)
    write_brand_exports(claims, registry)
    from sports_deals.store import sync_run

    sync_run(
        claims,
        [],
        {
            "run_id": "review",
            "kind": "review",
            "status": "succeeded",
            "started_at": "",
            "finished_at": _stamp(),
            "errors": {},
            "verified": 0,
        },
        registry,
    )


def _stamp() -> str:
    """Return the current UTC timestamp for review decisions."""
    from datetime import UTC, datetime

    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _update_case(
    case: dict,
    status: str,
    assignee: str,
    actor: str,
    action: str,
    before: dict,
    after: dict,
    reason: str,
) -> None:
    """Persist a review decision and bump the case version."""
    from sqlalchemy import update

    decision_id = f"dec_{case['review_id']}_{case['version']}"
    with engine().begin() as conn:
        conn.execute(
            update(review_cases)
            .where(review_cases.c.review_id == case["review_id"])
            .values(
                status=status,
                assignee=assignee,
                version=int(case["version"]) + 1,
                reason=reason,
            )
        )
        conn.execute(
            review_decisions.insert().values(
                decision_id=decision_id,
                review_id=case["review_id"],
                action=action,
                actor=actor,
                reason=reason,
                before_json=json.dumps(before),
                after_json=json.dumps(after),
                created_at=_stamp(),
            )
        )
        conn.execute(
            audit_log.insert().values(
                audit_id=f"aud_{decision_id}",
                actor=actor,
                action=action,
                subject=case["review_id"],
                before_json=json.dumps(before),
                after_json=json.dumps(after),
                created_at=_stamp(),
            )
        )
