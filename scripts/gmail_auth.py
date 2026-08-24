from dotenv import load_dotenv

from app.gmail_service import (
    GMAIL_SCOPES,
    gmail_credentials_path,
    gmail_token_path,
)


def main() -> None:
    load_dotenv()
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError as exc:
        raise SystemExit(
            "Gmail API dependencies are not installed. Run pip install -r requirements.txt."
        ) from exc

    credentials_path = gmail_credentials_path()
    if not credentials_path.exists():
        raise SystemExit(
            f"OAuth client file was not found at {credentials_path}."
        )

    flow = InstalledAppFlow.from_client_secrets_file(
        credentials_path,
        GMAIL_SCOPES,
    )
    credentials = flow.run_local_server(port=0)
    token_path = gmail_token_path()
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    token_path.chmod(0o600)
    print(f"Gmail OAuth connected. Token stored locally at {token_path}")


if __name__ == "__main__":
    main()
