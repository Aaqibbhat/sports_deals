"""Wipe pipeline output on disk and in SQLite. Users and schedules are kept."""

from __future__ import annotations

import shutil

from sports_deals.settings import ROOT, data_dir, reports_dir
from sports_deals.store import clear_pipeline_data, reset_engine


def purge_dataset() -> list[str]:
    """Delete pipeline artifacts on disk and in SQLite."""
    reset_engine()
    removed: list[str] = []
    root = data_dir()
    for sub in ("ledger", "snapshots", "state", "eval"):
        path = root / sub
        if path.exists():
            shutil.rmtree(path)
            removed.append(f"{path}/")
    for name in ("deals.csv", "deals.jsonl", "cost.json", "coverage.json"):
        path = root / name
        if path.exists():
            path.unlink()
            removed.append(str(path))
    export_root = ROOT / "exports"
    for name in ("index.json", "schema-version.json"):
        path = export_root / name
        if path.exists():
            path.unlink()
            removed.append(str(path))
    brands_dir = export_root / "brands"
    if brands_dir.exists():
        for path in brands_dir.glob("*.json"):
            path.unlink()
            removed.append(str(path))
    eval_md = reports_dir() / "eval.md"
    if eval_md.exists():
        eval_md.unlink()
        removed.append(str(eval_md))
    clear_pipeline_data()
    return removed
