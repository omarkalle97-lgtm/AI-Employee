from fastapi.testclient import TestClient

from app import database, main
from app.email_automation import EMAIL_INSTRUCTIONS
from app.localization import sv_label, sv_policy_reason, sv_task_title
from app.qualification import QUALIFICATION_INSTRUCTIONS


client = TestClient(main.app)


def test_login_and_dashboard_use_swedish_language(tmp_path) -> None:
    database.DB_PATH = tmp_path / "swedish-ui.db"
    database.init_db()
    lead = database.create_lead(
        "Åsa Öberg",
        "asa.oberg@example.invalid",
        "Företagswebbplats med tydlig köpavsikt",
    )
    lead = database.update_lead_qualification(
        lead["id"],
        score=91,
        status="Hot",
        qualification_reason="Tydlig köpavsikt och fullständiga kontaktuppgifter.",
    )
    database.create_follow_up_task(lead)

    login = client.get("/login")
    dashboard = client.get("/dashboard")

    assert login.status_code == dashboard.status_code == 200
    assert '<html lang="sv" dir="ltr">' in login.text
    assert "Logga in" in login.text
    assert "Översikt" in dashboard.text
    assert "Potentiella kunder" in dashboard.text
    assert "Följ upp med Åsa Öberg" in dashboard.text
    assert all(character in dashboard.text for character in "åäöÅÖ")


def test_api_contracts_keep_internal_english_values(tmp_path) -> None:
    database.DB_PATH = tmp_path / "swedish-contract.db"
    database.init_db()
    lead = database.create_lead("Demo", "demo@example.invalid", "Företagswebbplats")
    lead = database.update_lead_qualification(
        lead["id"], score=90, status="Hot", qualification_reason="Test"
    )
    task = database.create_follow_up_task(lead)

    lead_payload = client.get("/leads").json()[0]
    task_payload = client.get("/tasks").json()[0]

    assert lead_payload["status"] == "Hot"
    assert task_payload["priority"] == "High"
    assert task_payload["status"] == "Pending"
    assert task["title"].startswith("Följ upp med")
    paths = main.app.openapi()["paths"]
    assert "/agent/run" in paths and "/email-drafts/{draft_id}/send" in paths


def test_swedish_display_mapping_does_not_rename_internal_values() -> None:
    assert sv_label("AwaitingHumanApproval") == "Väntar på mänskligt godkännande"
    assert sv_label("read_only") == "Endast läsning"
    assert sv_task_title("Follow up with Ada") == "Följ upp med Ada"
    assert "endast läsning" in sv_policy_reason(
        "READ tool is allowed in read_only mode."
    )


def test_new_ai_content_prompts_require_professional_swedish() -> None:
    assert "på svenska" in EMAIL_INSTRUCTIONS
    assert "på svenska" in QUALIFICATION_INSTRUCTIONS
    assert "Hitta inte på" in EMAIL_INSTRUCTIONS
