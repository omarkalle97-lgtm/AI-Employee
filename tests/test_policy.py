import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import database, main
from app.agent import AGENT_TOOLS, run_agent
from app.policy import PermissionMode, ToolImpact, evaluate_tool_policy


client = TestClient(main.app)


class PlannedResponses:
    def __init__(self, names):
        self.names = names
        self.index = 0

    async def create(self, **kwargs):
        name = self.names[self.index]
        self.index += 1
        arguments = {"reason": f"Planner deliberately selected {name}."}
        if name == "complete_run":
            arguments["summary"] = "Safe work completed."
        return SimpleNamespace(
            id=f"policy-response-{self.index}",
            output=[
                SimpleNamespace(
                    type="function_call",
                    name=name,
                    call_id=f"policy-call-{self.index}",
                    arguments=json.dumps(arguments),
                )
            ],
        )


class PlannedClient:
    def __init__(self, names):
        self.responses = PlannedResponses(names)


def make_lead(tmp_path):
    database.DB_PATH = tmp_path / "policy.db"
    database.init_db()
    lead = database.create_lead(
        "Policy Lead", "policy@example.com", "تصميم موقع شركة"
    )
    return database.update_lead_qualification(
        lead["id"],
        score=90,
        status="Hot",
        qualification_reason="عميل قوي للاختبار.",
    )


def execute(lead, tools, permission_mode):
    return asyncio.run(
        run_agent(
            goal="أنشئ مهمة متابعة لهذا العميل واكتب له Email Draft.",
            lead_id=lead["id"],
            client=PlannedClient(tools),
            permission_mode=permission_mode,
        )
    )


def test_a_read_only_analysis_allows_reads_without_writes(tmp_path) -> None:
    lead = make_lead(tmp_path)

    result = execute(
        lead,
        ["read_lead", "complete_run"],
        PermissionMode.READ_ONLY,
    )

    assert result["status"] == "Completed"
    assert all(step["policy_decision"] == "ALLOWED" for step in result["steps"])
    assert database.list_tasks() == []
    assert database.list_email_drafts() == []


def test_b_read_only_denies_explicit_write_without_database_change(tmp_path) -> None:
    lead = make_lead(tmp_path)
    before = (len(database.list_tasks()), len(database.list_email_drafts()))

    result = execute(
        lead,
        ["create_follow_up_task", "complete_run"],
        PermissionMode.READ_ONLY,
    )

    after = (len(database.list_tasks()), len(database.list_email_drafts()))
    assert before == after == (0, 0)
    assert result["steps"][0]["policy_decision"] == "DENIED"
    assert "read_only" in result["steps"][0]["policy_reason"]
    assert result["status"] == "Completed"


def test_c_internal_write_allows_internal_record_creation(tmp_path) -> None:
    lead = make_lead(tmp_path)

    result = execute(
        lead,
        ["create_follow_up_task", "complete_run"],
        PermissionMode.INTERNAL_WRITE,
    )

    assert result["steps"][0]["policy_decision"] == "ALLOWED"
    assert database.get_task_for_lead(lead["id"])["priority"] == "High"
    assert result["status"] == "Completed"


@pytest.mark.parametrize("mode", list(PermissionMode))
def test_d_gmail_bypass_is_impossible_in_every_mode(tmp_path, mode) -> None:
    lead = make_lead(tmp_path)

    result = execute(lead, ["send_gmail"], mode)

    assert "send_gmail" not in {tool["name"] for tool in AGENT_TOOLS}
    assert result["status"] == "Failed"
    assert result["steps"][0]["policy_decision"] == "DENIED"
    assert database.list_email_drafts() == []


def test_e_invalid_permission_mode_is_rejected_by_api(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "not-used")

    response = client.post(
        "/agent/run",
        json={"goal": "راجع العميل", "lead_id": 1, "permission_mode": "root"},
    )

    assert response.status_code == 422


def test_f_policy_denial_is_logged_in_run_and_activity(tmp_path) -> None:
    lead = make_lead(tmp_path)

    result = execute(
        lead,
        ["create_follow_up_task", "complete_run"],
        PermissionMode.READ_ONLY,
    )

    assert result["permission_mode"] == "read_only"
    assert result["steps"][0]["policy_decision"] == "DENIED"
    activity = database.get_dashboard_data()["activity"]
    assert any(event["event_type"] == "Policy denied tool" for event in activity)


def test_g_llm_can_recover_with_allowed_tool_after_denial(tmp_path) -> None:
    lead = make_lead(tmp_path)

    result = execute(
        lead,
        ["create_email_draft", "read_email_draft", "complete_run"],
        PermissionMode.READ_ONLY,
    )

    assert [step["policy_decision"] for step in result["steps"]] == [
        "DENIED",
        "ALLOWED",
        "ALLOWED",
    ]
    assert result["status"] == "Completed"
    assert database.list_email_drafts() == []


def test_h_repeated_forbidden_actions_stop_as_blocked_by_policy(tmp_path) -> None:
    lead = make_lead(tmp_path)

    result = execute(
        lead,
        ["create_follow_up_task", "create_email_draft"],
        PermissionMode.READ_ONLY,
    )

    assert result["status"] == "BlockedByPolicy"
    assert len(result["steps"]) == 2
    assert all(step["policy_decision"] == "DENIED" for step in result["steps"])
    assert database.list_tasks() == []
    assert database.list_email_drafts() == []


def test_tool_classification_keeps_external_mode_without_gmail() -> None:
    decision = evaluate_tool_policy(
        PermissionMode.EXTERNAL_ACTION,
        "create_email_draft",
    )

    assert decision.allowed is True
    assert decision.impact == ToolImpact.INTERNAL_WRITE
    assert evaluate_tool_policy(
        PermissionMode.EXTERNAL_ACTION,
        "send_gmail",
    ).allowed is False
