import asyncio
import os
import signal

from dotenv import load_dotenv
from openai import AsyncOpenAI

from app.config import Settings, validate_production_settings
from app.database import init_db
from app.observability import safe_log
from app.work_queue import process_next_work_item


async def worker_loop(stop_event: asyncio.Event) -> None:
    settings = Settings.load()
    client = AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=settings.openai_timeout_seconds)
    safe_log("worker_started")
    while not stop_event.is_set():
        item = await process_next_work_item(client)
        if item:
            safe_log("work_item_finished", work_item_id=item["id"], agent_run_id=item.get("agent_run_id"), message=item["status"])
            continue
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=settings.worker_poll_seconds)
        except TimeoutError:
            pass
    safe_log("worker_stopped")


def main() -> None:
    load_dotenv()
    validate_production_settings()
    init_db()
    stop_event = asyncio.Event()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    loop.run_until_complete(worker_loop(stop_event))


if __name__ == "__main__":
    main()
