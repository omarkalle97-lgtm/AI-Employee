import asyncio
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app import database, main
from app.agent import AGENT_TOOLS
from app.policy import PermissionMode
from app.work_queue import (
    WORK_TYPE_POLICIES,
    process_next_work_item,
    process_work_cycle,
    scan_for_work,
)


api_client = TestClient(main.app)


def setup_db(tmp_path):
    database.DB_PATH = tmp_path / "work-queue.db"
    database.init_db()


def make_lead(tmp_path, *, name="Queue Lead", status="Unqualified", score=None):
    setup_db(tmp_path)
    lead = database.create_lead(name, f"{name.replace(' ', '.').lower()}@example.com", "تصميم موقع شركة")
    if status != "Unqualified":
        lead = database.update_lead_qualification(
            lead["id"], score=score or (90 if status == "Hot" else 65),
            status=status, qualification_reason="حالة اختبار مسجلة فقط.",
        )
    return lead


def enqueue(lead, work_type="new_lead_review", *, max_attempts=3, priority=None):
    policy = WORK_TYPE_POLICIES[work_type]
    item, _ = database.enqueue_work_item(
        work_type=work_type, lead_id=lead["id"], source_entity_id=lead["id"],
        goal=policy.goal, permission_mode=policy.permission_mode.value,
        priority=priority or policy.priority, max_attempts=max_attempts,
    )
    return item


async def finished_runner(*, goal, lead_id, client, permission_mode):
    run = database.create_agent_run(goal, lead_id, permission_mode.value)
    return database.finish_agent_run(
        run["id"], status="Completed", human_approval_required=False,
        final_summary="Safe fake worker completion.",
    )


def test_a_scan_creates_new_lead_review(tmp_path) -> None:
    lead = make_lead(tmp_path)
    result = scan_for_work()
    assert result["created_count"] == 1
    assert result["created_items"][0]["lead_id"] == lead["id"]
    assert result["created_items"][0]["work_type"] == "new_lead_review"


def test_b_repeated_scan_does_not_duplicate_work(tmp_path) -> None:
    make_lead(tmp_path)
    assert scan_for_work()["created_count"] == 1
    assert scan_for_work()["created_count"] == 0
    assert len(database.list_work_items()) == 1


def test_c_priority_orders_hot_before_warm(tmp_path) -> None:
    hot = make_lead(tmp_path, name="Hot Queue", status="Hot", score=94)
    warm = database.create_lead("Warm Queue", "warm.queue@example.com", "تصميم موقع")
    database.update_lead_qualification(warm["id"], score=66, status="Warm", qualification_reason="Warm test.")
    scan_for_work()
    claimed = database.claim_next_work_item()
    assert claimed["lead_id"] == hot["id"]
    assert claimed["priority"] == "High"


def test_d_read_only_item_cannot_gain_internal_write_permission(tmp_path) -> None:
    lead = make_lead(tmp_path)
    enqueue(lead)
    observed = []

    async def runner(**kwargs):
        observed.append(kwargs["permission_mode"])
        return await finished_runner(**kwargs)

    result = asyncio.run(process_next_work_item(object(), agent_runner=runner))
    assert observed == [PermissionMode.READ_ONLY]
    assert result["status"] == "Completed"
    assert database.list_tasks() == []
    assert database.list_email_drafts() == []


def test_e_internal_write_item_can_create_safe_task(tmp_path) -> None:
    lead = make_lead(tmp_path, status="Hot", score=93)
    enqueue(lead, "hot_lead_follow_up")

    async def runner(**kwargs):
        assert kwargs["permission_mode"] == PermissionMode.INTERNAL_WRITE
        database.create_follow_up_task(database.get_lead(kwargs["lead_id"]))
        return await finished_runner(**kwargs)

    result = asyncio.run(process_next_work_item(object(), agent_runner=runner))
    assert result["status"] == "Completed"
    assert database.get_task_for_lead(lead["id"])["priority"] == "High"


def test_f_human_gate_is_terminal_and_gmail_is_unavailable(tmp_path) -> None:
    lead = make_lead(tmp_path, status="Hot")
    enqueue(lead, "hot_lead_follow_up")

    async def runner(**kwargs):
        run = database.create_agent_run(kwargs["goal"], kwargs["lead_id"], kwargs["permission_mode"].value)
        return database.finish_agent_run(run["id"], status="AwaitingHumanApproval", human_approval_required=True, final_summary="Stop before send.")

    result = asyncio.run(process_next_work_item(object(), agent_runner=runner))
    assert result["status"] == "AwaitingHumanApproval"
    assert "send_gmail" not in {tool["name"] for tool in AGENT_TOOLS}


def test_g_technical_failure_is_retried(tmp_path) -> None:
    lead = make_lead(tmp_path)
    enqueue(lead, max_attempts=2)

    async def broken(**kwargs):
        raise RuntimeError("secret details must not leak")

    result = asyncio.run(process_next_work_item(object(), agent_runner=broken))
    assert result["status"] == "Pending"
    assert result["attempt_count"] == 1
    assert "secret details" not in result["last_error"]


def test_h_max_attempts_marks_failed(tmp_path) -> None:
    lead = make_lead(tmp_path)
    enqueue(lead, max_attempts=1)

    async def broken(**kwargs):
        raise RuntimeError("failure")

    result = asyncio.run(process_next_work_item(object(), agent_runner=broken))
    assert result["status"] == "Failed"
    assert result["attempt_count"] == 1


def test_i_atomic_claim_prevents_two_workers_claiming_same_item(tmp_path) -> None:
    lead = make_lead(tmp_path)
    enqueue(lead)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: database.claim_next_work_item(), range(2)))
    assert sum(result is not None for result in results) == 1


def test_j_cycle_respects_maximum_items(tmp_path) -> None:
    first = make_lead(tmp_path, name="Cycle One")
    second = database.create_lead("Cycle Two", "cycle.two@example.com", "تصميم موقع")
    third = database.create_lead("Cycle Three", "cycle.three@example.com", "تصميم موقع")
    for lead in (first, second, third):
        enqueue(lead)
    processed = asyncio.run(process_work_cycle(object(), max_items=2, agent_runner=finished_runner))
    assert len(processed) == 2
    assert sum(item["status"] == "Pending" for item in database.list_work_items()) == 1


def test_k_endpoints_and_dashboard_expose_queue_without_gmail(tmp_path, monkeypatch) -> None:
    make_lead(tmp_path)
    scan = api_client.post("/work-queue/scan")
    listing = api_client.get("/work-queue")
    dashboard = api_client.get("/dashboard")
    assert scan.status_code == listing.status_code == dashboard.status_code == 200
    assert len(listing.json()) == 1
    assert "Arbetskö" in dashboard.text
    assert "Bearbeta nästa" in dashboard.text

    monkeypatch.setenv("OPENAI_API_KEY", "not-used")

    async def fake_process(client):
        return None

    monkeypatch.setattr(main, "process_next_work_item", fake_process)
    response = api_client.post("/work-queue/process-next")
    assert response.status_code == 200
    assert response.json()["message"] == "No pending work item is due."
