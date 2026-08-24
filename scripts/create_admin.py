import os

from dotenv import load_dotenv

from app.database import create_user, init_db
from app.security import hash_password


def main() -> None:
    load_dotenv()
    email = os.getenv("BOOTSTRAP_ADMIN_EMAIL", "").strip()
    password = os.getenv("BOOTSTRAP_ADMIN_PASSWORD", "")
    if not email or not password:
        raise SystemExit("Set BOOTSTRAP_ADMIN_EMAIL and BOOTSTRAP_ADMIN_PASSWORD before running this command.")
    init_db()
    user = create_user(email, hash_password(password), role="Admin")
    print(f"Admin user #{user['id']} created.")


if __name__ == "__main__":
    main()
