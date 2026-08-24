from fastapi.testclient import TestClient

from app import database, main


client = TestClient(main.app)


def create_dashboard_records(tmp_path) -> tuple[dict, dict, dict]:
    database.DB_PATH = tmp_path / "dashboard.db"
    database.init_db()
    lead = database.create_lead(
        "سارة التجريبية",
        "sara.dashboard@example.com",
        "تصميم متجر إلكتروني",
    )
    lead = database.update_lead_qualification(
        lead["id"],
        score=82,
        status="Hot",
        qualification_reason="نية شراء واضحة وخدمة محددة.",
    )
    task = database.create_follow_up_task(lead)
    draft = database.create_email_draft(
        lead_id=lead["id"],
        subject="متابعة طلب المتجر الإلكتروني",
        body="مرحبًا سارة، هذه رسالة اختبار للوحة التحكم.",
    )
    return lead, task, draft


def test_dashboard_renders_summary_and_joined_records(tmp_path) -> None:
    create_dashboard_records(tmp_path)

    response = client.get("/dashboard")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "AI Employee" in response.text
    assert "سارة التجريبية" in response.text
    assert "sara.dashboard@example.com" in response.text
    assert "نية شراء واضحة وخدمة محددة." in response.text
    assert "Följ upp med سارة التجريبية" in response.text
    assert "متابعة طلب المتجر الإلكتروني" in response.text
    assert "Potentiell kund skapad" in response.text
    assert "Potentiell kund kvalificerad" in response.text
    assert "Uppgift skapad" in response.text
    assert "E-postutkast skapat" in response.text


def test_dashboard_task_action_uses_existing_api(tmp_path) -> None:
    _, task, _ = create_dashboard_records(tmp_path)

    response = client.post(
        f"/tasks/{task['id']}/status",
        json={"status": "Done"},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "Done"


def test_dashboard_email_actions_never_bypass_human_approval(
    monkeypatch,
    tmp_path,
) -> None:
    _, _, draft = create_dashboard_records(tmp_path)
    sent_to = []

    async def fake_send(*, to: str, subject: str, body: str) -> str:
        sent_to.append(to)
        return "mocked-gmail-message"

    monkeypatch.setattr(main, "send_email_via_gmail", fake_send)

    blocked = client.post(f"/email-drafts/{draft['id']}/send")
    approved = client.post(f"/email-drafts/{draft['id']}/approve")
    sent = client.post(f"/email-drafts/{draft['id']}/send")
    duplicate = client.post(f"/email-drafts/{draft['id']}/send")

    assert blocked.status_code == 409
    assert approved.status_code == 200
    assert approved.json()["status"] == "Approved"
    assert sent.status_code == 200
    assert sent.json()["status"] == "Sent"
    assert duplicate.status_code == 409
    assert sent_to == ["sara.dashboard@example.com"]
    events = [
        event["event_type"]
        for event in database.get_dashboard_data()["activity"]
    ]
    assert "Email approved" in events
    assert "Email sent" in events


def test_dashboard_contains_explicit_send_confirmation(tmp_path) -> None:
    _, _, draft = create_dashboard_records(tmp_path)
    database.approve_email_draft(draft["id"])

    page = client.get("/dashboard")
    script = client.get("/static/dashboard.js")

    assert page.status_code == 200
    assert "send-email" in page.text
    assert script.status_code == 200
    assert "window.confirm" in script.text
    assert "Bekräfta verklig sändning" in script.text
