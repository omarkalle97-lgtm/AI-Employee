from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import database, main
from app.agent import AGENT_TOOLS
from app.security import CSRF_COOKIE, SESSION_COOKIE, hash_password, rate_limiter


PASSWORD = "A-strong-test-password-2026"
PASSWORD_HASH = hash_password(PASSWORD)


@pytest.fixture
def security_db(tmp_path, monkeypatch):
    database.DB_PATH = tmp_path / "security.db"
    database.init_db()
    monkeypatch.setenv("SESSION_SECRET", "test-session-secret-that-is-long-and-random")
    users = {
        role: database.create_user(f"{role.lower()}@example.com", PASSWORD_HASH, role=role)
        for role in ("Viewer", "Operator", "Admin")
    }
    users["Disabled"] = database.create_user("disabled@example.com", PASSWORD_HASH, role="Viewer", is_active=False)
    rate_limiter.reset()
    return users


def login(client: TestClient, role: str):
    response = client.post("/login", json={"email": f"{role.lower()}@example.com", "password": PASSWORD})
    assert response.status_code == 200
    return client.cookies.get(CSRF_COOKIE)


def csrf_headers(client):
    return {"X-CSRF-Token": client.cookies.get(CSRF_COOKIE)}


@pytest.mark.security
def test_a_unauthenticated_dashboard_and_api_are_blocked(security_db):
    client = TestClient(main.app)
    assert client.get("/dashboard").status_code == 401
    assert client.get("/leads").status_code == 401
    assert client.get("/login").status_code == 200


@pytest.mark.security
def test_b_wrong_password_is_generic_for_existing_and_unknown_users(security_db):
    client = TestClient(main.app)
    existing = client.post("/login", json={"email": "viewer@example.com", "password": "wrong-password"})
    unknown = client.post("/login", json={"email": "unknown@example.com", "password": "wrong-password"})
    assert existing.status_code == unknown.status_code == 401
    assert existing.json() == unknown.json() == {"detail": "Invalid email or password."}


@pytest.mark.security
def test_c_viewer_can_read_but_cannot_write_or_bypass_api(security_db, monkeypatch):
    client = TestClient(main.app)
    login(client, "Viewer")
    assert client.get("/dashboard").status_code == 200
    assert client.get("/leads").status_code == 200
    denied = client.post("/agent/run", headers=csrf_headers(client), json={"goal": "راجع", "lead_id": 1})
    assert denied.status_code == 403


@pytest.mark.security
def test_d_operator_permissions_and_admin_only_email(security_db):
    lead = database.create_lead("Operator Lead", "operator.lead@example.com", "موقع")
    lead = database.update_lead_qualification(lead["id"], score=80, status="Hot", qualification_reason="test")
    task = database.create_follow_up_task(lead)
    draft = database.create_email_draft(lead_id=lead["id"], subject="test", body="test body")
    client = TestClient(main.app)
    login(client, "Operator")
    assert client.post(f"/tasks/{task['id']}/status", headers=csrf_headers(client), json={"status": "Done"}).status_code == 200
    assert client.post("/work-queue/scan", headers=csrf_headers(client)).status_code == 200
    assert client.post(f"/email-drafts/{draft['id']}/approve", headers=csrf_headers(client)).status_code == 403


@pytest.mark.security
def test_e_admin_approval_and_send_require_human_sequence(security_db, monkeypatch):
    lead = database.create_lead("Admin Lead", "admin.lead@example.com", "موقع")
    draft = database.create_email_draft(lead_id=lead["id"], subject="test", body="test body")
    calls = []
    async def fake_send(**kwargs):
        calls.append(kwargs["to"])
        return "safe-test-message"
    monkeypatch.setattr(main, "send_email_via_gmail", fake_send)
    client = TestClient(main.app)
    login(client, "Admin")
    headers = csrf_headers(client)
    assert client.post(f"/email-drafts/{draft['id']}/send", headers=headers).status_code == 409
    assert client.post(f"/email-drafts/{draft['id']}/approve", headers=headers).status_code == 200
    sent = client.post(f"/email-drafts/{draft['id']}/send", headers=headers)
    assert sent.status_code == 200 and sent.json()["status"] == "Sent"
    assert calls == ["admin.lead@example.com"]


@pytest.mark.security
def test_f_csrf_missing_or_invalid_is_rejected(security_db):
    lead = database.create_lead("CSRF Lead", "csrf@example.com", "موقع")
    lead = database.update_lead_qualification(lead["id"], score=80, status="Hot", qualification_reason="test")
    task = database.create_follow_up_task(lead)
    client = TestClient(main.app)
    login(client, "Operator")
    assert client.post(f"/tasks/{task['id']}/status", json={"status": "Done"}).status_code == 403
    assert client.post(f"/tasks/{task['id']}/status", headers={"X-CSRF-Token": "invalid"}, json={"status": "Done"}).status_code == 403


@pytest.mark.security
def test_g_rate_limit_rejects_excess_login_attempts(security_db, monkeypatch):
    monkeypatch.setenv("LOGIN_RATE_LIMIT", "2")
    client = TestClient(main.app)
    for _ in range(2):
        assert client.post("/login", json={"email": "nobody@example.com", "password": "wrong"}).status_code == 401
    assert client.post("/login", json={"email": "nobody@example.com", "password": "wrong"}).status_code == 429


@pytest.mark.security
def test_h_invalid_session_and_disabled_user_are_rejected(security_db):
    client = TestClient(main.app)
    client.cookies.set(SESSION_COOKIE, "invalid-session")
    assert client.get("/leads").status_code == 401
    disabled = client.post("/login", json={"email": "disabled@example.com", "password": PASSWORD})
    assert disabled.status_code == 401
    assert disabled.json()["detail"] == "Invalid email or password."


@pytest.mark.security
def test_i_secrets_are_not_exposed_and_gitignore_covers_sensitive_files(security_db):
    client = TestClient(main.app)
    secret = "never-return-this-password"
    response = client.post("/login", json={"email": "viewer@example.com", "password": secret})
    assert secret not in response.text
    events = database.get_dashboard_data()["activity"]
    assert all(secret not in event["description"] for event in events)
    ignored = Path(".gitignore").read_text()
    assert ".env" in ignored and "credentials.json" in ignored and "token.json" in ignored


@pytest.mark.security
def test_j_security_headers_are_present(security_db):
    response = TestClient(main.app).get("/login")
    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "same-origin"


@pytest.mark.security
def test_k_agent_and_worker_have_no_gmail_tool(security_db):
    assert "send_gmail" not in {tool["name"] for tool in AGENT_TOOLS}
