from datetime import datetime

from fastapi.testclient import TestClient

from app import database, main


client = TestClient(main.app)


def qualified_lead(name: str, email: str, status: str, score: int) -> dict:
    lead = database.create_lead(name, email, "تصميم موقع")
    return database.update_lead_qualification(
        lead["id"],
        score=score,
        status=status,
        qualification_reason="سبب تجريبي.",
    )


def test_hot_lead_creates_high_priority_task(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("Hot Lead", "hot@example.com", "Hot", 90)

    task = database.create_follow_up_task(lead)

    assert task["lead_id"] == lead["id"]
    assert task["title"] == "Följ upp med Hot Lead"
    assert task["priority"] == "High"
    assert task["status"] == "Pending"
    assert datetime.fromisoformat(task["due_at"]) > datetime.fromisoformat(
        task["created_at"]
    )


def test_warm_lead_creates_medium_priority_task(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("Warm Lead", "warm@example.com", "Warm", 60)

    task = database.create_follow_up_task(lead)

    assert task["priority"] == "Medium"
    assert task["status"] == "Pending"


def test_cold_lead_does_not_create_task(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("Cold Lead", "cold@example.com", "Cold", 20)

    task = database.create_follow_up_task(lead)

    assert task is None
    assert database.list_tasks() == []


def test_duplicate_task_is_prevented_for_same_lead(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("One Task", "one@example.com", "Hot", 95)

    first = database.create_follow_up_task(lead)
    second = database.create_follow_up_task(lead)

    assert first == second
    assert len(database.list_tasks()) == 1


def test_tasks_endpoints_list_and_update_status(tmp_path) -> None:
    database.DB_PATH = tmp_path / "leads.db"
    database.init_db()
    lead = qualified_lead("API Lead", "api@example.com", "Warm", 55)
    task = database.create_follow_up_task(lead)

    list_response = client.get("/tasks")
    update_response = client.post(
        f"/tasks/{task['id']}/status",
        json={"status": "Done"},
    )

    assert list_response.status_code == 200
    assert list_response.json()[0]["lead_id"] == lead["id"]
    assert update_response.status_code == 200
    assert update_response.json()["status"] == "Done"
    assert database.list_tasks()[0]["status"] == "Done"
