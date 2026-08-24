from fastapi.testclient import TestClient

from app import database, main
from app.gmail_service import GmailSendError


client = TestClient(main.app)


def create_test_draft(tmp_path) -> dict:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = database.create_lead(
        "أحمد",
        "ahmed@example.com",
        "تصميم موقع شركة",
    )
    return database.create_email_draft(
        lead_id=lead["id"],
        subject="متابعة تصميم الموقع",
        body="مرحبًا أحمد، شكرًا لاهتمامك بتصميم موقع شركة.",
    )


def test_approve_changes_draft_to_approved_without_sending(tmp_path) -> None:
    draft = create_test_draft(tmp_path)

    response = client.post(f"/email-drafts/{draft['id']}/approve")

    assert response.status_code == 200
    assert response.json()["status"] == "Approved"
    assert response.json()["sent_at"] is None


def test_draft_follows_the_complete_state_sequence(tmp_path) -> None:
    draft = create_test_draft(tmp_path)
    assert draft["status"] == "Draft"

    approved = database.approve_email_draft(draft["id"])
    assert approved["status"] == "Approved"

    sending = database.claim_email_draft_for_sending(draft["id"])
    assert sending["status"] == "Sending"

    sent = database.mark_email_draft_sent(draft["id"])
    assert sent["status"] == "Sent"
    assert sent["sent_at"] is not None


def test_send_is_blocked_without_approval(monkeypatch, tmp_path) -> None:
    draft = create_test_draft(tmp_path)
    send_called = False

    async def fake_send(**kwargs):
        nonlocal send_called
        send_called = True

    monkeypatch.setattr(main, "send_email_via_gmail", fake_send)

    response = client.post(f"/email-drafts/{draft['id']}/send")

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Email draft must be Approved before sending."
    }
    assert send_called is False
    assert database.get_email_draft(draft["id"])["status"] == "Draft"


def test_approved_draft_is_sent_to_linked_lead(monkeypatch, tmp_path) -> None:
    draft = create_test_draft(tmp_path)
    database.approve_email_draft(draft["id"])

    async def fake_send(*, to: str, subject: str, body: str) -> str:
        assert to == "ahmed@example.com"
        assert subject == "متابعة تصميم الموقع"
        assert "أحمد" in body
        return "gmail-message-123"

    monkeypatch.setattr(main, "send_email_via_gmail", fake_send)

    response = client.post(f"/email-drafts/{draft['id']}/send")

    assert response.status_code == 200
    assert response.json()["status"] == "Sent"
    assert response.json()["sent_at"] is not None


def test_duplicate_send_is_prevented(monkeypatch, tmp_path) -> None:
    draft = create_test_draft(tmp_path)
    database.approve_email_draft(draft["id"])
    send_count = 0

    async def fake_send(**kwargs) -> str:
        nonlocal send_count
        send_count += 1
        return "gmail-message-123"

    monkeypatch.setattr(main, "send_email_via_gmail", fake_send)

    first = client.post(f"/email-drafts/{draft['id']}/send")
    second = client.post(f"/email-drafts/{draft['id']}/send")

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json() == {"detail": "Email draft has already been sent."}
    assert send_count == 1


def test_failed_send_returns_to_approved(monkeypatch, tmp_path) -> None:
    draft = create_test_draft(tmp_path)
    database.approve_email_draft(draft["id"])

    async def fake_send(**kwargs) -> str:
        raise GmailSendError("Gmail API could not send the message.")

    monkeypatch.setattr(main, "send_email_via_gmail", fake_send)

    response = client.post(f"/email-drafts/{draft['id']}/send")

    assert response.status_code == 502
    assert response.json() == {
        "detail": "Gmail API could not send the message."
    }
    saved = database.get_email_draft(draft["id"])
    assert saved["status"] == "Approved"
    assert saved["sent_at"] is None
