"""Append-only JSONL ledgers. Published files are rebuilt from the latest line per claim."""

from __future__ import annotations

import json
from pathlib import Path

from sports_deals.settings import data_dir


def ledger_dir() -> Path:
    """Return the JSONL ledger directory."""
    path = data_dir() / "ledger"
    path.mkdir(parents=True, exist_ok=True)
    return path


def append_jsonl(name: str, rows: list[dict]) -> None:
    """Append rows to a named ledger file."""
    if not rows:
        return
    path = ledger_dir() / name
    with path.open("a", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(name: str) -> list[dict]:
    """Read all rows from a ledger file."""
    path = ledger_dir() / name
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            rows.append(json.loads(line))
    return rows


def write_jsonl(name: str, rows: list[dict]) -> None:
    """Replace a named ledger file with the given rows."""
    path = ledger_dir() / name
    text = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def latest_by_id(rows: list[dict], key: str) -> list[dict]:
    """Keep the last row per key value."""
    ordered: dict[str, dict] = {}
    for row in rows:
        ordered[row[key]] = row
    return list(ordered.values())


def state_path() -> Path:
    """Path to the watermark JSON file."""
    path = data_dir() / "state"
    path.mkdir(parents=True, exist_ok=True)
    return path / "watermarks.json"


def load_watermarks() -> dict:
    """Load per-URL fetch watermarks."""
    path = state_path()
    if not path.exists():
        return {}
    return json.loads(path.read_text())


def save_watermarks(payload: dict) -> None:
    """Persist per-URL fetch watermarks."""
    state_path().write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
