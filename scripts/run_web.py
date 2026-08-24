import os

import uvicorn
from dotenv import load_dotenv

from app.config import Settings


def main() -> None:
    load_dotenv()
    settings = Settings.load()
    uvicorn.run(
        "app.main:app",
        host=os.getenv("HOST", "0.0.0.0"),
        port=int(os.getenv("PORT", "8000")),
        workers=max(1, int(os.getenv("WEB_CONCURRENCY", "1"))),
        proxy_headers=True,
        forwarded_allow_ips=settings.trusted_proxy_ips,
        access_log=False,
    )


if __name__ == "__main__":
    main()
