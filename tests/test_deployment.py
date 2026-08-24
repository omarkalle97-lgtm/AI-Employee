import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from openai import OpenAIError

from app import database, gmail_service, main
from app.config import Settings, validate_production_settings
from app.observability import safe_log
from app.security import CSRF_COOKIE, hash_password


@pytest.fixture
def deployment_db(tmp_path, monkeypatch):
    database.DB_PATH = tmp_path / "deployment.db"
    database.init_db()
    monkeypatch.setenv("OPENAI_API_KEY", "deployment-test-key")
    return tmp_path


@pytest.mark.security
def test_health_ready_and_protected_dashboard(deployment_db):
    client = TestClient(main.app)
    assert main.app.debug is False
    assert client.get("/health").json() == {"status": "ok"}
    assert client.get("/ready").status_code == 200
    assert client.get("/dashboard").status_code == 401


def test_ready_fails_safely_without_required_dependency(deployment_db, monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY")
    response = TestClient(main.app).get("/ready")
    assert response.status_code == 503
    assert response.json() == {"status": "not_ready"}
    assert str(database.DB_PATH) not in response.text


def test_request_id_is_generated_and_trusted_only_when_configured(deployment_db, monkeypatch):
    client = TestClient(main.app)
    monkeypatch.setenv("TRUST_UPSTREAM_REQUEST_ID", "false")
    generated = client.get("/health", headers={"X-Request-ID": "upstream-id"}).headers["x-request-id"]
    assert generated != "upstream-id" and len(generated) == 36
    monkeypatch.setenv("TRUST_UPSTREAM_REQUEST_ID", "true")
    assert client.get("/health", headers={"X-Request-ID": "trusted-id"}).headers["x-request-id"] == "trusted-id"
    assert client.get("/health", headers={"X-Request-ID": "bad id\nvalue"}).headers["x-request-id"] != "bad id\nvalue"


def test_production_validation_and_secure_cookie(deployment_db, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.delenv("SESSION_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="secrets"):
        validate_production_settings()
    monkeypatch.setenv("SESSION_SECRET", "production-test-session-secret-32chars")
    monkeypatch.setenv("METRICS_TOKEN", "production-test-metrics-token-32chars")
    validate_production_settings()
    database.create_user("admin@example.com", hash_password("Production-test-password"), role="Admin")
    client = TestClient(main.app, base_url="https://testserver")
    response = client.post("/login", json={"email": "admin@example.com", "password": "Production-test-password"})
    assert response.status_code == 200
    assert any("Secure" in value and "HttpOnly" in value for value in response.headers.get_list("set-cookie"))


def test_production_rejects_short_session_and_metrics_tokens(deployment_db, monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("SESSION_SECRET", "short")
    monkeypatch.setenv("METRICS_TOKEN", "also-short")

    with pytest.raises(RuntimeError, match="at least 32 characters"):
        validate_production_settings()


def test_proxy_trust_is_explicit_and_openai_timeout_is_configured(monkeypatch):
    source = Path("scripts/run_web.py").read_text()
    assert "forwarded_allow_ips=settings.trusted_proxy_ips" in source
    captured = {}
    class FakeOpenAI:
        def __init__(self, **kwargs):
            captured.update(kwargs)
    monkeypatch.setenv("OPENAI_TIMEOUT_SECONDS", "17")
    monkeypatch.setattr(main, "AsyncOpenAI", FakeOpenAI)
    main.openai_client("not-a-real-key")
    assert captured == {"api_key": "not-a-real-key", "timeout": 17.0}


def test_metrics_are_protected_and_contain_no_sensitive_values(deployment_db, monkeypatch):
    monkeypatch.setenv("METRICS_TOKEN", "metrics-test-token")
    client = TestClient(main.app)
    assert client.get("/metrics").status_code == 401
    response = client.get("/metrics", headers={"Authorization": "Bearer metrics-test-token"})
    assert response.status_code == 200
    assert "ai_employee_http_requests_total" in response.text
    assert "deployment-test-key" not in response.text


def test_structured_logging_filters_unknown_sensitive_fields(caplog):
    with caplog.at_level("INFO", logger="ai_employee"):
        safe_log("test_event", request_id="request-1", password="never-log", api_key="never-log")
    payload = json.loads(caplog.records[-1].message)
    assert payload["event"] == "test_event" and payload["request_id"] == "request-1"
    assert "password" not in payload and "api_key" not in payload and "never-log" not in caplog.text


def test_scheduler_lease_allows_one_owner_and_safe_takeover(deployment_db):
    assert database.acquire_service_lease("scheduler", "owner-a", 60) is True
    assert database.acquire_service_lease("scheduler", "owner-b", 60) is False
    database.release_service_lease("scheduler", "owner-a")
    assert database.acquire_service_lease("scheduler", "owner-b", 60) is True


def test_two_workers_cannot_claim_same_work_item(deployment_db):
    lead = database.create_lead("Worker", "worker@example.com", "موقع")
    database.enqueue_work_item(work_type="new_lead_review", lead_id=lead["id"], source_entity_id=lead["id"], goal="review", permission_mode="read_only", priority="Low")
    first = database.claim_next_work_item()
    second = database.claim_next_work_item()
    assert first is not None and second is None


def test_gmail_timeout_has_no_automatic_retry(monkeypatch):
    calls = []
    def slow_send(**kwargs):
        calls.append(1)
        time.sleep(0.05)
        return "late"
    monkeypatch.setattr(gmail_service, "_send_email_sync", slow_send)
    monkeypatch.setattr(gmail_service.Settings, "load", classmethod(lambda cls: SimpleNamespace(gmail_timeout_seconds=0.01)))
    with pytest.raises(gmail_service.GmailSendError, match="not retried"):
        asyncio.run(gmail_service.send_email_via_gmail(to="safe@example.com", subject="safe", body="safe"))
    assert calls == [1]


@pytest.mark.security
def test_openai_failure_is_safe_and_does_not_expose_details(deployment_db, monkeypatch):
    database.create_user("operator@example.com", hash_password("Operator-test-password"), role="Operator")
    lead = database.create_lead("OpenAI", "openai@example.com", "موقع")
    async def unavailable(**kwargs):
        raise OpenAIError("upstream-secret-detail")
    monkeypatch.setattr(main, "run_agent", unavailable)
    client = TestClient(main.app)
    assert client.post("/login", json={"email": "operator@example.com", "password": "Operator-test-password"}).status_code == 200
    response = client.post("/agent/run", headers={"X-CSRF-Token": client.cookies.get(CSRF_COOKIE)}, json={"goal": "راجع", "lead_id": lead["id"]})
    assert response.status_code == 502
    assert "upstream-secret-detail" not in response.text


def test_docker_excludes_secrets_and_runs_non_root():
    dockerfile = Path("Dockerfile").read_text()
    dockerignore = Path(".dockerignore").read_text()
    assert "USER app" in dockerfile and "--reload" not in dockerfile
    for secret_file in (".env", "credentials.json", "token.json"):
        assert secret_file in dockerignore
