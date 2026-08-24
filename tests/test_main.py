import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import database, main


client = TestClient(main.app)


def test_root() -> None:
    response = client.get("/")

    assert response.status_code == 200
    assert response.json() == {"message": "AI Employee is running"}


def test_ask_requires_api_key(monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = client.post("/ask", json={"question": "Hello"})

    assert response.status_code == 503
    assert response.json() == {"detail": "OPENAI_API_KEY is not configured."}


def test_ask_returns_openai_answer_without_creating_lead(monkeypatch, tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()

    class FakeResponses:
        async def create(self, **kwargs):
            model = kwargs["model"]
            instructions = kwargs["instructions"]
            input = kwargs["input"]
            assert model == "gpt-5.4-mini"
            assert input == "What services do you offer?"
            assert "تصميم مواقع الشركات" in instructions
            assert "سياسة الإلغاء" not in instructions
            assert "Jag har inte den informationen i företagets tillgängliga underlag" in instructions
            assert kwargs["tools"] == [main.CREATE_LEAD_TOOL]
            return SimpleNamespace(
                id="response-1",
                output=[],
                output_text="We design company websites.",
            )

    closed = []

    class FakeOpenAI:
        def __init__(self, *, api_key: str):
            assert api_key == "test-key"
            self.responses = FakeResponses()

        async def close(self):
            closed.append(True)

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(main, "AsyncOpenAI", FakeOpenAI)

    async def fake_retrieve(client, question: str) -> list[str]:
        assert isinstance(client, FakeOpenAI)
        assert question == "What services do you offer?"
        return ["الخدمات:\n- تصميم مواقع الشركات."]

    monkeypatch.setattr(main, "retrieve_relevant_chunks", fake_retrieve)

    response = client.post(
        "/ask",
        json={"question": "What services do you offer?"},
    )

    assert response.status_code == 200
    assert response.json() == {"answer": "We design company websites."}
    assert database.list_leads() == []
    assert closed == [True]


def test_ask_returns_clear_fallback_without_context(monkeypatch) -> None:
    class FakeResponses:
        async def create(self, **kwargs):
            return SimpleNamespace(
                id="response-1",
                output=[],
                output_text="This answer must not be returned.",
            )

    class FakeOpenAI:
        def __init__(self, *, api_key: str):
            assert api_key == "test-key"
            self.responses = FakeResponses()

    async def fake_retrieve(client, question: str) -> list[str]:
        return []

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(main, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(main, "retrieve_relevant_chunks", fake_retrieve)

    response = client.post("/ask", json={"question": "ما لون شعار الشركة؟"})

    assert response.status_code == 200
    assert response.json() == {
        "answer": "Jag har inte den informationen i företagets tillgängliga underlag."
    }


def test_ask_executes_create_lead_tool(monkeypatch, tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()

    tool_call = SimpleNamespace(
        type="function_call",
        name="create_lead",
        call_id="call-123",
        arguments=json.dumps(
            {
                "name": "أحمد",
                "email": "ahmed@example.com",
                "interest": "تصميم موقع",
            },
            ensure_ascii=False,
        ),
    )

    class FakeResponses:
        def __init__(self):
            self.calls = 0

        async def create(self, **kwargs):
            self.calls += 1
            if self.calls == 1:
                assert kwargs["tool_choice"] == "auto"
                return SimpleNamespace(
                    id="response-1",
                    output=[tool_call],
                    output_text="",
                )

            assert kwargs["previous_response_id"] == "response-1"
            assert kwargs["input"][0]["type"] == "function_call_output"
            assert kwargs["input"][0]["call_id"] == "call-123"
            assert kwargs["tool_choice"] == "none"
            return SimpleNamespace(
                id="response-2",
                output=[],
                output_text="تم تسجيل اهتمامك بنجاح.",
            )

    class FakeOpenAI:
        def __init__(self, *, api_key: str):
            self.responses = FakeResponses()

    async def fake_retrieve(client, question: str) -> list[str]:
        return ["الخدمات:\n- تصميم مواقع الشركات."]

    async def fake_qualify(client, lead: dict) -> dict:
        assert lead["email"] == "ahmed@example.com"
        return {
            "score": 88,
            "status": "Hot",
            "qualification_reason": "نية واضحة واهتمام محدد.",
        }

    async def fake_email_draft(client, lead: dict, company_context: list[str]):
        assert "تصميم مواقع الشركات" in company_context[0]
        return database.create_email_draft(
            lead_id=lead["id"],
            subject="متابعة اهتمامك بتصميم موقع",
            body="مرحبًا أحمد، شكرًا لاهتمامك بتصميم موقع.",
        )

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(main, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(main, "retrieve_relevant_chunks", fake_retrieve)
    monkeypatch.setattr(main, "qualify_lead", fake_qualify)
    monkeypatch.setattr(main, "create_automatic_email_draft", fake_email_draft)

    response = client.post(
        "/ask",
        json={
            "question": "اسمي أحمد، بريدي ahmed@example.com وأنا مهتم بتصميم موقع"
        },
    )

    assert response.status_code == 200
    assert response.json() == {"answer": "تم تسجيل اهتمامك بنجاح."}
    saved_lead = database.list_leads()[0]
    assert saved_lead["email"] == "ahmed@example.com"
    assert saved_lead["score"] == 88
    assert saved_lead["status"] == "Hot"
    assert saved_lead["qualification_reason"] == "نية واضحة واهتمام محدد."
    saved_task = database.list_tasks()[0]
    assert saved_task["lead_id"] == saved_lead["id"]
    assert saved_task["priority"] == "High"
    assert saved_task["status"] == "Pending"
    saved_draft = database.list_email_drafts()[0]
    assert saved_draft["lead_id"] == saved_lead["id"]
    assert saved_draft["status"] == "Draft"
    assert saved_draft["sent_at"] is None


def test_leads_endpoint(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    database.create_lead("سارة", "sara@example.com", "متجر إلكتروني")

    response = client.get("/leads")

    assert response.status_code == 200
    assert response.json()[0]["name"] == "سارة"
    assert response.json()[0]["email"] == "sara@example.com"
    assert response.json()[0]["score"] is None
    assert response.json()[0]["status"] == "Unqualified"
    assert response.json()[0]["qualification_reason"] is None


def test_company_knowledge_contains_required_information() -> None:
    knowledge = main.load_company_knowledge()

    for section in (
        "Nordic Digital Solutions AB – företagsbeskrivning",
        "Tjänst: Företagswebbplatser",
        "Tjänst: E-handel",
        "Tjänst: AI-agenter för interna arbetsflöden",
        "Tjänst: RAG och kunskapsassistenter",
        "Tjänst: Integrationer",
        "Priser",
        "Målgrupper",
        "AI-säkerhet och mänsklig kontroll",
        "Så genomförs ett projekt",
        "Uppskattade leveranstider",
        "Betalningsvillkor",
        "Support och underhåll",
        "Öppettider",
        "Avbokningspolicy",
        "Kontaktuppgifter",
    ):
        assert section in knowledge

    assert "Företagswebbplats kostar från 15 000 SEK" in knowledge
    assert "mänskligt godkännande" in knowledge
    assert "kontakt@nordic-digital.example" in knowledge
    assert knowledge.count("Vanliga frågor:") >= 10
    assert knowledge.count("Kundscenario:") >= 3
