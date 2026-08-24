import base64
import hashlib
import hmac
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Annotated, Any, Callable

from fastapi import Depends, HTTPException, Request, Response, status

from app.config import Settings
from app.database import create_session, delete_session, get_session_user, log_activity


SESSION_COOKIE = "ai_employee_session"
CSRF_COOKIE = "ai_employee_csrf"
PBKDF2_ITERATIONS = 600_000
ROLE_ORDER = {"Viewer": 1, "Operator": 2, "Admin": 3}


def hash_password(password: str) -> str:
    if len(password) < 12 or len(password) > 256:
        raise ValueError("Password must be between 12 and 256 characters.")
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ITERATIONS)
    return f"pbkdf2_sha256${PBKDF2_ITERATIONS}${base64.b64encode(salt).decode()}${base64.b64encode(digest).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt, expected = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", password.encode(), base64.b64decode(salt), int(iterations))
        return hmac.compare_digest(digest, base64.b64decode(expected))
    except (ValueError, TypeError):
        return False


def _hash_token(token: str) -> str:
    secret = os.getenv("SESSION_SECRET", "development-only-change-me")
    return hmac.new(secret.encode(), token.encode(), hashlib.sha256).hexdigest()


def issue_session(response: Response, user_id: int) -> str:
    settings = Settings.load()
    session_token, csrf_token = secrets.token_urlsafe(48), secrets.token_urlsafe(32)
    create_session(user_id=user_id, session_hash=_hash_token(session_token), csrf_hash=_hash_token(csrf_token), ttl_seconds=settings.session_ttl_seconds)
    response.set_cookie(SESSION_COOKIE, session_token, httponly=True, secure=settings.secure_cookies, samesite="lax", max_age=settings.session_ttl_seconds, path="/")
    response.set_cookie(CSRF_COOKIE, csrf_token, httponly=False, secure=settings.secure_cookies, samesite="lax", max_age=settings.session_ttl_seconds, path="/")
    return csrf_token


def clear_session(request: Request, response: Response) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        delete_session(_hash_token(token))
    response.delete_cookie(SESSION_COOKIE, path="/")
    response.delete_cookie(CSRF_COOKIE, path="/")


async def current_user(request: Request) -> dict[str, Any]:
    token = request.cookies.get(SESSION_COOKIE)
    user = get_session_user(_hash_token(token)) if token else None
    if user is None or not user["is_active"]:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Authentication required.")
    request.state.user_id = user["id"]
    return user


def require_role(minimum_role: str) -> Callable:
    async def dependency(request: Request, user: Annotated[dict[str, Any], Depends(current_user)]) -> dict[str, Any]:
        if ROLE_ORDER[user["role"]] < ROLE_ORDER[minimum_role]:
            log_activity(event_type="Permission denied", description=f"User #{user['id']} was denied {request.method} {request.url.path}.", user_id=user["id"], entity_type="security")
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Permission denied.")
        return user
    return dependency


ViewerUser = Annotated[dict[str, Any], Depends(require_role("Viewer"))]
OperatorUser = Annotated[dict[str, Any], Depends(require_role("Operator"))]
AdminUser = Annotated[dict[str, Any], Depends(require_role("Admin"))]


async def require_csrf(request: Request, user: Annotated[dict[str, Any], Depends(current_user)]) -> None:
    cookie = request.cookies.get(CSRF_COOKIE, "")
    header = request.headers.get("X-CSRF-Token", "")
    if not cookie or not header or not hmac.compare_digest(cookie, header) or not hmac.compare_digest(_hash_token(header), user["csrf_hash"]):
        log_activity(event_type="Permission denied", description=f"CSRF validation failed for user #{user['id']}.", user_id=user["id"], entity_type="security")
        raise HTTPException(status_code=403, detail="CSRF validation failed.")


@dataclass
class _Bucket:
    values: deque[float]


class RateLimiter:
    def __init__(self) -> None:
        self._values: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window: int) -> None:
        now = time.monotonic()
        with self._lock:
            values = self._values[key]
            while values and values[0] <= now - window:
                values.popleft()
            if len(values) >= limit:
                raise HTTPException(status_code=429, detail="Too many requests. Try again later.")
            values.append(now)

    def reset(self) -> None:
        with self._lock:
            self._values.clear()


rate_limiter = RateLimiter()


def enforce_rate_limit(request: Request, category: str, user_id: int | None = None, login: bool = False) -> None:
    settings = Settings.load()
    host = request.client.host if request.client else "unknown"
    limit = settings.login_rate_limit if login else settings.action_rate_limit
    rate_limiter.check(f"{category}:{user_id or host}", limit, settings.rate_limit_window_seconds)
