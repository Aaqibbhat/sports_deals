"""Paths, environment, and the small run policy in config/."""

from __future__ import annotations

import os
import tomllib
from functools import lru_cache
from pathlib import Path


def _find_root() -> Path:
    """Locate the repo root from config or environment."""
    if os.environ.get("SPORTS_DEALS_ROOT"):
        return Path(os.environ["SPORTS_DEALS_ROOT"]).resolve()
    here = Path(__file__).resolve()
    candidates = [here.parents[2], here.parents[1], Path.cwd()]
    for candidate in candidates:
        if (candidate / "config" / "registry.json").exists():
            return candidate
    return Path.cwd()


ROOT = _find_root()


def _load_env() -> None:
    """Load variables from ROOT/.env when python-dotenv is present."""
    env_file = ROOT / ".env"
    if not env_file.exists():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(env_file)


_load_env()


def data_dir() -> Path:
    """Return and create the data directory path."""
    override = os.environ.get("SPORTS_DEALS_DATA")
    path = Path(override) if override else ROOT / "data"
    path.mkdir(parents=True, exist_ok=True)
    return path


def config_dir() -> Path:
    """Return the config directory path."""
    return ROOT / "config"


def export_dir() -> Path:
    """Return the brand export directory under data."""
    path = data_dir() / "exports"
    path.mkdir(parents=True, exist_ok=True)
    return path


def snapshot_dir() -> Path:
    """Return the HTML snapshot directory."""
    path = data_dir() / "snapshots"
    path.mkdir(parents=True, exist_ok=True)
    return path


def reports_dir() -> Path:
    """Return the reports output directory."""
    if os.environ.get("SPORTS_DEALS_DATA"):
        path = data_dir() / "reports"
    else:
        path = ROOT / "reports"
    path.mkdir(parents=True, exist_ok=True)
    return path


@lru_cache(maxsize=1)
def policy() -> dict:
    """Load and cache config/policy.toml (weak domains, delays, extract limits)."""
    path = config_dir() / "policy.toml"
    with path.open("rb") as handle:
        return tomllib.load(handle)


@lru_cache(maxsize=1)
def prices() -> dict:
    """Load and cache config/prices.toml (token and Tavily USD estimates)."""
    path = config_dir() / "prices.toml"
    with path.open("rb") as handle:
        return tomllib.load(handle)


def database_url() -> str:
    """Return DATABASE_URL or the default SQLite URL."""
    configured = os.environ.get("DATABASE_URL")
    if configured:
        return configured
    return f"sqlite:///{data_dir() / 'sports_deals.db'}"


def secret() -> str:
    """Return the HMAC secret for session tokens."""
    return os.environ.get("SPORTS_DEALS_SECRET", "change-me")


def openai_key() -> str:
    """Return OPENAI_API_KEY from the environment."""
    return os.environ.get("OPENAI_API_KEY", "").strip()


def tavily_key() -> str:
    """Return TAVILY_API_KEY from the environment."""
    return os.environ.get("TAVILY_API_KEY", "").strip()


def tavily_queries_per_brand() -> int:
    """Return the per-brand Tavily search budget.

    Reads SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND. Unset or empty defaults to 8.
    """
    raw = os.environ.get("SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND", "").strip()
    if raw == "":
        return 8
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(
            "SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND must be a non-negative integer."
        ) from exc
    if value < 0:
        raise ValueError("SPORTS_DEALS_TAVILY_QUERIES_PER_BRAND must be a non-negative integer.")
    return value


def max_pages() -> int | None:
    """Return the fetch page cap from SPORTS_DEALS_MAX_PAGES.

    Unset, empty, 0, or unlimited means no cap. A positive integer is the cap.
    """
    raw = os.environ.get("SPORTS_DEALS_MAX_PAGES", "").strip().lower()
    if raw in {"", "0", "none", "unlimited", "off"}:
        return None
    try:
        value = int(raw)
    except ValueError as exc:
        raise ValueError(
            "SPORTS_DEALS_MAX_PAGES must be a positive integer, 0, or unlimited."
        ) from exc
    if value < 0:
        raise ValueError("SPORTS_DEALS_MAX_PAGES must be a positive integer, 0, or unlimited.")
    if value == 0:
        return None
    return value
