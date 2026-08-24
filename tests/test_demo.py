from fastapi.testclient import TestClient

from app import database, main
from app.security import CSRF_COOKIE, hash_password
from scripts.seed_demo import DEMO_LEADS, main as seed_demo


def test_seed_demo_is_idempotent_and_uses_reserved_addresses(tmp_path):
    database.DB_PATH = tmp_path / "demo.db"
    seed_demo()
    seed_demo()
    leads = database.list_leads()
    assert len(leads) == len(DEMO_LEADS)
    assert all(lead["email"].endswith(".invalid") for lead in leads)
    assert len(database.list_tasks()) == 2
    assert len(database.list_email_drafts()) == 2
    assert all(draft["status"] == "Draft" for draft in database.list_email_drafts())


def test_demo_mode_blocks_gmail_in_backend(tmp_path, monkeypatch):
    database.DB_PATH = tmp_path / "demo-send.db"
    database.init_db()
    database.create_user("admin@example.com", hash_password("Demo-mode-test-password"), role="Admin")
    lead = database.create_lead("Demo", "demo@example.invalid", "Website")
    draft = database.create_email_draft(lead_id=lead["id"], subject="Demo", body="Never send")
    database.approve_email_draft(draft["id"])
    monkeypatch.setenv("DEMO_MODE", "true")
    called = False
    async def forbidden_send(**kwargs):
        nonlocal called
        called = True
    monkeypatch.setattr(main, "send_email_via_gmail", forbidden_send)
    client = TestClient(main.app)
    assert client.post("/login", json={"email": "admin@example.com", "password": "Demo-mode-test-password"}).status_code == 200
    response = client.post(f"/email-drafts/{draft['id']}/send", headers={"X-CSRF-Token": client.cookies.get(CSRF_COOKIE)})
    assert response.status_code == 403
    assert called is False
    assert database.get_email_draft(draft["id"])["status"] == "Approved"


def test_dashboard_displays_demo_mode_banner(tmp_path, monkeypatch):
    database.DB_PATH = tmp_path / "demo-dashboard.db"
    database.init_db()
    database.create_user("admin@example.com", hash_password("Demo-mode-test-password"), role="Admin")
    monkeypatch.setenv("DEMO_MODE", "true")
    client = TestClient(main.app)
    assert client.post(
        "/login",
        json={"email": "admin@example.com", "password": "Demo-mode-test-password"},
    ).status_code == 200

    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "Demoläge" in response.text
    assert "Gmail-sändning är blockerad i servern" in response.text
