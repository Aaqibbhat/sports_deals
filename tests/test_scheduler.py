from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from sports_deals.api import app
from sports_deals.cron import CronError, next_after
from sports_deals.scheduler import arm, run_due
from sports_deals.store import engine, execute, one


def test_daily_cron_is_six_utc():
    """Test daily cron is six utc."""
    after = datetime(2026, 12, 18, 6, 0, tzinfo=UTC)
    assert next_after("0 6 * * *", after, "UTC") == datetime(2026, 12, 19, 6, 0, tzinfo=UTC)
    early = datetime(2026, 12, 18, 5, 59, tzinfo=UTC)
    assert next_after("0 6 * * *", early, "UTC") == datetime(2026, 12, 18, 6, 0, tzinfo=UTC)


def test_timezone_shifts_the_utc_instant():
    """Test timezone shifts the utc instant."""
    after = datetime(2026, 12, 18, 0, 0, tzinfo=UTC)
    found = next_after("0 6 * * *", after, "Asia/Kolkata")
    assert found == datetime(2026, 12, 18, 0, 30, tzinfo=UTC)


def test_bad_cron_is_rejected():
    """Test bad cron is rejected."""
    with pytest.raises(CronError):
        next_after("every day", datetime(2026, 12, 18, tzinfo=UTC), "UTC")


def test_due_refresh_runs_once_and_moves_forward():
    """Test due refresh runs once and moves forward."""
    engine()
    execute(
        """
        UPDATE schedules
        SET paused = 0, cron = '0 6 * * *', timezone = 'UTC', next_run = '2020-01-01T00:00:00Z'
        WHERE schedule_id = 'sched_incremental'
        """
    )
    execute("UPDATE schedules SET paused = 1 WHERE schedule_id != 'sched_incremental'")
    calls = []
    fired = run_due(
        datetime(2026, 12, 18, 12, 0, tzinfo=UTC),
        runner=lambda: calls.append("refresh"),
    )
    assert fired == ["sched_incremental"]
    assert calls == ["refresh"]
    saved = one(
        "SELECT next_run, last_run FROM schedules WHERE schedule_id = 'sched_incremental'",
        {},
    )
    assert saved["last_run"] == "2026-12-18T12:00:00Z"
    assert saved["next_run"] == "2026-12-19T06:00:00Z"
    assert (
        run_due(
            datetime(2026, 12, 18, 13, 0, tzinfo=UTC),
            runner=lambda: calls.append("again"),
        )
        == []
    )
    assert calls == ["refresh"]


def test_a_future_schedule_does_not_run():
    """Test a future schedule does not run."""
    engine()
    execute(
        """
        UPDATE schedules
        SET paused = 0, next_run = '2099-01-01T00:00:00Z'
        WHERE schedule_id = 'sched_incremental'
        """
    )
    assert (
        run_due(
            datetime(2026, 12, 18, tzinfo=UTC),
            runner=lambda: (_ for _ in ()).throw(AssertionError("ran")),
        )
        == []
    )


def test_admin_can_change_the_cron_and_a_bad_one_is_rejected():
    """Test admin can change the cron and a bad one is rejected."""
    engine()
    client = TestClient(app)
    admin = _token(client, "admin@localhost")
    updated = client.patch(
        "/api/v1/schedules/sched_incremental",
        json={"cron": "30 7 * * *", "timezone": "Europe/London"},
        headers={"Authorization": f"Bearer {admin}"},
    )
    assert updated.status_code == 200
    body = updated.json()
    assert body["cron"] == "30 7 * * *"
    assert body["timezone"] == "Europe/London"
    assert body["next_run"]
    rejected = client.patch(
        "/api/v1/schedules/sched_incremental",
        json={"cron": "nope"},
        headers={"Authorization": f"Bearer {admin}"},
    )
    assert rejected.status_code == 422
    listed = client.get("/api/v1/schedules", headers={"Authorization": f"Bearer {admin}"})
    assert listed.status_code == 200
    arm()


def _token(client: TestClient, email: str) -> str:
    """token (internal)."""
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "changeme"})
    assert response.status_code == 200
    return response.json()["token"]
