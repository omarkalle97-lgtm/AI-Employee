import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    environment: str
    session_ttl_seconds: int
    secure_cookies: bool
    rate_limit_window_seconds: int
    login_rate_limit: int
    action_rate_limit: int
    service_role: str
    openai_timeout_seconds: float
    gmail_timeout_seconds: float
    worker_poll_seconds: float
    scheduler_lease_seconds: int
    trusted_proxy_ips: str
    trust_request_id: bool
    demo_mode: bool

    @classmethod
    def load(cls) -> "Settings":
        environment = os.getenv("APP_ENV", "development").strip().lower()
        if environment not in {"development", "test", "production"}:
            raise RuntimeError("APP_ENV must be development, test, or production.")
        secure = environment == "production" or os.getenv("SESSION_COOKIE_SECURE", "false").lower() == "true"
        service_role = os.getenv("SERVICE_ROLE", "web").strip().lower()
        if service_role not in {"web", "worker", "scheduler"}:
            raise RuntimeError("SERVICE_ROLE must be web, worker, or scheduler.")
        return cls(
            environment=environment,
            session_ttl_seconds=max(300, int(os.getenv("SESSION_TTL_SECONDS", "28800"))),
            secure_cookies=secure,
            rate_limit_window_seconds=max(1, int(os.getenv("RATE_LIMIT_WINDOW_SECONDS", "60"))),
            login_rate_limit=max(1, int(os.getenv("LOGIN_RATE_LIMIT", "5"))),
            action_rate_limit=max(1, int(os.getenv("ACTION_RATE_LIMIT", "20"))),
            service_role=service_role,
            openai_timeout_seconds=max(1.0, float(os.getenv("OPENAI_TIMEOUT_SECONDS", "60"))),
            gmail_timeout_seconds=max(1.0, float(os.getenv("GMAIL_TIMEOUT_SECONDS", "30"))),
            worker_poll_seconds=max(1.0, float(os.getenv("WORKER_POLL_SECONDS", "5"))),
            scheduler_lease_seconds=max(30, int(os.getenv("SCHEDULER_LEASE_SECONDS", "360"))),
            trusted_proxy_ips=os.getenv("TRUSTED_PROXY_IPS", "127.0.0.1"),
            trust_request_id=os.getenv("TRUST_UPSTREAM_REQUEST_ID", "false").lower() == "true",
            demo_mode=os.getenv("DEMO_MODE", "false").lower() == "true",
        )


def validate_production_settings() -> None:
    settings = Settings.load()
    if settings.environment != "production":
        return
    required_by_role = {
        "web": ["OPENAI_API_KEY", "SESSION_SECRET", "METRICS_TOKEN"],
        "worker": ["OPENAI_API_KEY"],
        "scheduler": [],
    }
    required = required_by_role[settings.service_role]
    missing = [name for name in required if not os.getenv(name)]
    if missing:
        raise RuntimeError("Required production secrets are not configured.")
    if settings.service_role == "web":
        weak = [
            name
            for name in ("SESSION_SECRET", "METRICS_TOKEN")
            if len(os.environ[name]) < 32 or os.environ[name].startswith("replace_")
        ]
        if weak:
            raise RuntimeError(
                "Production security tokens must contain at least 32 characters."
            )
    if settings.service_role == "web" and not settings.secure_cookies:
        raise RuntimeError("Production requires secure session cookies.")
    if settings.service_role == "web" and os.getenv("AUTO_WORKER_ENABLED", "false").lower() == "true":
        raise RuntimeError("Production web service cannot run the scheduler in-process.")
