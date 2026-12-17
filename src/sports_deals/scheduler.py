"""Runs `sports-deals --refresh` when a schedule's cron is due.

Timing lives on the schedule rows. Settings writes those rows. `sports-deals serve`
and `sports-deals scheduler` both call this loop.
"""

from __future__ import annotations

import threading
from datetime import UTC, datetime

from sqlalchemy import text

from sports_deals.cron import CronError, next_after, stamp
from sports_deals.pipeline import end_run, run_pipeline, try_begin_run
from sports_deals.store import engine, execute

_STOP = threading.Event()
_THREAD: threading.Thread | None = None


def refresh_schedules() -> list[dict]:
    """Load refresh rows from the schedules table."""
    with engine().connect() as conn:
        result = conn.execute(
            text("SELECT * FROM schedules WHERE command = 'refresh' ORDER BY schedule_id")
        )
        return [dict(row._mapping) for row in result]


def arm(now: datetime | None = None) -> None:
    """Fill a missing next_run from the cron so a new schedule waits for its time."""
    now = now or datetime.now(UTC)
    for row in refresh_schedules():
        if row.get("next_run"):
            continue
        execute(
            "UPDATE schedules SET next_run = :next_run WHERE schedule_id = :schedule_id",
            {
                "next_run": stamp(next_after(row["cron"], now, row["timezone"] or "UTC")),
                "schedule_id": row["schedule_id"],
            },
        )


def plan_next(cron: str, timezone: str, after: datetime | None = None) -> str:
    """Format the next cron firing after a moment."""
    return stamp(next_after(cron, after or datetime.now(UTC), timezone))


def run_due(now: datetime | None = None, runner=None) -> list[str]:
    """Run refresh once if any active refresh schedule is due. Advance only those."""
    now = now or datetime.now(UTC)
    arm(now)
    due = []
    for row in refresh_schedules():
        if row["paused"]:
            continue
        moment = _parse(row.get("next_run") or "")
        if moment is not None and moment <= now:
            due.append(row)
    if not due:
        return []
    if not try_begin_run():
        return []
    try:
        if runner is None:
            run_pipeline(refresh=True)
        else:
            runner()
    except Exception:
        end_run()
        raise
    end_run()
    finished = stamp(now)
    for row in due:
        execute(
            """
            UPDATE schedules
            SET last_run = :last_run, next_run = :next_run
            WHERE schedule_id = :schedule_id
            """,
            {
                "last_run": finished,
                "next_run": plan_next(row["cron"], row["timezone"] or "UTC", now),
                "schedule_id": row["schedule_id"],
            },
        )
    return [row["schedule_id"] for row in due]


def start_loop(interval: float = 30) -> None:
    """Check the cron on a daemon thread. A second call does not start another loop."""
    global _THREAD
    if _THREAD is not None and _THREAD.is_alive():
        return

    def loop() -> None:
        """Poll refresh schedules until the stop event is set."""
        while not _STOP.is_set():
            try:
                run_due()
            except (CronError, Exception) as exc:  # pylint: disable=broad-exception-caught
                print(f"refresh cron failed: {exc}", flush=True)
            if _STOP.wait(interval):
                return

    _THREAD = threading.Thread(target=loop, name="refresh-cron", daemon=True)
    _THREAD.start()


def _parse(value: str) -> datetime | None:
    """Parse a stored ISO timestamp or return None."""
    if not value:
        return None
    return datetime.fromisoformat(value)
