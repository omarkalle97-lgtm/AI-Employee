import asyncio
import signal

from dotenv import load_dotenv

from app.config import validate_production_settings
from app.database import init_db
from app.scheduler import scheduler_loop


def main() -> None:
    load_dotenv()
    validate_production_settings()
    init_db()
    stop_event = asyncio.Event()
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, stop_event.set)
    loop.run_until_complete(scheduler_loop(stop_event))


if __name__ == "__main__":
    main()
