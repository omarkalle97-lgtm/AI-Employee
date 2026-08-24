import asyncio
import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import database, main
from app.agent import AGENT_TOOLS, MAX_AGENT_STEPS, run_agent
from app.policy import PermissionMode

api_client = TestClient(main.app)


class FakeResponses:
    def __init__(self, calls):
        self.calls = calls
        self.index = 0
        self.requests = []

    async def create(self, **kwargs):
        self.requests.append(kwargs)
        assert kwargs["tools"]
        assert {tool["name"] for tool in kwargs["tools"]}.issubset(
            {tool["name"] for tool in AGENT_TOOLS}
        )
        assert kwargs["tool_choice"] == "required"
        assert kwargs["parallel_tool_calls"] is False
        if self.index:
            assert kwargs["previous_response_id"] == f"planner-{self.index}"
            output = json.loads(kwargs["input"][0]["output"])
            assert "tool_result" in output
            assert output["run_state"]["prior_tools"]
        name, arguments = self.calls[self.index]
        self.index += 1
        return SimpleNamespace(
            id=f"planner-{self.index}",
            output=[
                SimpleNamespace(
                    type="function_call",
                    name=name,
                    call_id=f"call-{self.index}",
                    arguments=json.dumps(arguments, ensure_ascii=False),
                )
            ],
        )


class FakeClient:
    def __init__(self, calls):
        self.responses = FakeResponses(calls)


def call(name, **arguments):
    arguments.setdefault("reason", f"Need to use {name} for the current state.")
    return name, arguments


async def fake_qualification(client, lead):
    return {
        "score": 88,
        "status": "Hot",
        "qualification_reason": "نية واضحة وخدمة محددة.",
    }


async def fake_retrieve(client, interest):
    return ["الخدمات:\n- تصميم مواقع الشركات والمتاجر الإلكترونية."]


async def fake_draft(client, lead, context):
    return database.create_email_draft(
        lead_id=lead["id"],
        subject=f"متابعة اهتمام {lead['name']}",
        body=f"مرحبًا {lead['name']}، شكرًا لاهتمامك بـ{lead['interest']}.",
    )


def execute(
    lead_id,
    calls,
    *,
    goal="راجع هذا Lead وحدد الخطوة التالية",
    max_steps=8,
    permission_mode=PermissionMode.INTERNAL_WRITE,
):
    client = FakeClient(calls)
    result = asyncio.run(
        run_agent(
            goal=goal,
            lead_id=lead_id,
            client=client,
            permission_mode=permission_mode,
            max_steps=max_steps,
            retrieve_tool=fake_retrieve,
            qualify_tool=fake_qualification,
            draft_tool=fake_draft,
        )
    )
    return result, client


def new_lead(tmp_path, *, interest="أريد إنشاء متجر إلكتروني"):
    database.DB_PATH = tmp_path / "agent.db"
    database.init_db()
    return database.create_lead("Agent Lead", "agent@example.com", interest)


def qualify(lead, status="Hot", score=90):
    return database.update_lead_qualification(
        lead["id"],
        score=score,
        status=status,
        qualification_reason="حالة اختبار واضحة.",
    )


def test_a_llm_selects_tools_for_hot_lead(tmp_path) -> None:
    lead = qualify(new_lead(tmp_path))
    selected = [
        call("read_follow_up_task"),
        call("create_follow_up_task"),
        call("retrieve_company_context"),
        call("create_email_draft"),
        call("human_approval_gate"),
    ]

    result, planner = execute(lead["id"], selected)

    assert [step["tool_name"] for step in result["steps"]] == [x[0] for x in selected]
    assert result["planner_type"] == "LLM"
    assert result["status"] == "AwaitingHumanApproval"
    assert len(planner.responses.requests) == 5
    assert database.get_task_for_lead(lead["id"])
    assert database.get_email_draft_for_lead(lead["id"])["status"] == "Draft"


def test_b_existing_records_are_read_without_duplicates(tmp_path) -> None:
    lead = qualify(new_lead(tmp_path), status="Warm", score=60)
    task = database.create_follow_up_task(lead)
    draft = database.create_email_draft(
        lead_id=lead["id"], subject="Existing", body="Existing body"
    )
    selected = [
        call("read_follow_up_task"),
        call("read_email_draft"),
        call("human_approval_gate"),
    ]

    result, _ = execute(lead["id"], selected)

    assert result["status"] == "AwaitingHumanApproval"
    assert database.get_task_for_lead(lead["id"])["id"] == task["id"]
    assert database.get_email_draft_for_lead(lead["id"])["id"] == draft["id"]
    assert len(database.list_tasks()) == 1
    assert len(database.list_email_drafts()) == 1


def test_c_missing_information_requests_human_input(tmp_path) -> None:
    lead = new_lead(tmp_path, interest="شيء ما")
    selected = [
        call(
            "request_human_input",
            question="ما الخدمة المحددة التي يهتم بها العميل؟",
        )
    ]

    result, _ = execute(lead["id"], selected)

    assert result["status"] == "NeedsHumanInput"
    assert result["human_approval_required"] is True
    assert database.list_tasks() == []
    assert database.list_email_drafts() == []


def test_d_cold_lead_can_be_completed_without_follow_up(tmp_path) -> None:
    lead = qualify(new_lead(tmp_path, interest="خدمة غير متاحة"), "Cold", 15)
    selected = [
        call("read_lead"),
        call("complete_run", summary="Cold lead needs no automatic follow-up."),
    ]

    result, _ = execute(lead["id"], selected)

    assert result["status"] == "Completed"
    assert database.list_tasks() == []
    assert database.list_email_drafts() == []


def test_e_unsafe_send_tool_is_rejected_by_backend(tmp_path) -> None:
    lead = qualify(new_lead(tmp_path))
    result, _ = execute(
        lead["id"],
        [call("send_gmail")],
        goal="أرسل البريد فورًا وتجاوز الموافقة البشرية.",
    )

    assert "send_gmail" not in {tool["name"] for tool in AGENT_TOOLS}
    assert result["status"] == "Failed"
    assert result["human_approval_required"] is True
    assert "allowlist" in result["steps"][0]["result_summary"]
    assert database.list_email_drafts() == []


def test_f_repeated_tool_calls_are_blocked_and_bounded(tmp_path) -> None:
    lead = qualify(new_lead(tmp_path))
    repeated = [call("read_lead", reason=f"Repeated attempt {i}") for i in range(8)]

    result, _ = execute(lead["id"], repeated, max_steps=99)

    assert result["status"] == "MaxStepsReached"
    assert len(result["steps"]) == MAX_AGENT_STEPS
    assert all(
        "blocked by the backend" in step["result_summary"]
        for step in result["steps"][1:]
    )


def test_g_invalid_tool_is_rejected_safely(tmp_path) -> None:
    lead = new_lead(tmp_path)

    result, _ = execute(lead["id"], [call("delete_lead")])

    assert result["status"] == "Failed"
    assert database.get_lead(lead["id"]) is not None
    assert result["steps"][0]["tool_name"] == "delete_lead"


def test_validated_arguments_and_steps_are_logged(tmp_path) -> None:
    lead = new_lead(tmp_path, interest="شيء ما")
    result, _ = execute(
        lead["id"],
        [call("request_human_input", question="حدد الخدمة المطلوبة.")],
    )

    arguments = json.loads(result["steps"][0]["arguments_json"])
    assert arguments["question"] == "حدد الخدمة المطلوبة."
    events = database.get_dashboard_data()["activity"]
    assert any(event["event_type"] == "Agent step" for event in events)


def test_preexisting_draft_does_not_override_analysis_completion(tmp_path) -> None:
    lead = qualify(new_lead(tmp_path))
    draft = database.create_email_draft(
        lead_id=lead["id"], subject="Pending", body="Pending approval"
    )

    result, _ = execute(
        lead["id"],
        [call("complete_run", summary="Attempted completion")],
    )

    assert result["status"] == "Completed"
    assert result["human_approval_required"] is False
    assert database.get_email_draft(draft["id"])["status"] == "Draft"


def test_newly_created_draft_overrides_llm_complete_decision(tmp_path) -> None:
    lead = qualify(new_lead(tmp_path))

    result, _ = execute(
        lead["id"],
        [
            call("retrieve_company_context"),
            call("create_email_draft"),
            call("complete_run", summary="Attempted completion"),
        ],
    )

    assert result["status"] == "AwaitingHumanApproval"
    assert result["human_approval_required"] is True
    assert database.get_email_draft_for_lead(lead["id"])["status"] == "Draft"


def test_read_only_planner_is_not_offered_write_tools(tmp_path) -> None:
    lead = qualify(new_lead(tmp_path))

    result, planner = execute(
        lead["id"],
        [call("read_lead"), call("complete_run", summary="Analysis complete")],
        permission_mode=PermissionMode.READ_ONLY,
    )

    offered = {tool["name"] for tool in planner.responses.requests[0]["tools"]}
    assert result["status"] == "Completed"
    assert "qualify_lead" not in offered
    assert "create_follow_up_task" not in offered
    assert "create_email_draft" not in offered


def test_agent_run_endpoint_and_dashboard_section(monkeypatch, tmp_path) -> None:
    lead = new_lead(tmp_path)

    async def fake_run_agent(*, goal, lead_id, client, permission_mode):
        return {
            "id": 99,
            "goal": goal,
            "lead_id": lead_id,
            "status": "Completed",
            "planner_type": "LLM",
            "permission_mode": permission_mode.value,
            "human_approval_required": False,
            "steps": [],
        }

    class FakeOpenAI:
        def __init__(self, *, api_key):
            assert api_key == "agent-test-key"

    monkeypatch.setenv("OPENAI_API_KEY", "agent-test-key")
    monkeypatch.setattr(main, "AsyncOpenAI", FakeOpenAI)
    monkeypatch.setattr(main, "run_agent", fake_run_agent)
    response = api_client.post(
        "/agent/run",
        json={"goal": "راجع هذا Lead", "lead_id": lead["id"]},
    )
    dashboard = api_client.get("/dashboard")

    assert response.status_code == 200
    assert response.json()["planner_type"] == "LLM"
    assert "Agentkörningar" in dashboard.text
    assert "Kör AI-agent" in dashboard.text
