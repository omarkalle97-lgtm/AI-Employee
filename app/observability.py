import hmac
import json
import logging
import os
import re
import threading
import time
import uuid
from collections import Counter
from typing import Any

from app.config import Settings


logger = logging.getLogger("ai_employee")
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
logger.setLevel(os.getenv("LOG_LEVEL", "INFO").upper())
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_lock = threading.Lock()
_request_counts: Counter[tuple[str, str, int]] = Counter()
_request_latency_ms: Counter[tuple[str, str]] = Counter()


def safe_log(event: str, *, level: str = "info", **fields: Any) -> None:
    payload = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "level": level.upper(), "event": event}
    allowed = {"request_id", "method", "path", "status", "latency_ms", "user_id", "agent_run_id", "work_item_id", "message"}
    payload.update({key: value for key, value in fields.items() if key in allowed and value is not None})
    getattr(logger, level if level in {"debug", "info", "warning", "error"} else "info")(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def request_id_for(header_value: str | None) -> str:
    if Settings.load().trust_request_id and header_value and REQUEST_ID_PATTERN.fullmatch(header_value):
        return header_value
    return str(uuid.uuid4())


def record_request(method: str, path: str, status: int, latency_ms: int) -> None:
    normalized = re.sub(r"/\d+", "/{id}", path)
    with _lock:
        _request_counts[(method, normalized, status)] += 1
        _request_latency_ms[(method, normalized)] += latency_ms


def prometheus_metrics() -> str:
    with _lock:
        lines = ["# HELP ai_employee_http_requests_total HTTP requests.", "# TYPE ai_employee_http_requests_total counter"]
        for (method, path, status), value in sorted(_request_counts.items()):
            lines.append(f'ai_employee_http_requests_total{{method="{method}",path="{path}",status="{status}"}} {value}')
        lines.extend(["# HELP ai_employee_http_request_latency_ms_total Total HTTP request latency.", "# TYPE ai_employee_http_request_latency_ms_total counter"])
        for (method, path), value in sorted(_request_latency_ms.items()):
            lines.append(f'ai_employee_http_request_latency_ms_total{{method="{method}",path="{path}"}} {value}')
    return "\n".join(lines) + "\n"


def metrics_token_valid(authorization: str | None) -> bool:
    expected = os.getenv("METRICS_TOKEN")
    if not expected or not authorization or not authorization.startswith("Bearer "):
        return False
    return hmac.compare_digest(authorization[7:], expected)


def configure_error_monitoring() -> None:
    dsn = os.getenv("SENTRY_DSN")
    if not dsn:
        return
    try:
        import sentry_sdk
        sentry_sdk.init(dsn=dsn, environment=Settings.load().environment, send_default_pii=False, traces_sample_rate=float(os.getenv("SENTRY_TRACES_SAMPLE_RATE", "0")))
        safe_log("error_monitoring_enabled")
    except ImportError:
        safe_log("error_monitoring_unavailable", level="warning", message="Sentry SDK is not installed; application continues without remote monitoring.")
