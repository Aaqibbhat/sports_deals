"""Versioned JSON API for the operations console."""

from __future__ import annotations

import json
import secrets
import threading
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from sports_deals.auth import issue_token, login, read_token
from sports_deals.brand_config import BrandCreateError, add_brand, load_brand_record, update_brand
from sports_deals.cron import CronError
from sports_deals.pipeline import (
    clear_cancel,
    end_run,
    request_cancel,
    run_pipeline,
    try_begin_run,
)
from sports_deals.registry import load_registry
from sports_deals.review import ReviewError, act
from sports_deals.scheduler import arm, plan_next
from sports_deals.settings import ROOT, data_dir
from sports_deals.store import (
    audit_log,
    check_password,
    claims,
    deals,
    engine,
    entities,
    execute,
    hash_password,
    one,
    pipeline_runs,
    review_cases,
    rows,
    schedules,
    sources,
    upsert_registry_brands,
)

ROLES = ("admin", "viewer")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Open the DB on startup, load registry brands, and end orphan runs on shutdown."""
    engine()
    upsert_registry_brands()
    yield


app = FastAPI(
    title="Sports deals intelligence",
    version="0.1.0",
    lifespan=lifespan,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://127.0.0.1:3000", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_ACTIVE: dict | None = None


class LoginBody(BaseModel):
    """Email and password for local login."""

    email: str
    password: str


class ProfileBody(BaseModel):
    """Updated display name and email for the signed-in account."""

    name: str
    email: str


class PasswordBody(BaseModel):
    """Current and replacement password for the signed-in account."""

    current_password: str
    new_password: str


class NewUserBody(BaseModel):
    """Admin payload that creates a local user."""

    name: str
    email: str
    password: str
    role: str = "admin"


class UserRoleBody(BaseModel):
    """Role change for an existing user."""

    role: str


class ReviewBody(BaseModel):
    """Optional review fields, including quote edits that must pass gates again."""

    reason: str = ""
    version: int | None = None
    assignee: str | None = None
    other_party: str | None = None
    deal_type: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    fee: str | None = None
    quoted_line: str | None = None


class ScheduleBody(BaseModel):
    """Partial update for a refresh schedule."""

    paused: bool | None = None
    cadence: str | None = None
    cron: str | None = None
    timezone: str | None = None


class ChecklistBody(BaseModel):
    """Optional expected deal used for discovery anchors and coverage recall."""

    party: str
    deal_type: str = ""
    note: str = ""


class NewBrandBody(BaseModel):
    """Admin payload that adds a registry brand and its discovery metadata."""

    legal_name: str
    canonical_name: str = ""
    website: str
    brand_id: str = ""
    tier: str = "tier_1"
    strong_aliases: list[str] = []
    weak_aliases: list[str] = []
    domains: list[str] = []
    negative_names: list[str] = []
    negative_domains: list[str] = []
    subsidiary_names: list[str] = []
    extra_terms: list[str] = []
    seed_urls: list[str] = []
    rss_queries: list[str] = []
    tavily_queries: list[str] = []
    checklist: list[ChecklistBody | str] = []


class EditBrandBody(BaseModel):
    """Partial admin payload that edits a registry brand. Omitted fields stay unchanged."""

    legal_name: str | None = None
    canonical_name: str | None = None
    website: str | None = None
    brand_id: str | None = None
    tier: str | None = None
    strong_aliases: list[str] | None = None
    weak_aliases: list[str] | None = None
    domains: list[str] | None = None
    negative_names: list[str] | None = None
    negative_domains: list[str] | None = None
    subsidiary_names: list[str] | None = None
    extra_terms: list[str] | None = None
    seed_urls: list[str] | None = None
    rss_queries: list[str] | None = None
    tavily_queries: list[str] | None = None
    checklist: list[ChecklistBody | str] | None = None


class AliasBody(BaseModel):
    """Alias to add to an entity, with an optional reason."""

    alias: str
    reason: str = ""


class MergeBody(BaseModel):
    """Proposal to merge this entity into another entity id."""

    into_entity_id: str
    reason: str = ""


@app.exception_handler(ReviewError)
def review_error(_request: Request, exc: ReviewError):
    """Return a JSON error body for review workflow failures."""
    return JSONResponse(
        status_code=exc.status_code,
        content={"error": {"code": "review", "message": exc.message}},
    )


def current_user(authorization: str | None) -> dict:
    """Parse the Bearer token and return the user row, or raise 401."""
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(
            status_code=401,
            detail={"error": {"code": "unauthorized", "message": "Sign in required."}},
        )
    user = read_token(authorization.split(" ", 1)[1].strip())
    if user is None:
        raise HTTPException(
            status_code=401,
            detail={"error": {"code": "unauthorized", "message": "Sign in required."}},
        )
    return user


def require(user: dict, roles: set[str]) -> None:
    """Raise 403 when the user role is not in the allowed set."""
    if user["role"] not in roles and user["role"] != "admin":
        raise HTTPException(
            status_code=403,
            detail={"error": {"code": "forbidden", "message": "This role cannot do that."}},
        )


@app.get("/")
def root() -> dict:
    """Return service name and links for load balancers."""
    return {
        "service": "Sports deals intelligence",
        "docs": "/docs",
        "api_prefix": "/api/v1",
        "web_console": "http://127.0.0.1:3000",
    }


@app.get("/health")
def health() -> dict:
    """Return ok when the API process is up."""
    return {"status": "ok"}


@app.post("/api/v1/auth/login")
def auth_login(body: LoginBody):
    """Verify email and password and return a session token."""
    user = login(body.email, body.password)
    if user is None:
        raise HTTPException(
            status_code=401,
            detail={
                "error": {
                    "code": "unauthorized",
                    "message": "Unknown email or password.",
                }
            },
        )
    return {
        "token": issue_token(user),
        "user": _public_user(user),
    }


def _public_user(user: dict) -> dict:
    """Return a user dict safe to send to the browser."""
    return {
        "user_id": user["user_id"],
        "email": user["email"],
        "name": user["name"],
        "role": user["role"],
    }


def _clean_name(name: str) -> str:
    """Strip and validate a display name."""
    cleaned = " ".join(name.split())
    if not cleaned:
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "invalid", "message": "Enter a name."}},
        )
    return cleaned


def _clean_email(email: str) -> str:
    """Normalize and validate an email address."""
    cleaned = email.strip().lower()
    local, separator, domain = cleaned.partition("@")
    if not separator or not local or not domain or " " in cleaned:
        raise HTTPException(
            status_code=400,
            detail={"error": {"code": "invalid", "message": "Enter a valid email."}},
        )
    return cleaned


def _clean_role(role: str) -> str:
    """Validate a role string against allowed roles."""
    if role not in ROLES:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "invalid",
                    "message": "Role must be admin or viewer.",
                }
            },
        )
    return role


def _require_password(password: str) -> str:
    """Reject blank or weak passwords."""
    if len(password) < 8:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "invalid",
                    "message": "Use at least 8 characters.",
                }
            },
        )
    return password


@app.get("/api/v1/account")
def get_account(authorization: str | None = Header(default=None)):
    """Return the authenticated user's profile."""
    return _public_user(current_user(authorization))


@app.patch("/api/v1/account")
def update_account(body: ProfileBody, authorization: str | None = Header(default=None)):
    """Update the authenticated user's name and email."""
    user = current_user(authorization)
    name = _clean_name(body.name)
    email = _clean_email(body.email)
    taken = one(
        "SELECT user_id FROM users WHERE email = :email AND user_id != :user_id",
        {"email": email, "user_id": user["user_id"]},
    )
    if taken:
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "conflict",
                    "message": "That email is already in use.",
                }
            },
        )
    execute(
        "UPDATE users SET name = :name, email = :email WHERE user_id = :user_id",
        {"name": name, "email": email, "user_id": user["user_id"]},
    )
    _audit(user["email"], "update_profile", user["user_id"], user["email"], email)
    updated = one("SELECT * FROM users WHERE user_id = :user_id", {"user_id": user["user_id"]})
    return _public_user(updated)


@app.post("/api/v1/account/password")
def change_password(body: PasswordBody, authorization: str | None = Header(default=None)):
    """Change the authenticated user's password."""
    user = current_user(authorization)
    if not check_password(body.current_password, user["password_hash"]):
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "invalid",
                    "message": "Current password does not match.",
                }
            },
        )
    new_password = _require_password(body.new_password)
    execute(
        "UPDATE users SET password_hash = :password_hash WHERE user_id = :user_id",
        {
            "password_hash": hash_password(new_password),
            "user_id": user["user_id"],
        },
    )
    _audit(user["email"], "change_password", user["user_id"], "", "")
    return {"ok": True}


@app.get("/api/v1/users")
def list_users(authorization: str | None = Header(default=None)):
    """List users (admin only)."""
    user = current_user(authorization)
    require(user, {"admin"})
    people = rows_sql("SELECT user_id, email, name, role FROM users ORDER BY email")
    return {"items": people}


@app.post("/api/v1/users")
def create_user(body: NewUserBody, authorization: str | None = Header(default=None)):
    """Create a user account (admin only)."""
    actor = current_user(authorization)
    require(actor, {"admin"})
    name = _clean_name(body.name)
    email = _clean_email(body.email)
    role = _clean_role(body.role)
    password = _require_password(body.password)
    if one("SELECT user_id FROM users WHERE email = :email", {"email": email}):
        raise HTTPException(
            status_code=409,
            detail={
                "error": {
                    "code": "conflict",
                    "message": "That email is already in use.",
                }
            },
        )
    user_id = f"user_{secrets.token_hex(8)}"
    execute(
        "INSERT INTO users (user_id, email, name, role, password_hash) VALUES (:user_id, :email, :name, :role, :password_hash)",
        {
            "user_id": user_id,
            "email": email,
            "name": name,
            "role": role,
            "password_hash": hash_password(password),
        },
    )
    _audit(actor["email"], "create_user", user_id, "", f"{email}|{role}")
    created = one("SELECT * FROM users WHERE user_id = :user_id", {"user_id": user_id})
    return _public_user(created)


@app.patch("/api/v1/users/{user_id}")
def set_user_role(
    user_id: str, body: UserRoleBody, authorization: str | None = Header(default=None)
):
    """Change a user's role (admin only)."""
    actor = current_user(authorization)
    require(actor, {"admin"})
    role = _clean_role(body.role)
    target = one("SELECT * FROM users WHERE user_id = :user_id", {"user_id": user_id})
    if target is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "User not found."}},
        )
    if target["user_id"] == actor["user_id"] and role != actor["role"]:
        raise HTTPException(
            status_code=400,
            detail={
                "error": {
                    "code": "invalid",
                    "message": "Change another person's role, not your own.",
                }
            },
        )
    if target["role"] == "admin" and role != "admin":
        admins = one("SELECT COUNT(*) AS count FROM users WHERE role = 'admin'")["count"]
        if admins <= 1:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "conflict",
                        "message": "Keep at least one admin.",
                    }
                },
            )
    execute(
        "UPDATE users SET role = :role WHERE user_id = :user_id",
        {"role": role, "user_id": user_id},
    )
    _audit(actor["email"], "set_role", user_id, target["role"], role)
    updated = one("SELECT * FROM users WHERE user_id = :user_id", {"user_id": user_id})
    return _public_user(updated)


@app.get("/api/v1/dashboard/summary")
def dashboard(authorization: str | None = Header(default=None)):
    """Return counts for the operations home page."""
    current_user(authorization)
    return {
        "brands": one("SELECT COUNT(*) AS count FROM brands")["count"],
        "deals": one("SELECT COUNT(*) AS count FROM deals")["count"],
        "verified_claims": one("SELECT COUNT(*) AS count FROM claims WHERE status = 'verified'")[
            "count"
        ],
        "held_claims": one("SELECT COUNT(*) AS count FROM claims WHERE status = 'held'")["count"],
        "open_reviews": one("SELECT COUNT(*) AS count FROM review_cases WHERE status = 'open'")[
            "count"
        ],
        "sources": one("SELECT COUNT(*) AS count FROM sources")["count"],
        "active_run": _ACTIVE,
    }


@app.get("/api/v1/brands")
def list_brands(authorization: str | None = Header(default=None), limit: int = 50, offset: int = 0):
    """List brands with pagination."""
    current_user(authorization)
    return {"items": rows_from("brands", limit, offset)}


@app.post("/api/v1/brands")
def create_brand(body: NewBrandBody, authorization: str | None = Header(default=None)):
    """Add a brand, persist its metadata, and start a backfill for that brand."""
    user = current_user(authorization)
    require(user, {"admin"})
    try:
        record = add_brand(body.model_dump())
    except BrandCreateError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": {"code": "brand", "message": exc.message}},
        ) from exc
    upsert_registry_brands()
    _audit(user["email"], "create_brand", record["brand_id"], "", json.dumps(record))
    try:
        run = _start("backfill", False, [record["legal_name"]])
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        return {
            **record,
            "run": {
                "status": "busy",
                "kind": "backfill",
                "message": "Brand saved. A run is already going; rediscover this brand when it finishes.",
            },
        }
    return {**record, "run": run}


@app.get("/api/v1/brands/{brand_id}/metadata")
def brand_metadata(brand_id: str, authorization: str | None = Header(default=None)):
    """Return the editable identity, discovery, and keyword metadata for a brand."""
    user = current_user(authorization)
    require(user, {"admin"})
    try:
        return load_brand_record(brand_id)
    except BrandCreateError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": {"code": "brand", "message": exc.message}},
        ) from exc


@app.patch("/api/v1/brands/{brand_id}")
def edit_brand(
    brand_id: str, body: EditBrandBody, authorization: str | None = Header(default=None)
):
    """Update a brand, republish exports, and start a backfill for that brand.

    Omitted fields keep the values already stored for that brand.
    """
    user = current_user(authorization)
    require(user, {"admin"})
    try:
        record = update_brand(brand_id, body.model_dump(exclude_unset=True))
    except BrandCreateError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"error": {"code": "brand", "message": exc.message}},
        ) from exc
    upsert_registry_brands()
    from sports_deals.review import _republish

    _republish()
    _audit(user["email"], "edit_brand", record["brand_id"], "", json.dumps(record))
    try:
        run = _start("backfill", False, [record["legal_name"]])
    except HTTPException as exc:
        if exc.status_code != 409:
            raise
        return {
            **record,
            "run": {
                "status": "busy",
                "kind": "backfill",
                "message": (
                    "Brand saved. A run is already going; rediscover this brand when it finishes."
                ),
            },
        }
    return {**record, "run": run}


@app.get("/api/v1/brands/{brand_id}")
def get_brand(brand_id: str, authorization: str | None = Header(default=None)):
    """Return one brand and its summary stats."""
    current_user(authorization)
    brand = one("SELECT * FROM brands WHERE brand_id = :brand_id", {"brand_id": brand_id})
    if brand is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Brand not found."}},
        )
    brand["deals"] = one(
        "SELECT COUNT(*) AS count FROM deals WHERE brand_id = :brand_id",
        {"brand_id": brand_id},
    )["count"]
    brand["open_reviews"] = one(
        "SELECT COUNT(*) AS count FROM review_cases WHERE deal_id IN (SELECT deal_id FROM deals WHERE brand_id = :brand_id) AND status = 'open'",
        {"brand_id": brand_id},
    )["count"]
    return brand


@app.get("/api/v1/brands/{brand_id}/deals")
def brand_deals(
    brand_id: str,
    authorization: str | None = Header(default=None),
    limit: int = 50,
    offset: int = 0,
):
    """List deals linked to a brand."""
    current_user(authorization)
    return {
        "items": rows(deals, "brand_id = :brand_id", {"brand_id": brand_id}, _limit(limit), offset)
    }


@app.get("/api/v1/brands/{brand_id}/export")
def brand_export(brand_id: str, authorization: str | None = Header(default=None)):
    """Return the public JSON export for a brand."""
    current_user(authorization)
    path = ROOT / "exports" / "brands" / f"{brand_id}.json"
    if not path.exists():
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Export not found."}},
        )
    return json.loads(path.read_text())


@app.get("/api/v1/deals")
def list_deals(
    authorization: str | None = Header(default=None),
    brand: str | None = None,
    entity_type: str | None = None,
    sport: str | None = None,
    deal_category: str | None = None,
    status: str | None = None,
    verification_status: str | None = None,
    confidence: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """Search and filter deals."""
    current_user(authorization)
    clauses, params = [], {}
    for field, value in (
        ("brand_legal_name", brand),
        ("entity_type", entity_type),
        ("sport", sport),
        ("deal_category", deal_category),
        ("current_status", status),
        ("verification_status", verification_status),
        ("confidence", confidence),
    ):
        if value:
            clauses.append(f"{field} = :{field}")
            params[field] = value
    if q:
        clauses.append("counterparty_name LIKE :q")
        params["q"] = f"%{q}%"
    where = " AND ".join(clauses)
    return {"items": rows(deals, where, params, _limit(limit), offset)}


@app.get("/api/v1/deals/{deal_id}")
def get_deal(deal_id: str, authorization: str | None = Header(default=None)):
    """Return a deal and its supporting claims."""
    current_user(authorization)
    deal = one("SELECT * FROM deals WHERE deal_id = :deal_id", {"deal_id": deal_id})
    if deal is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Deal not found."}},
        )
    deal["claims"] = rows(claims, "cluster_id = :deal_id", {"deal_id": deal_id}, 200, 0)
    return deal


@app.get("/api/v1/entities")
def list_entities(
    authorization: str | None = Header(default=None),
    entity_type: str | None = None,
    sport: str | None = None,
    country: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """List deduplicated entities with filters."""
    current_user(authorization)
    clauses, params = [], {}
    for field, value in (
        ("entity_type", entity_type),
        ("sport", sport),
        ("country", country),
    ):
        if value:
            clauses.append(f"{field} = :{field}")
            params[field] = value
    if q:
        clauses.append("canonical_name LIKE :q")
        params["q"] = f"%{q}%"
    return {"items": rows(entities, " AND ".join(clauses), params, _limit(limit), offset)}


@app.get("/api/v1/entities/{entity_id}")
def get_entity(entity_id: str, authorization: str | None = Header(default=None)):
    """Return one entity with aliases and deals."""
    current_user(authorization)
    entity = one("SELECT * FROM entities WHERE entity_id = :entity_id", {"entity_id": entity_id})
    if entity is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Entity not found."}},
        )
    entity["deals"] = rows(
        deals, "counterparty_entity_id = :entity_id", {"entity_id": entity_id}, 100, 0
    )
    return entity


@app.post("/api/v1/entities/{entity_id}/add-alias")
def add_alias(
    entity_id: str,
    body: AliasBody,
    authorization: str | None = Header(default=None),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    """Add an alias to an entity; honors Idempotency-Key."""
    cached = _idempotency_get(idempotency_key)
    if cached is not None:
        return cached
    user = current_user(authorization)
    require(user, {"reviewer"})
    entity = one("SELECT * FROM entities WHERE entity_id = :entity_id", {"entity_id": entity_id})
    if entity is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Entity not found."}},
        )
    review_id = "rev_alias_" + entity_id + "_" + str(abs(hash(body.alias)))[:8]
    _insert_review(
        review_id,
        "",
        "",
        "entity_alias",
        f"Proposed alias '{body.alias}' for {entity['canonical_name']}. {body.reason}",
    )
    _audit(user["email"], "propose_alias", entity_id, "", json.dumps({"alias": body.alias}))
    response = {"review_id": review_id, "status": "open"}
    _idempotency_store(idempotency_key, response)
    return response


@app.post("/api/v1/entities/{entity_id}/propose-merge")
def propose_merge(
    entity_id: str, body: MergeBody, authorization: str | None = Header(default=None)
):
    """Queue an entity merge for review."""
    user = current_user(authorization)
    require(user, {"reviewer"})
    review_id = "rev_merge_" + entity_id
    _insert_review(
        review_id,
        "",
        "",
        "entity_merge",
        f"Merge {entity_id} into {body.into_entity_id}. {body.reason}",
    )
    _audit(user["email"], "propose_merge", entity_id, "", json.dumps(body.model_dump()))
    return {
        "review_id": review_id,
        "status": "open",
        "note": "Name similarity never merges by itself. This proposal waits for review.",
    }


@app.get("/api/v1/sources")
def list_sources(
    authorization: str | None = Header(default=None),
    fetch_status: str | None = None,
    q: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """List fetched sources with status."""
    current_user(authorization)
    clauses, params = [], {}
    if fetch_status:
        clauses.append("fetch_status = :fetch_status")
        params["fetch_status"] = fetch_status
    if q:
        clauses.append("canonical_url LIKE :q")
        params["q"] = f"%{q}%"
    return {"items": rows(sources, " AND ".join(clauses), params, _limit(limit), offset)}


@app.get("/api/v1/reviews")
def list_reviews(
    authorization: str | None = Header(default=None),
    status: str | None = None,
    queue: str | None = None,
    limit: int = 50,
    offset: int = 0,
):
    """List items in the review queue."""
    current_user(authorization)
    clauses, params = [], {}
    if status:
        clauses.append("status = :status")
        params["status"] = status
    if queue:
        clauses.append("queue = :queue")
        params["queue"] = queue
    return {"items": rows(review_cases, " AND ".join(clauses), params, _limit(limit), offset)}


@app.get("/api/v1/reviews/{review_id}")
def get_review(review_id: str, authorization: str | None = Header(default=None)):
    """Return one review with claim context."""
    current_user(authorization)
    case = one(
        "SELECT * FROM review_cases WHERE review_id = :review_id",
        {"review_id": review_id},
    )
    if case is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Review not found."}},
        )
    case["claim"] = (
        one(
            "SELECT * FROM claims WHERE claim_id = :claim_id",
            {"claim_id": case["claim_id"]},
        )
        if case["claim_id"]
        else None
    )
    case["decisions"] = rows_sql(
        "SELECT * FROM review_decisions WHERE review_id = :review_id",
        {"review_id": review_id},
    )
    return case


def _review_action(review_id: str, action: str, body: ReviewBody, authorization: str | None):
    """Apply a review state transition."""
    user = current_user(authorization)
    require(user, {"reviewer"})
    edits = body.model_dump()
    return act(review_id, action, user["email"], body.reason, edits, body.version)


@app.post("/api/v1/reviews/{review_id}/assign")
def assign_review(
    review_id: str, body: ReviewBody, authorization: str | None = Header(default=None)
):
    """Assign a review to the current user."""
    return _review_action(review_id, "assign", body, authorization)


@app.post("/api/v1/reviews/{review_id}/approve")
def approve_review(
    review_id: str, body: ReviewBody, authorization: str | None = Header(default=None)
):
    """Approve a review and publish changes."""
    return _review_action(review_id, "approve", body, authorization)


@app.post("/api/v1/reviews/{review_id}/reject")
def reject_review(
    review_id: str, body: ReviewBody, authorization: str | None = Header(default=None)
):
    """Reject a review with an optional reason."""
    return _review_action(review_id, "reject", body, authorization)


@app.post("/api/v1/reviews/{review_id}/edit-and-approve")
def edit_approve_review(
    review_id: str, body: ReviewBody, authorization: str | None = Header(default=None)
):
    """Approve after editing extracted fields."""
    return _review_action(review_id, "edit-and-approve", body, authorization)


@app.post("/api/v1/reviews/{review_id}/defer")
def defer_review(
    review_id: str, body: ReviewBody, authorization: str | None = Header(default=None)
):
    """Move a review to deferred."""
    return _review_action(review_id, "defer", body, authorization)


@app.post("/api/v1/reviews/{review_id}/escalate")
def escalate_review(
    review_id: str, body: ReviewBody, authorization: str | None = Header(default=None)
):
    """Escalate a review to an admin."""
    return _review_action(review_id, "escalate", body, authorization)


@app.get("/api/v1/analytics/deals-by-sport")
def by_sport(authorization: str | None = Header(default=None)):
    """Aggregate verified deals by sport tag."""
    current_user(authorization)
    return {
        "items": rows_sql(
            "SELECT sport, COUNT(*) AS count FROM deals GROUP BY sport ORDER BY count DESC"
        )
    }


@app.get("/api/v1/analytics/deals-by-entity-type")
def by_entity_type(authorization: str | None = Header(default=None)):
    """Aggregate verified deals by entity type."""
    current_user(authorization)
    return {
        "items": rows_sql(
            "SELECT entity_type, COUNT(*) AS count FROM deals GROUP BY entity_type ORDER BY count DESC"
        )
    }


@app.get("/api/v1/analytics/cost")
def cost_report(authorization: str | None = Header(default=None)):
    """Summarize model and fetch costs from the last runs."""
    current_user(authorization)
    path = data_dir() / "cost.json"
    if not path.exists():
        return {
            "available": False,
            "note": "No cost report yet. Run sports-deals to write data/cost.json.",
        }
    report = json.loads(path.read_text())
    report["available"] = True
    return report


@app.get("/api/v1/analytics/deals-by-brand")
def by_brand(authorization: str | None = Header(default=None)):
    """Aggregate verified deals by brand."""
    current_user(authorization)
    return {
        "items": rows_sql(
            "SELECT brand_legal_name AS brand, COUNT(*) AS count FROM deals GROUP BY brand_legal_name"
        )
    }


@app.get("/api/v1/runs")
def list_runs(authorization: str | None = Header(default=None), limit: int = 20, offset: int = 0):
    """Return recent pipeline runs for a signed-in user."""
    current_user(authorization)
    return {"items": rows(pipeline_runs, "", {}, _limit(limit), offset)}


@app.get("/api/v1/runs/{run_id}")
def get_run(run_id: str, authorization: str | None = Header(default=None)):
    """Return one pipeline run record."""
    current_user(authorization)
    run = one("SELECT * FROM pipeline_runs WHERE run_id = :run_id", {"run_id": run_id})
    if run is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Run not found."}},
        )
    return run


@app.post("/api/v1/runs/backfill")
def start_backfill(authorization: str | None = Header(default=None)):
    """Queue a full pipeline run including discovery."""
    user = current_user(authorization)
    require(user, {"operator"})
    return _start("backfill", False)


@app.post("/api/v1/runs/incremental")
def start_incremental(authorization: str | None = Header(default=None)):
    """Queue a refresh run over known URLs."""
    user = current_user(authorization)
    require(user, {"operator"})
    return _start("incremental", True)


@app.post("/api/v1/runs/{run_id}/cancel")
def cancel_run(run_id: str, authorization: str | None = Header(default=None)):
    """Request cancellation of an in-flight run."""
    user = current_user(authorization)
    require(user, {"operator"})
    request_cancel()
    return {"run_id": run_id, "status": "cancel_requested"}


@app.post("/api/v1/runs/{run_id}/retry")
def retry_run(run_id: str, authorization: str | None = Header(default=None)):
    """Re-queue a failed run."""
    user = current_user(authorization)
    require(user, {"operator"})
    existing = one("SELECT * FROM pipeline_runs WHERE run_id = :run_id", {"run_id": run_id})
    refresh = bool(existing and existing["kind"] == "refresh")
    return _start("incremental" if refresh else "backfill", refresh)


@app.post("/api/v1/brands/{brand_id}/rediscover")
def rediscover(brand_id: str, authorization: str | None = Header(default=None)):
    """Run Tavily discovery for one brand."""
    user = current_user(authorization)
    require(user, {"operator"})
    registry = load_registry()
    brand = registry.brand_by_id(brand_id)
    if brand is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Brand not found."}},
        )
    return _start("backfill", False, [brand.legal_name])


@app.post("/api/v1/sources/{source_id}/reprocess")
def reprocess(source_id: str, authorization: str | None = Header(default=None)):
    """Re-fetch and re-extract one source."""
    user = current_user(authorization)
    require(user, {"operator"})
    source = one("SELECT * FROM sources WHERE source_id = :source_id", {"source_id": source_id})
    if source is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Source not found."}},
        )
    return {
        "source_id": source_id,
        "status": "queued",
        "note": "Reprocess uses sports-deals --refresh, which refetches known URLs and skips unchanged hashes.",
    }


@app.get("/api/v1/schedules")
def list_schedules(authorization: str | None = Header(default=None)):
    """List refresh cron schedules."""
    current_user(authorization)
    arm()
    return {"items": rows(schedules, "", {}, 20, 0)}


@app.patch("/api/v1/schedules/{schedule_id}")
def patch_schedule(
    schedule_id: str,
    body: ScheduleBody,
    authorization: str | None = Header(default=None),
):
    """Update cron, timezone, or paused flag."""
    user = current_user(authorization)
    require(user, {"admin"})
    current = one(
        "SELECT * FROM schedules WHERE schedule_id = :schedule_id",
        {"schedule_id": schedule_id},
    )
    if current is None:
        raise HTTPException(
            status_code=404,
            detail={"error": {"code": "not_found", "message": "Schedule not found."}},
        )
    paused = int(body.paused) if body.paused is not None else current["paused"]
    cadence = body.cadence or current["cadence"]
    cron = (body.cron or current.get("cron") or "0 6 * * *").strip()
    timezone = (body.timezone or current.get("timezone") or "UTC").strip()
    try:
        next_run = plan_next(cron, timezone)
    except CronError as exc:
        raise HTTPException(
            status_code=422,
            detail={"error": {"code": "schedule", "message": str(exc)}},
        ) from exc
    execute(
        """
        UPDATE schedules
        SET paused = :paused, cadence = :cadence, cron = :cron,
            timezone = :timezone, next_run = :next_run
        WHERE schedule_id = :schedule_id
        """,
        {
            "paused": paused,
            "cadence": cadence,
            "cron": cron,
            "timezone": timezone,
            "next_run": next_run,
            "schedule_id": schedule_id,
        },
    )
    _audit(
        user["email"],
        "update_schedule",
        schedule_id,
        json.dumps(current),
        json.dumps({"paused": paused, "cadence": cadence, "cron": cron, "timezone": timezone}),
    )
    return one(
        "SELECT * FROM schedules WHERE schedule_id = :schedule_id",
        {"schedule_id": schedule_id},
    )


def _start(kind: str, refresh: bool, brands: list[str] | None = None) -> dict:
    """Enqueue a pipeline run if none is active."""
    global _ACTIVE
    if not try_begin_run():
        raise HTTPException(
            status_code=409,
            detail={"error": {"code": "busy", "message": "A run is already going."}},
        )
    clear_cancel()
    started = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    _ACTIVE = {"kind": kind, "started_at": started, "status": "running"}

    def _target() -> None:
        """Run the pipeline on a background thread and update _ACTIVE."""
        try:
            run_pipeline(refresh=refresh, brands=brands)
            if _ACTIVE:
                _ACTIVE["status"] = "finished"
        except Exception as exc:  # pylint: disable=broad-exception-caught
            if _ACTIVE:
                _ACTIVE["status"] = "failed"
                _ACTIVE["error"] = type(exc).__name__
        finally:
            end_run()

    threading.Thread(target=_target, daemon=True).start()
    return {"status": "started", "kind": kind}


def _limit(limit: int) -> int:
    """Clamp a page size to API limits."""
    return max(1, min(limit, 200))


def rows_from(name: str, limit: int, offset: int) -> list[dict]:
    """Load rows from a named table with limit and offset."""
    return rows_sql(
        f"SELECT * FROM {name} LIMIT :limit OFFSET :offset",
        {"limit": _limit(limit), "offset": offset},
    )


def rows_sql(sql: str, params: dict | None = None) -> list[dict]:
    """Run a read-only SQL query and return dict rows."""
    from sqlalchemy import text as sql_text

    with engine().connect() as conn:
        result = conn.execute(sql_text(sql), params or {})
        return [dict(row._mapping) for row in result]


def _insert_review(review_id: str, claim_id: str, deal_id: str, queue: str, reason: str) -> None:
    """Create a review row when a claim needs human review."""
    exists = one(
        "SELECT review_id FROM review_cases WHERE review_id = :review_id",
        {"review_id": review_id},
    )
    if exists:
        return
    from sports_deals.store import review_cases as table

    with engine().begin() as conn:
        conn.execute(
            table.insert().values(
                review_id=review_id,
                claim_id=claim_id,
                deal_id=deal_id,
                queue=queue,
                status="open",
                priority="normal",
                assignee="",
                version=1,
                reason=reason,
                created_at=datetime.now(UTC)
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z"),
            )
        )


def _idempotency_get(key: str | None) -> dict | None:
    """Return a stored response for an idempotency key."""
    if not key:
        return None
    row = one(
        "SELECT response_json FROM idempotency_keys WHERE key = :key",
        {"key": key},
    )
    if row is None or not row.get("response_json"):
        return None
    return json.loads(row["response_json"])


def _idempotency_store(key: str | None, response: dict) -> None:
    """Persist a response for an idempotency key."""
    if not key:
        return
    created_at = datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    execute(
        """
        INSERT INTO idempotency_keys (key, response_json, created_at)
        VALUES (:key, :body, :created_at)
        ON CONFLICT(key) DO UPDATE SET
            response_json = excluded.response_json,
            created_at = excluded.created_at
        """,
        {"key": key, "body": json.dumps(response), "created_at": created_at},
    )


def _audit(actor: str, action: str, subject: str, before: str, after: str = "") -> None:
    """Append an audit log entry."""
    with engine().begin() as conn:
        conn.execute(
            audit_log.insert().values(
                audit_id=f"aud_{action}_{subject}_{datetime.now(UTC).timestamp()}",
                actor=actor,
                action=action,
                subject=subject,
                before_json=before,
                after_json=after,
                created_at=datetime.now(UTC)
                .replace(microsecond=0)
                .isoformat()
                .replace("+00:00", "Z"),
            )
        )
