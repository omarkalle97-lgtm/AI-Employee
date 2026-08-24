import pytest

from app import main
from app.security import current_user, rate_limiter, require_csrf


async def _legacy_admin():
    return {"id": 999999, "email": "legacy-tests@example.com", "role": "Admin", "is_active": 1, "csrf_hash": "test"}


async def _legacy_csrf():
    return None


@pytest.fixture(autouse=True)
def authenticated_legacy_tests(request):
    """Keep pre-security endpoint tests focused; security-marked tests use real auth."""
    rate_limiter.reset()
    if request.node.get_closest_marker("security") is None:
        main.app.dependency_overrides[current_user] = _legacy_admin
        main.app.dependency_overrides[require_csrf] = _legacy_csrf
    yield
    main.app.dependency_overrides.clear()
    rate_limiter.reset()
