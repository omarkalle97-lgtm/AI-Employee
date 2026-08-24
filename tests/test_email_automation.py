import asyncio
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import database, main
from app.email_automation import create_automatic_email_draft


client = TestClient(main.app)


class FakeResponses:
    def __init__(self):
        self.calls = 0

    async def create(self, **kwargs):
        self.calls += 1
        payload = json.loads(kwargs["input"])
        lead = payload["lead"]
        context = "\n".join(payload["company_context"])
        assert kwargs["text"]["format"]["type"] == "json_schema"
        assert lead["email"] not in context
        result = {
            "subject": f"متابعة اهتمامك بـ{lead['interest']}",
            "body": (
                f"مرحبًا {lead['name']}، شكرًا لاهتمامك بـ{lead['interest']}. "
                f"{context}"
            ),
        }
        return SimpleNamespace(output_text=json.dumps(result, ensure_ascii=False))


class FakeOpenAI:
    def __init__(self):
        self.responses = FakeResponses()


def qualified_lead(name: str, email: str, status: str, score: int) -> dict:
    lead = database.create_lead(name, email, "تصميم موقع شركة")
    return database.update_lead_qualification(
        lead["id"],
        score=score,
        status=status,
        qualification_reason="سبب تجريبي.",
    )


def run_draft(client, lead):
    return asyncio.run(
        create_automatic_email_draft(
            client,
            lead,
            ["الخدمات:\n- تصميم مواقع الشركات."],
        )
    )


def test_hot_lead_creates_draft_with_correct_customer_data(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("أحمد", "ahmed@example.com", "Hot", 90)

    draft = run_draft(FakeOpenAI(), lead)

    assert draft["lead_id"] == lead["id"]
    assert draft["status"] == "Draft"
    assert draft["sent_at"] is None
    assert "أحمد" in draft["body"]
    assert "تصميم موقع شركة" in draft["subject"]
    assert "تصميم مواقع الشركات" in draft["body"]


def test_warm_lead_creates_draft(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("سارة", "sara@example.com", "Warm", 60)

    draft = run_draft(FakeOpenAI(), lead)

    assert draft["lead_id"] == lead["id"]
    assert draft["status"] == "Draft"


def test_cold_lead_does_not_create_draft(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("سامي", "sami@example.com", "Cold", 20)
    openai_client = FakeOpenAI()

    draft = run_draft(openai_client, lead)

    assert draft is None
    assert openai_client.responses.calls == 0
    assert database.list_email_drafts() == []


def test_duplicate_draft_is_prevented_before_second_openai_call(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("نور", "noor@example.com", "Hot", 85)
    openai_client = FakeOpenAI()

    first = run_draft(openai_client, lead)
    second = run_draft(openai_client, lead)

    assert first == second
    assert openai_client.responses.calls == 1
    assert len(database.list_email_drafts()) == 1


def test_email_draft_endpoints_return_list_and_single_draft(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("ريم", "reem@example.com", "Warm", 55)
    draft = run_draft(FakeOpenAI(), lead)

    list_response = client.get("/email-drafts")
    detail_response = client.get(f"/email-drafts/{draft['id']}")

    assert list_response.status_code == 200
    assert list_response.json()[0]["lead_id"] == lead["id"]
    assert detail_response.status_code == 200
    assert detail_response.json() == draft
