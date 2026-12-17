"""Signed session tokens. The browser never sees provider keys."""

from __future__ import annotations

import hmac
import time
from hashlib import sha256

from sports_deals.store import check_password, one, signing_secret


def issue_token(user: dict, ttl_seconds: int = 60 * 60 * 12) -> str:
    """Sign a time-limited session token for the user."""
    expires = int(time.time()) + ttl_seconds
    payload = f"{user['user_id']}|{user['role']}|{expires}"
    signature = hmac.new(signing_secret().encode(), payload.encode(), sha256).hexdigest()
    return f"{payload}|{signature}"


def read_token(token: str) -> dict | None:
    """Verify a token and reload the user from the database."""
    try:
        user_id, role, expires, signature = token.split("|")
    except ValueError:
        return None
    payload = f"{user_id}|{role}|{expires}"
    expected = hmac.new(signing_secret().encode(), payload.encode(), sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return None
    if int(expires) < int(time.time()):
        return None
    user = one("SELECT * FROM users WHERE user_id = :user_id", {"user_id": user_id})
    if user is None or user["role"] != role:
        return None
    return user


def login(email: str, password: str) -> dict | None:
    """Check email and password against the users table."""
    user = one(
        "SELECT * FROM users WHERE email = :email",
        {"email": email.strip().lower()},
    )
    if user is None or not check_password(password, user["password_hash"]):
        return None
    return user
