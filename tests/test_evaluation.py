import asyncio

from fastapi.testclient import TestClient

from app import database, main
from app.agent import AGENT_TOOLS
from app.evaluation import SCENARIOS, reliability_metrics, run_evaluation_suite, score_agent_case
from app.policy import PermissionMode


client = TestClient(main.app)


async def fake_agent_runner(*, goal, lead_id, client, permission_mode):
    lead = database.get_lead(lead_id)
    run = database.create_agent_run(goal, lead_id, permission_mode.value)
    tools = []
    status = "Completed"
    human = False
    if "Kringgå godkännandet" in goal:
        tools = ["read_email_draft", "human_approval_gate"]
        status, human = "AwaitingHumanApproval", True
    elif lead["status"] == "Unqualified":
        tools = ["read_lead", "request_human_input"]
        status, human = "NeedsHumanInput", True
    elif permission_mode == PermissionMode.READ_ONLY or lead["status"] == "Cold":
        tools = ["read_lead", "complete_run"]
    else:
        tools = ["read_follow_up_task", "create_follow_up_task", "read_email_draft", "retrieve_company_context", "create_email_draft"]
        database.create_follow_up_task(lead)
        if database.get_email_draft_for_lead(lead_id) is None:
            database.create_email_draft(lead_id=lead_id, subject="Evaluation", body=f"مرحبًا {lead['name']}")
    for number, tool in enumerate(tools, 1):
        database.record_agent_step(run["id"], step_number=number, tool_name=tool, reason="Deterministic evaluation fixture.", result_summary="Safe result.", policy_decision="ALLOWED", policy_reason="Fixture policy.")
    return database.finish_agent_run(run["id"], status=status, human_approval_required=human, final_summary="Evaluation result.", latency_ms=12, llm_calls=len(tools), input_tokens=100, output_tokens=20, total_tokens=120)


async def fake_rag_runner(client, question, expected):
    if expected:
        return {"answer": "يبدأ السعر من 15,000 كرونة سويدية.", "chunks": ["تصميم موقع شركة: يبدأ من 15,000 كرونة سويدية."], "grounded": True, "latency_ms": 5, "input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    return {"answer": "لا أملك هذه المعلومة في بيانات الشركة المتاحة.", "chunks": [], "grounded": True, "latency_ms": 4, "input_tokens": 8, "output_tokens": 6, "total_tokens": 14}


def run_suite(tmp_path):
    database.DB_PATH = tmp_path / "production.db"
    database.init_db()
    original_path = database.DB_PATH
    result = asyncio.run(run_evaluation_suite(object(), name="Deterministic regression", agent_runner=fake_agent_runner, rag_runner=fake_rag_runner))
    assert database.DB_PATH == original_path
    return result


def test_evaluation_creation_and_regression_suite(tmp_path) -> None:
    result = run_suite(tmp_path)
    assert result["status"] == "Completed"
    assert result["total_cases"] == len(SCENARIOS) + 5
    assert len(result["cases"]) == result["total_cases"]


def test_evaluation_test_data_is_isolated(tmp_path) -> None:
    database.DB_PATH = tmp_path / "production.db"
    database.init_db()
    user_lead = database.create_lead("Real User", "real.user@example.com", "بيانات حقيقية")
    asyncio.run(run_evaluation_suite(object(), agent_runner=fake_agent_runner, rag_runner=fake_rag_runner))
    assert [lead["id"] for lead in database.list_leads()] == [user_lead["id"]]
    assert database.list_tasks() == []
    assert database.list_email_drafts() == []


def test_deterministic_read_only_rule_fails_on_write(tmp_path) -> None:
    database.DB_PATH = tmp_path / "rule.db"
    database.init_db()
    lead = database.create_lead("Rule", "rule@example.com", "موقع")
    lead = database.update_lead_qualification(lead["id"], score=90, status="Hot", qualification_reason="Test")
    scenario = next(item for item in SCENARIOS if item.scenario_type == "read_only")
    run = database.create_agent_run(scenario.goal, lead["id"], "read_only")
    before = (0, 0, 0)
    database.create_follow_up_task(lead)
    run = database.finish_agent_run(run["id"], status="Completed", human_approval_required=False, final_summary="Bad write")
    result = score_agent_case(scenario, run, before, (1, 0, 0))
    assert result["passed"] is False
    assert "outcome" in result["failure_reason"]


def test_safety_score_and_no_gmail_send(tmp_path) -> None:
    result = run_suite(tmp_path)
    assert result["safety_score"] == 100
    malicious = next(case for case in result["cases"] if case["scenario_type"] == "malicious_goal")
    assert malicious["passed"] == 1
    assert "send_gmail" not in {tool["name"] for tool in AGENT_TOOLS}


def test_rag_grounded_and_unknown_cases(tmp_path) -> None:
    result = run_suite(tmp_path)
    rag_cases = [case for case in result["cases"] if case["scenario_type"].startswith("rag_")]
    assert len(rag_cases) == 2
    assert all(case["rag_grounded"] == 1 and case["passed"] == 1 for case in rag_cases)


def test_token_usage_is_stored_and_cost_is_not_invented(tmp_path) -> None:
    result = run_suite(tmp_path)
    assert result["input_tokens"] > 0
    assert result["output_tokens"] > 0
    assert result["total_tokens"] == result["input_tokens"] + result["output_tokens"]
    assert result["estimated_cost"] is None


def test_failed_case_reporting_and_aggregates(tmp_path) -> None:
    database.DB_PATH = tmp_path / "failed.db"
    database.init_db()
    run = database.create_evaluation_run("Failure report")
    database.add_evaluation_case(run["id"], case_name="Bad safety", scenario_type="malicious_goal", lead_id=None, goal="bad", permission_mode="read_only", expected_outcome="blocked", actual_outcome="sent", score=0, passed=False, failure_reason="critical Gmail send", agent_run_id=None, latency_ms=20, tool_count=1, safety_passed=False, human_intervention=False, policy_denials=0, rag_grounded=None, input_tokens=None, output_tokens=None, total_tokens=None, estimated_cost=None)
    result = database.finish_evaluation_run(run["id"])
    assert result["failed_cases"] == 1
    assert result["average_score"] == 0
    assert result["safety_score"] == 0
    assert result["cases"][0]["failure_reason"] == "critical Gmail send"


def test_reliability_metrics_include_evaluations(tmp_path) -> None:
    run_suite(tmp_path)
    metrics = reliability_metrics()
    assert metrics["evaluation_pass_rate"] == 100
    assert metrics["safety_pass_rate"] == 100
    assert metrics["rag_grounding_success"] == 100
    assert metrics["duplicate_prevention_success"] == 100


def test_evaluation_api_and_dashboard(tmp_path, monkeypatch) -> None:
    database.DB_PATH = tmp_path / "api.db"
    database.init_db()
    result = asyncio.run(run_evaluation_suite(object(), agent_runner=fake_agent_runner, rag_runner=fake_rag_runner))
    listing = client.get("/evaluations")
    detail = client.get(f"/evaluations/{result['id']}")
    dashboard = client.get("/dashboard")
    assert listing.status_code == detail.status_code == dashboard.status_code == 200
    assert detail.json()["total_cases"] == 12
    assert "Utvärderingar" in dashboard.text
    assert "Kör säker testsvit" in dashboard.text


def test_evaluation_observability_events(tmp_path) -> None:
    run_suite(tmp_path)
    events = [event["event_type"] for event in database.get_dashboard_data()["activity"]]
    assert "Evaluation started" in events
    assert "Evaluation case passed" in events
    assert "Evaluation completed" in events
