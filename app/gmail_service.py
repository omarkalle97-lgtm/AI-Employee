import asyncio
import base64
import os
from email.message import EmailMessage
from pathlib import Path

from app.config import Settings


PROJECT_ROOT = Path(__file__).resolve().parent.parent
GMAIL_SCOPES = ["https://www.googleapis.com/auth/gmail.send"]


class GmailSendError(RuntimeError):
    """A safe, user-facing Gmail configuration or delivery error."""


def _configured_path(variable: str, default: str) -> Path:
    path = Path(os.getenv(variable, default))
    return path if path.is_absolute() else PROJECT_ROOT / path


def gmail_credentials_path() -> Path:
    return _configured_path("GMAIL_CREDENTIALS_FILE", "credentials.json")


def gmail_token_path() -> Path:
    return _configured_path("GMAIL_TOKEN_FILE", "token.json")


def _save_token(credentials) -> None:
    token_path = gmail_token_path()
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    token_path.chmod(0o600)


def _load_credentials():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError as exc:
        raise GmailSendError("Gmail API dependencies are not installed.") from exc

    token_path = gmail_token_path()
    if not token_path.exists():
        raise GmailSendError(
            "Gmail OAuth is not connected. Run the Gmail authorization script first."
        )

    try:
        credentials = Credentials.from_authorized_user_file(
            token_path,
            GMAIL_SCOPES,
        )
        if credentials.expired and credentials.refresh_token:
            credentials.refresh(Request())
            _save_token(credentials)
    except Exception as exc:
        raise GmailSendError(
            "Gmail OAuth credentials could not be loaded or refreshed."
        ) from exc

    if not credentials.valid:
        raise GmailSendError("Gmail OAuth authorization is invalid or expired.")
    return credentials


def _send_email_sync(*, to: str, subject: str, body: str) -> str:
    try:
        from googleapiclient.discovery import build
        from googleapiclient.errors import HttpError
    except ImportError as exc:
        raise GmailSendError("Gmail API dependencies are not installed.") from exc

    message = EmailMessage()
    message["To"] = to
    message["Subject"] = subject
    message.set_content(body)
    raw_message = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")

    try:
        service = build(
            "gmail",
            "v1",
            credentials=_load_credentials(),
            cache_discovery=False,
        )
        result = (
            service.users()
            .messages()
            .send(userId="me", body={"raw": raw_message})
            .execute()
        )
    except GmailSendError:
        raise
    except HttpError as exc:
        raise GmailSendError("Gmail API could not send the message.") from exc
    except Exception as exc:
        raise GmailSendError("The Gmail message could not be sent.") from exc

    message_id = result.get("id")
    if not message_id:
        raise GmailSendError("Gmail did not confirm that the message was sent.")
    return message_id


async def send_email_via_gmail(*, to: str, subject: str, body: str) -> str:
    """Send an approved draft through Gmail without blocking the API event loop."""
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_send_email_sync, to=to, subject=subject, body=body),
            timeout=Settings.load().gmail_timeout_seconds,
        )
    except TimeoutError as exc:
        raise GmailSendError("Gmail API timed out before confirming delivery; the message was not retried automatically.") from exc
