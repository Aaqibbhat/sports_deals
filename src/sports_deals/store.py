"""Relational store. SQLite is the default. Postgres uses the same tables."""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import UTC, datetime

from sqlalchemy import (
    Column,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    select,
    text,
)
from sqlalchemy.engine import Engine

from sports_deals.cluster import cluster_confidence_detail
from sports_deals.constants import SCHEMA_VERSION
from sports_deals.settings import database_url, secret

metadata = MetaData()

users = Table(
    "users",
    metadata,
    Column("user_id", String, primary_key=True),
    Column("email", String, unique=True),
    Column("name", String),
    Column("role", String),
    Column("password_hash", String),
)

brands = Table(
    "brands",
    metadata,
    Column("brand_id", String, primary_key=True),
    Column("legal_name", String),
    Column("canonical_name", String),
    Column("website", String),
    Column("status", String),
    Column("tier", String),
)

entities = Table(
    "entities",
    metadata,
    Column("entity_id", String, primary_key=True),
    Column("canonical_name", String),
    Column("entity_type", String),
    Column("sport", String),
    Column("country", String),
    Column("status", String),
)

sources = Table(
    "sources",
    metadata,
    Column("source_id", String, primary_key=True),
    Column("url", Text),
    Column("canonical_url", Text),
    Column("publisher", String),
    Column("source_type", String),
    Column("content_hash", String),
    Column("etag", String),
    Column("last_modified", String),
    Column("http_status", Integer),
    Column("fetch_status", String),
    Column("last_fetched", String),
    Column("brand_legal_name", String),
    Column("document_version", Integer),
)

deals = Table(
    "deals",
    metadata,
    Column("deal_id", String, primary_key=True),
    Column("brand_id", String),
    Column("brand_legal_name", String),
    Column("counterparty_entity_id", String),
    Column("counterparty_name", String),
    Column("entity_type", String),
    Column("sport", String),
    Column("deal_category", String),
    Column("current_status", String),
    Column("verification_status", String),
    Column("confidence", String),
    Column("confidence_reason", Text),
)

claims = Table(
    "claims",
    metadata,
    Column("claim_id", String, primary_key=True),
    Column("cluster_id", String),
    Column("brand", String),
    Column("other_party", String),
    Column("deal_type", String),
    Column("start_date", String),
    Column("end_date", String),
    Column("fee", String),
    Column("source_url", Text),
    Column("quoted_line", Text),
    Column("confidence", String),
    Column("confidence_reason", Text),
    Column("status", String),
    Column("claim_action", String),
    Column("resolution", String),
    Column("resolution_reason", Text),
    Column("held_reason", String),
    Column("entity_id", String),
    Column("entity_type", String),
    Column("sport", String),
    Column("observed_at", String),
    Column("extractor", String),
    Column("payload_json", Text),
)

review_cases = Table(
    "review_cases",
    metadata,
    Column("review_id", String, primary_key=True),
    Column("claim_id", String),
    Column("deal_id", String),
    Column("queue", String),
    Column("status", String),
    Column("priority", String),
    Column("assignee", String),
    Column("version", Integer),
    Column("reason", Text),
    Column("created_at", String),
)

review_decisions = Table(
    "review_decisions",
    metadata,
    Column("decision_id", String, primary_key=True),
    Column("review_id", String),
    Column("action", String),
    Column("actor", String),
    Column("reason", Text),
    Column("before_json", Text),
    Column("after_json", Text),
    Column("created_at", String),
)

pipeline_runs = Table(
    "pipeline_runs",
    metadata,
    Column("run_id", String, primary_key=True),
    Column("kind", String),
    Column("status", String),
    Column("started_at", String),
    Column("finished_at", String),
    Column("stats_json", Text),
)

schedules = Table(
    "schedules",
    metadata,
    Column("schedule_id", String, primary_key=True),
    Column("name", String),
    Column("cadence", String),
    Column("paused", Integer),
    Column("next_run", String),
    Column("cron", String),
    Column("timezone", String),
    Column("last_run", String),
    Column("command", String),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("audit_id", String, primary_key=True),
    Column("actor", String),
    Column("action", String),
    Column("subject", String),
    Column("before_json", Text),
    Column("after_json", Text),
    Column("created_at", String),
)

brand_refresh_state = Table(
    "brand_refresh_state",
    metadata,
    Column("brand_id", String, primary_key=True),
    Column("watermark", String),
    Column("last_success", String),
    Column("last_error", Text),
)

export_versions = Table(
    "export_versions",
    metadata,
    Column("export_id", String, primary_key=True),
    Column("brand_id", String),
    Column("path", Text),
    Column("schema_version", String),
    Column("generated_at", String),
)

idempotency_keys = Table(
    "idempotency_keys",
    metadata,
    Column("key", String, primary_key=True),
    Column("response_json", Text),
    Column("created_at", String),
)

_ENGINE: Engine | None = None


def _ensure_deals_columns(db: Engine) -> None:
    """Add newer deals columns on SQLite startup."""
    additions = {"confidence": "TEXT", "confidence_reason": "TEXT"}
    with db.begin() as conn:
        present = _column_names(conn, "deals")
        for name, kind in additions.items():
            if name not in present:
                conn.execute(text(f"ALTER TABLE deals ADD COLUMN {name} {kind}"))
    _backfill_deal_confidence(db)


def _ensure_claims_columns(db: Engine) -> None:
    """Add newer claims columns on SQLite startup."""
    additions = {"confidence_reason": "TEXT"}
    with db.begin() as conn:
        present = _column_names(conn, "claims")
        for name, kind in additions.items():
            if name not in present:
                conn.execute(text(f"ALTER TABLE claims ADD COLUMN {name} {kind}"))
    _backfill_claim_confidence_reason(db)


def _claims_from_payload(conn, deal_id: str) -> list[dict]:
    """Flatten claim JSON stored on a deal row."""
    rows = conn.execute(
        text("SELECT payload_json FROM claims WHERE cluster_id = :deal_id"),
        {"deal_id": deal_id},
    ).fetchall()
    loaded: list[dict] = []
    for row in rows:
        if not row[0]:
            continue
        loaded.append(json.loads(row[0]))
    return loaded


def _backfill_claim_confidence_reason(db: Engine) -> None:
    """Fill confidence_reason on legacy claims."""
    with db.begin() as conn:
        claim_ids = [
            row[0]
            for row in conn.execute(
                text(
                    "SELECT claim_id FROM claims WHERE confidence_reason IS NULL OR confidence_reason = ''"
                )
            )
        ]
        for claim_id in claim_ids:
            row = conn.execute(
                text("SELECT payload_json FROM claims WHERE claim_id = :claim_id"),
                {"claim_id": claim_id},
            ).first()
            if not row or not row[0]:
                continue
            claim = json.loads(row[0])
            reason = claim.get("confidence_reason") or ""
            if not reason:
                level = claim.get("confidence") or "low"
                reason = (
                    f"{level.capitalize()}: re-run the pipeline to refresh confidence heuristics."
                )
            conn.execute(
                text("UPDATE claims SET confidence_reason = :reason WHERE claim_id = :claim_id"),
                {"reason": reason, "claim_id": claim_id},
            )


def _backfill_deal_confidence(db: Engine) -> None:
    """Fill confidence fields on legacy deals."""
    with db.begin() as conn:
        deal_ids = [
            row[0]
            for row in conn.execute(
                text(
                    "SELECT deal_id FROM deals "
                    "WHERE confidence IS NULL OR confidence = '' "
                    "OR confidence_reason IS NULL OR confidence_reason = ''"
                )
            )
        ]
        for deal_id in deal_ids:
            claims = _claims_from_payload(conn, deal_id)
            if claims:
                level, reason = cluster_confidence_detail(claims)
            else:
                level, reason = "low", "Low: no claims stored for this deal."
            conn.execute(
                text(
                    "UPDATE deals SET confidence = :confidence, confidence_reason = :reason "
                    "WHERE deal_id = :deal_id"
                ),
                {"confidence": level, "reason": reason, "deal_id": deal_id},
            )


def _ensure_schedule_columns(db: Engine) -> None:
    """Existing databases were created before cron fields existed."""
    additions = {
        "cron": "TEXT",
        "timezone": "TEXT",
        "last_run": "TEXT",
        "command": "TEXT",
    }
    with db.begin() as conn:
        present = _column_names(conn, "schedules")
        for name, kind in additions.items():
            if name not in present:
                conn.execute(text(f"ALTER TABLE schedules ADD COLUMN {name} {kind}"))


def _column_names(conn, table: str) -> set[str]:
    """List column names for a SQLite table."""
    if conn.dialect.name == "sqlite":
        rows = conn.execute(text(f"PRAGMA table_info({table})"))
        return {row[1] for row in rows}
    result = conn.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_name = :table"),
        {"table": table},
    )
    return {row[0] for row in result}


def engine() -> Engine:
    """Return the shared SQLAlchemy engine and load registry brands on first open."""
    global _ENGINE
    if _ENGINE is None:
        url = database_url()
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        _ENGINE = create_engine(url, future=True, connect_args=connect_args)
        metadata.create_all(_ENGINE)
        _ensure_schedule_columns(_ENGINE)
        _ensure_deals_columns(_ENGINE)
        _ensure_claims_columns(_ENGINE)
        _seed(_ENGINE)
        upsert_registry_brands()
    return _ENGINE


def reset_engine() -> None:
    """Dispose the engine so a new DB file can be opened."""
    global _ENGINE
    if _ENGINE is not None:
        _ENGINE.dispose()
    _ENGINE = None


_PIPELINE_TABLES = (
    "review_decisions",
    "review_cases",
    "claims",
    "deals",
    "sources",
    "entities",
    "brands",
    "pipeline_runs",
    "export_versions",
    "brand_refresh_state",
    "idempotency_keys",
    "audit_log",
)


def clear_pipeline_data() -> None:
    """Remove deals, claims, and run history. Keeps users and schedules."""
    db = engine()
    with db.begin() as conn:
        for table in _PIPELINE_TABLES:
            conn.execute(text(f"DELETE FROM {table}"))
    upsert_registry_brands()


def reset_admin_login() -> str:
    """Ensure admin@localhost exists with role admin and the env admin password."""
    email = "admin@localhost"
    password = os.environ.get("SPORTS_DEALS_ADMIN_PASSWORD", "changeme")
    hashed = hash_password(password)
    db = engine()
    with db.begin() as conn:
        row = conn.execute(select(users.c.user_id).where(users.c.email == email)).first()
        if row is None:
            conn.execute(
                users.insert().values(
                    user_id="user_admin",
                    email=email,
                    name="Admin",
                    role="admin",
                    password_hash=hashed,
                )
            )
        else:
            conn.execute(
                text("UPDATE users SET role = 'admin', password_hash = :hash WHERE email = :email"),
                {"hash": hashed, "email": email},
            )
    return password


def hash_password(password: str, salt: str | None = None) -> str:
    """Hash a password with PBKDF2 and a random salt."""
    salt = salt or secrets.token_hex(8)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 50_000).hex()
    return f"{salt}${digest}"


def check_password(password: str, stored: str) -> bool:
    """Compare a password to a stored hash."""
    salt, digest = stored.split("$", 1)
    return hash_password(password, salt) == stored and digest in stored


def _seed(db: Engine) -> None:
    """Insert default admin and schedules on first boot."""
    password = os.environ.get("SPORTS_DEALS_ADMIN_PASSWORD", "changeme")
    people = [
        ("user_admin", "admin@localhost", "Admin", "admin"),
        ("user_reviewer", "reviewer@localhost", "Reviewer", "viewer"),
        ("user_operator", "operator@localhost", "Operator", "viewer"),
        ("user_viewer", "viewer@localhost", "Viewer", "viewer"),
    ]
    with db.begin() as conn:
        conn.execute(text("UPDATE users SET role = 'viewer' WHERE role NOT IN ('admin', 'viewer')"))
        for user_id, email, name, role in people:
            exists = conn.execute(select(users.c.user_id).where(users.c.email == email)).first()
            if exists:
                continue
            conn.execute(
                users.insert().values(
                    user_id=user_id,
                    email=email,
                    name=name,
                    role=role,
                    password_hash=hash_password(password),
                )
            )
        existing = {row.schedule_id for row in conn.execute(select(schedules.c.schedule_id))}
        defaults = {
            "daily": "0 6 * * *",
            "weekly": "0 6 * * 1",
            "monthly": "0 6 1 * *",
        }
        for schedule_id, name, cadence in (
            ("sched_incremental", "Refresh", "daily"),
            ("sched_revalidate", "Weekly refresh", "weekly"),
            ("sched_coverage", "Monthly refresh", "monthly"),
        ):
            if schedule_id not in existing:
                conn.execute(
                    schedules.insert().values(
                        schedule_id=schedule_id,
                        name=name,
                        cadence=cadence,
                        paused=0 if schedule_id == "sched_incremental" else 1,
                        next_run="",
                        cron=defaults[cadence],
                        timezone="UTC",
                        last_run="",
                        command="refresh",
                    )
                )
        conn.execute(
            text(
                """
                UPDATE schedules
                SET cron = CASE cadence
                        WHEN 'weekly' THEN '0 6 * * 1'
                        WHEN 'monthly' THEN '0 6 1 * *'
                        ELSE '0 6 * * *'
                    END
                WHERE cron IS NULL OR cron = ''
                """
            )
        )
        conn.execute(
            text("UPDATE schedules SET timezone = 'UTC' WHERE timezone IS NULL OR timezone = ''")
        )
        conn.execute(
            text("UPDATE schedules SET command = 'refresh' WHERE command IS NULL OR command = ''")
        )
        conn.execute(
            text(
                """
                UPDATE schedules
                SET name = 'Refresh'
                WHERE schedule_id = 'sched_incremental'
                  AND name = 'Daily incremental discovery'
                """
            )
        )
        conn.execute(
            text(
                """
                UPDATE schedules
                SET paused = 1
                WHERE schedule_id IN ('sched_revalidate', 'sched_coverage')
                  AND (next_run IS NULL OR next_run = '')
                  AND (last_run IS NULL OR last_run = '')
                """
            )
        )


def upsert_registry_brands(registry=None) -> None:
    """Write every registry brand into SQLite so the console can list it immediately."""
    from sports_deals.registry import load_registry

    registry = registry or load_registry()
    db = engine()
    with db.begin() as conn:
        for brand in registry.brands:
            conn.execute(
                text("DELETE FROM brands WHERE brand_id = :brand_id"),
                {"brand_id": brand.brand_id},
            )
            conn.execute(
                brands.insert().values(
                    brand_id=brand.brand_id,
                    legal_name=brand.legal_name,
                    canonical_name=brand.canonical_name,
                    website=brand.website,
                    status="active",
                    tier=brand.tier,
                )
            )


def sync_run(claim_rows: list[dict], source_rows: list[dict], run: dict, registry) -> None:
    """Write claims, deals, reviews, and run metadata after a pipeline pass."""
    db = engine()
    now = _now()
    with db.begin() as conn:
        for brand in registry.brands:
            conn.execute(
                text("DELETE FROM brands WHERE brand_id = :brand_id"),
                {"brand_id": brand.brand_id},
            )
            conn.execute(
                brands.insert().values(
                    brand_id=brand.brand_id,
                    legal_name=brand.legal_name,
                    canonical_name=brand.canonical_name,
                    website=brand.website,
                    status="active",
                    tier=brand.tier,
                )
            )
        for entity in registry.entities:
            conn.execute(
                text("DELETE FROM entities WHERE entity_id = :entity_id"),
                {"entity_id": entity.entity_id},
            )
            conn.execute(
                entities.insert().values(
                    entity_id=entity.entity_id,
                    canonical_name=entity.canonical_name,
                    entity_type=entity.entity_type,
                    sport=entity.sport,
                    country=entity.country,
                    status="active",
                )
            )
        conn.execute(text("DELETE FROM claims"))
        conn.execute(text("DELETE FROM deals"))
        for claim in claim_rows:
            conn.execute(
                claims.insert().values(
                    claim_id=claim["claim_id"],
                    cluster_id=claim.get("cluster_id") or "",
                    brand=claim["brand"],
                    other_party=claim.get("other_party") or "",
                    deal_type=claim.get("deal_type") or "",
                    start_date=claim.get("start_date") or "",
                    end_date=claim.get("end_date") or "",
                    fee=claim.get("fee") or "",
                    source_url=claim.get("source_url") or "",
                    quoted_line=claim.get("quoted_line") or "",
                    confidence=claim.get("confidence") or "low",
                    confidence_reason=claim.get("confidence_reason") or "",
                    status=claim.get("status") or "held",
                    claim_action=claim.get("claim_action") or "unknown",
                    resolution=claim.get("resolution") or "",
                    resolution_reason=claim.get("resolution_reason") or "",
                    held_reason=claim.get("held_reason") or "",
                    entity_id=claim.get("entity_id") or "",
                    entity_type=claim.get("entity_type") or "",
                    sport=claim.get("sport") or "",
                    observed_at=claim.get("observed_at") or now,
                    extractor=claim.get("extractor") or "",
                    payload_json=json.dumps(claim),
                )
            )
        _sync_deals(conn, claim_rows, registry)
        for source in source_rows:
            conn.execute(
                text("DELETE FROM sources WHERE source_id = :source_id"),
                {"source_id": source["source_id"]},
            )
            conn.execute(
                sources.insert().values(
                    source_id=source["source_id"],
                    url=source.get("url") or "",
                    canonical_url=source.get("canonical_url") or "",
                    publisher=source.get("publisher") or "",
                    source_type=source.get("lane") or "",
                    content_hash=source.get("content_hash") or "",
                    etag=source.get("etag") or "",
                    last_modified=source.get("last_modified") or "",
                    http_status=int(source.get("http_status") or 0),
                    fetch_status=source.get("fetch_status") or "",
                    last_fetched=source.get("fetched_at") or now,
                    brand_legal_name=source.get("brand") or "",
                    document_version=int(source.get("document_version") or 1),
                )
            )
        _ensure_reviews(conn, claim_rows)
        conn.execute(
            text("DELETE FROM pipeline_runs WHERE run_id = :run_id"),
            {"run_id": run["run_id"]},
        )
        conn.execute(
            pipeline_runs.insert().values(
                run_id=run["run_id"],
                kind=run["kind"],
                status=run["status"],
                started_at=run["started_at"],
                finished_at=run["finished_at"],
                stats_json=json.dumps(
                    {key: value for key, value in run.items() if key != "discovery"},
                    default=str,
                ),
            )
        )
        for brand in registry.brands:
            state = run.get("errors", {}).get(brand.legal_name, "")
            conn.execute(
                text("DELETE FROM brand_refresh_state WHERE brand_id = :brand_id"),
                {"brand_id": brand.brand_id},
            )
            conn.execute(
                brand_refresh_state.insert().values(
                    brand_id=brand.brand_id,
                    watermark="" if state else run["finished_at"][:10],
                    last_success="" if state else run["finished_at"],
                    last_error=state,
                )
            )
            export_id = f"exp_{run['run_id']}_{brand.brand_id}"
            conn.execute(
                text("DELETE FROM export_versions WHERE export_id = :export_id"),
                {"export_id": export_id},
            )
            conn.execute(
                export_versions.insert().values(
                    export_id=export_id,
                    brand_id=brand.brand_id,
                    path=f"exports/brands/{brand.brand_id}.json",
                    schema_version=SCHEMA_VERSION,
                    generated_at=run["finished_at"],
                )
            )
        conn.execute(
            text("DELETE FROM audit_log WHERE audit_id = :audit_id"),
            {"audit_id": f"aud_{run['run_id']}"},
        )
        conn.execute(
            audit_log.insert().values(
                audit_id=f"aud_{run['run_id']}",
                actor="system",
                action="pipeline_run",
                subject=run["run_id"],
                before_json="",
                after_json=json.dumps(
                    {"status": run["status"], "verified": run.get("verified", 0)}
                ),
                created_at=now,
            )
        )


def _sync_deals(conn, claim_rows: list[dict], registry) -> None:
    """Upsert deal rows from verified claims in a cluster."""
    grouped: dict[str, list[dict]] = {}
    for claim in claim_rows:
        if claim.get("other_party") and claim.get("deal_type"):
            grouped.setdefault(claim["cluster_id"], []).append(claim)
    for deal_id, cluster in grouped.items():
        winner = next((row for row in cluster if row.get("resolution") == "winner"), cluster[0])
        brand = registry.brand_by_legal(winner["brand"])
        verified = any(row["status"] == "verified" for row in cluster)
        status = (
            "ended"
            if winner.get("claim_action") == "ended" and winner["status"] == "verified"
            else ("active" if verified else "unverified")
        )
        conn.execute(
            deals.insert().values(
                deal_id=deal_id,
                brand_id=brand.brand_id if brand else "",
                brand_legal_name=winner["brand"],
                counterparty_entity_id=winner.get("entity_id") or "",
                counterparty_name=winner.get("other_party") or "",
                entity_type=winner.get("entity_type") or "",
                sport=winner.get("sport") or "",
                deal_category=winner.get("deal_type") or "",
                current_status=status,
                verification_status="verified" if verified else "held",
                **dict(
                    zip(
                        ("confidence", "confidence_reason"),
                        cluster_confidence_detail(cluster),
                    )
                ),
            )
        )


def _ensure_reviews(conn, claim_rows: list[dict]) -> None:
    """Open review queue rows for claims that need review."""
    existing = {row.claim_id for row in conn.execute(select(review_cases.c.claim_id))}
    for claim in claim_rows:
        needs = claim["status"] == "held" or claim.get("resolution") == "contested"
        if not needs or claim["claim_id"] in existing:
            continue
        queue = (
            "conflict"
            if claim.get("resolution") == "contested"
            else (claim.get("held_reason") or "review")
        )
        conn.execute(
            review_cases.insert().values(
                review_id="rev_" + claim["claim_id"],
                claim_id=claim["claim_id"],
                deal_id=claim.get("cluster_id") or "",
                queue=queue,
                status="open",
                priority="high"
                if queue in {"wrong_entity", "conflict", "ambiguous_party"}
                else "normal",
                assignee="",
                version=1,
                reason=claim.get("held_reason") or claim.get("resolution_reason") or "",
                created_at=_now(),
            )
        )


def rows(
    table: Table,
    where: str = "",
    params: dict | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Run a SELECT and return dict rows."""
    statement = f"SELECT * FROM {table.name}"
    if where:
        statement += f" WHERE {where}"
    statement += " LIMIT :limit OFFSET :offset"
    payload = dict(params or {})
    payload.update({"limit": limit, "offset": offset})
    with engine().connect() as conn:
        result = conn.execute(text(statement), payload)
        return [dict(row._mapping) for row in result]


def one(sql: str, params: dict | None = None) -> dict | None:
    """Return the first row of a SELECT or None."""
    with engine().connect() as conn:
        result = conn.execute(text(sql), params or {})
        row = result.first()
        return dict(row._mapping) if row else None


def execute(sql: str, params: dict | None = None) -> None:
    """Run a mutating SQL statement."""
    with engine().begin() as conn:
        conn.execute(text(sql), params or {})


def _now() -> str:
    """Current UTC timestamp string for rows."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def signing_secret() -> str:
    """Secret used to sign session tokens."""
    return secret()
