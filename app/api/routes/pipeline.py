import logging
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException

from app.core.config import get_settings
from app.core.enums import SendMode
from app.core.enums import ContactStatus
from app.db.session import session_scope
from app.models import Contact, EmailDraft
from app.scheduler.scheduler import scheduler_running
from app.services.pipeline.runner import drafts_created_today, run_once, within_business_hours

router = APIRouter(prefix="/pipeline", tags=["pipeline"])
log = logging.getLogger(__name__)


@router.get("/status")
def status() -> dict:
    s = get_settings()
    credentials_file = s.resolve(s.gmail_credentials_file)
    token_file = s.resolve(s.gmail_token_file)
    return {
        "send_mode": s.send_mode.value,
        "scheduler_enabled": s.scheduler_enabled,
        "scheduler_running": scheduler_running(),
        "interval_minutes": s.scheduler_interval_minutes,
        "within_business_hours": within_business_hours(),
        "drafts_today": drafts_created_today(),
        "daily_cap": s.daily_draft_cap,
        "available_modes": [mode.value for mode in SendMode],
        "gmail_credentials_found": credentials_file.is_file(),
        "gmail_token_found": token_file.is_file(),
    }


@router.post("/gmail/authorize")
def authorize_gmail() -> dict:
    """Start the one-time local Google OAuth flow from the UI."""
    try:
        from app.services.gmail.gmail_client import authorize

        authorize(interactive=True)
    except Exception as exc:
        log.exception("Gmail authorization failed")
        raise HTTPException(400, f"Gmail authorization failed: {type(exc).__name__}: {exc}")
    return {"status": "authorized", "message": "Gmail authorization token saved."}


@router.post("/run-once")
def run_pipeline_once(contact_id: int | None = None, mode: SendMode | None = None) -> dict:
    """Process one selected pending contact in dry-run, Gmail-draft, or send mode."""
    return run_once(force=True, contact_id=contact_id, send_mode=mode)


@router.post("/drafts/{draft_id}/send")
def send_saved_draft(draft_id: int) -> dict:
    """Send a generated draft after explicit user confirmation in the UI."""
    with session_scope() as db:
        draft = db.get(EmailDraft, draft_id)
        if draft is None:
            raise HTTPException(404, "Email draft not found")
        contact = db.get(Contact, draft.contact_id)
        if contact is None:
            raise HTTPException(404, "Contact for this draft not found")
        if contact.status != ContactStatus.DRAFTED.value or draft.mode == SendMode.SEND.value:
            raise HTTPException(409, f"Draft cannot be sent while contact status is {contact.status}")
        contact.status = ContactStatus.SENDING.value
        to_email, subject, body = contact.email, draft.subject, draft.body
        gmail_draft_id = draft.gmail_draft_id

    settings = get_settings()
    attachment = settings.resolve(settings.resume_pdf)
    try:
        from app.services.gmail import gmail_client

        if gmail_draft_id:
            result = gmail_client.send_draft(gmail_draft_id)
        else:
            result = gmail_client.send_email(
                to=to_email, subject=subject, body=body, attachment=attachment
            )
    except Exception as exc:
        with session_scope() as db:
            contact = db.get(Contact, draft.contact_id)
            if contact and contact.status == ContactStatus.SENDING.value:
                contact.status = ContactStatus.DRAFTED.value
                contact.error = f"Send failed: {type(exc).__name__}: {exc}"[:2000]
        log.exception("Explicit email send failed for contact_id=%s draft_id=%s",
                      draft.contact_id, draft_id)
        raise HTTPException(502, f"Email send failed: {type(exc).__name__}: {exc}")

    sent_at = datetime.now(timezone.utc)
    with session_scope() as db:
        contact = db.get(Contact, draft.contact_id)
        saved_draft = db.get(EmailDraft, draft_id)
        if contact is None or saved_draft is None:
            raise HTTPException(409, "Contact or draft disappeared after send")
        contact.status = ContactStatus.SENT.value
        contact.sent_at = sent_at
        contact.error = None
        saved_draft.mode = SendMode.SEND.value
        saved_draft.gmail_thread_id = result.get("thread_id") or saved_draft.gmail_thread_id
    log.info("Email sent via UI: contact_id=%s draft_id=%s", draft.contact_id, draft_id)
    return {"status": "sent", "contact_id": draft.contact_id, "draft_id": draft_id,
            "thread_id": result.get("thread_id")}
