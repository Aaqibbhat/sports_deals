from fastapi.testclient import TestClient

from sports_deals.api import app
from sports_deals.store import engine


def token(client: TestClient, email: str) -> str:
    """Token."""
    response = client.post("/api/v1/auth/login", json={"email": email, "password": "changeme"})
    assert response.status_code == 200, response.text
    return response.json()["token"]


def test_viewer_cannot_approve_or_start_a_run():
    """Test viewer cannot approve or start a run."""
    engine()
    client = TestClient(app)
    viewer = token(client, "viewer@localhost")
    denied = client.post(
        "/api/v1/reviews/rev_missing/approve",
        json={"reason": "no"},
        headers={"Authorization": f"Bearer {viewer}"},
    )
    assert denied.status_code == 403
    run = client.post("/api/v1/runs/backfill", headers={"Authorization": f"Bearer {viewer}"})
    assert run.status_code == 403


def test_cost_report_is_readable():
    """Test cost report is readable."""
    engine()
    from sports_deals.settings import data_dir

    (data_dir() / "cost.json").write_text(
        '{"totals": {"estimated_usd": 1.25, "budget_unspent_usd": 3.75}, "by_brand": {}, "by_step": {}, "note": "estimate"}'
    )
    client = TestClient(app)
    viewer = token(client, "viewer@localhost")
    response = client.get("/api/v1/analytics/cost", headers={"Authorization": f"Bearer {viewer}"})
    assert response.status_code == 200
    body = response.json()
    assert body["available"] is True
    assert body["totals"]["estimated_usd"] == 1.25


def test_filters_compose_on_deals():
    """Test filters compose on deals."""
    engine()
    client = TestClient(app)
    viewer = token(client, "viewer@localhost")
    response = client.get(
        "/api/v1/deals",
        params={
            "brand": "Nike, Inc.",
            "entity_type": "league",
            "deal_category": "kit or apparel",
        },
        headers={"Authorization": f"Bearer {viewer}"},
    )
    assert response.status_code == 200
    assert "items" in response.json()


def test_operator_can_see_schedules_and_admin_can_pause_one():
    """Test operator can see schedules and admin can pause one."""
    engine()
    client = TestClient(app)
    operator = token(client, "operator@localhost")
    listed = client.get("/api/v1/schedules", headers={"Authorization": f"Bearer {operator}"})
    assert listed.status_code == 200
    schedule_id = listed.json()["items"][0]["schedule_id"]
    forbidden = client.patch(
        f"/api/v1/schedules/{schedule_id}",
        json={"paused": True},
        headers={"Authorization": f"Bearer {operator}"},
    )
    assert forbidden.status_code == 403
    admin = token(client, "admin@localhost")
    updated = client.patch(
        f"/api/v1/schedules/{schedule_id}",
        json={"paused": True},
        headers={"Authorization": f"Bearer {admin}"},
    )
    assert updated.status_code == 200
    assert updated.json()["paused"] == 1


def test_user_can_edit_profile_and_password_and_admin_can_add_an_admin():
    """Test user can edit profile and password and admin can add an admin."""
    engine()
    client = TestClient(app)
    reviewer = token(client, "reviewer@localhost")
    denied = client.post(
        "/api/v1/users",
        json={
            "name": "Extra Admin",
            "email": "extra-admin@localhost",
            "password": "long-enough",
            "role": "admin",
        },
        headers={"Authorization": f"Bearer {reviewer}"},
    )
    assert denied.status_code == 403

    admin = token(client, "admin@localhost")
    created = client.post(
        "/api/v1/users",
        json={
            "name": "Second Admin",
            "email": "second-admin@localhost",
            "password": "long-enough",
            "role": "admin",
        },
        headers={"Authorization": f"Bearer {admin}"},
    )
    assert created.status_code == 200
    assert created.json()["role"] == "admin"
    signed_in = client.post(
        "/api/v1/auth/login",
        json={"email": "second-admin@localhost", "password": "long-enough"},
    )
    assert signed_in.status_code == 200
    session = signed_in.json()["token"]
    headers = {"Authorization": f"Bearer {session}"}
    renamed = client.patch(
        "/api/v1/account",
        json={"name": "Ada Admin", "email": "second-admin@localhost"},
        headers=headers,
    )
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "Ada Admin"
    wrong = client.post(
        "/api/v1/account/password",
        json={"current_password": "nope", "new_password": "newer-secret"},
        headers=headers,
    )
    assert wrong.status_code == 400
    changed = client.post(
        "/api/v1/account/password",
        json={"current_password": "long-enough", "new_password": "newer-secret"},
        headers=headers,
    )
    assert changed.status_code == 200
    old_login = client.post(
        "/api/v1/auth/login",
        json={"email": "second-admin@localhost", "password": "long-enough"},
    )
    assert old_login.status_code == 401
    new_login = client.post(
        "/api/v1/auth/login",
        json={"email": "second-admin@localhost", "password": "newer-secret"},
    )
    assert new_login.status_code == 200
    assert new_login.json()["user"]["role"] == "admin"
