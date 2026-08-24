import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from app.database import DB_PATH


def main() -> None:
    backup_dir = Path(os.getenv("BACKUP_DIR", "/backups"))
    backup_dir.mkdir(parents=True, exist_ok=True)
    destination = backup_dir / f"leads-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.db"
    with sqlite3.connect(DB_PATH) as source, sqlite3.connect(destination) as target:
        source.backup(target)
    destination.chmod(0o600)
    print(f"Backup created: {destination.name}")


if __name__ == "__main__":
    main()
