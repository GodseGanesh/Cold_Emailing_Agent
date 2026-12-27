"""Gmail API: create drafts or send, with the resume PDF attached.

One-time login: `python -m scripts.gmail_auth` (needs credentials.json from Google Cloud).
"""
from __future__ import annotations

import base64
from email.message import EmailMessage
from pathlib import Path

from app.core.config import get_settings

SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]


def authorize(interactive: bool = False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    s = get_settings()
    token = s.resolve(s.gmail_token_file)
    creds = Credentials.from_authorized_user_file(str(token), SCOPES) if token.exists() else None
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
    elif interactive:
        flow = InstalledAppFlow.from_client_secrets_file(str(s.resolve(s.gmail_credentials_file)), SCOPES)
        creds = flow.run_local_server(port=0)
    else:
        raise RuntimeError("Gmail not authorised. Run: python -m scripts.gmail_auth")
    token.write_text(creds.to_json(), encoding="utf-8")
    return creds


def _service():
    from googleapiclient.discovery import build

    return build("gmail", "v1", credentials=authorize(), cache_discovery=False)


def build_message(to: str, subject: str, body: str, attachment: Path | None) -> dict:
    msg = EmailMessage()
    msg["To"], msg["Subject"] = to, subject
    msg.set_content(body)
    if attachment:
        if not attachment.is_file():
            raise FileNotFoundError(f"Resume PDF not found: {attachment}")
        msg.add_attachment(attachment.read_bytes(), maintype="application",
                           subtype="pdf", filename=attachment.name)
    return {"raw": base64.urlsafe_b64encode(msg.as_bytes()).decode()}


def create_draft(*, to: str, subject: str, body: str, attachment: Path | None = None) -> dict:
    """Return {'draft_id': str, 'thread_id': str}."""
    message = build_message(to, subject, body, attachment)
    res = _service().users().drafts().create(userId="me", body={"message": message}).execute()
    return {"draft_id": res["id"], "thread_id": res["message"].get("threadId")}


def send_email(*, to: str, subject: str, body: str, attachment: Path | None = None) -> dict:
    message = build_message(to, subject, body, attachment)
    res = _service().users().messages().send(userId="me", body=message).execute()
    return {"draft_id": None, "thread_id": res.get("threadId")}


def send_draft(draft_id: str) -> dict:
    """Send an existing Gmail draft, preserving its exact reviewed content and attachments."""
    res = _service().users().drafts().send(
        userId="me", body={"id": draft_id}
    ).execute()
    return {"draft_id": None, "thread_id": res.get("threadId"), "message_id": res.get("id")}
