import asyncio
import os
import uuid

from app.config import Settings
from app.database import acquire_service_lease, release_service_lease
from app.observability import safe_log
from app.work_queue import scan_for_work


def auto_worker_enabled() -> bool:
    return os.getenv("AUTO_WORKER_ENABLED", "false").strip().lower() == "true"


def worker_interval_seconds() -> int:
    return max(10, int(os.getenv("AUTO_WORKER_INTERVAL_SECONDS", "300")))


async def scheduler_loop(stop_event: asyncio.Event | None = None) -> None:
    """Discover work under a renewable DB lease; workers process it separately."""
    stop_event = stop_event or asyncio.Event()
    owner_id = str(uuid.uuid4())
    settings = Settings.load()
    try:
        while auto_worker_enabled() and not stop_event.is_set():
            if acquire_service_lease("work-scheduler", owner_id, settings.scheduler_lease_seconds):
                result = scan_for_work()
                safe_log("scheduler_scan", message=f"created={result['created_count']}")
            else:
                safe_log("scheduler_standby")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=worker_interval_seconds())
            except TimeoutError:
                pass
    finally:
        release_service_lease("work-scheduler", owner_id)
