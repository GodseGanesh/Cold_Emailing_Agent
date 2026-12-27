"""Persist full lead sources separately from eligible email-pipeline contacts."""
from __future__ import annotations

import logging
import threading
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import session_scope
from app.models import Contact, LeadRecord
from app.services.linkedin.models import Lead
from app.services.linkedin.parser import EMAIL_RE, make_post_id, pick_links

log = logging.getLogger(__name__)
_lock = threading.Lock()

COLUMNS = ["email", "recruiter_name", "company", "role", "jd", "source", "post_url", "post_id",
           "author_profile_url", "contact_links", "exp_min", "exp_max", "skills", "other_emails", "added_at"]


def excel_path() -> Path:
    s = get_settings()
    return s.resolve(s.leads_excel)


def _append(sheet: str, row: dict) -> str:
    """Append by header name. Returns 'ok', 'duplicate' or an error message."""
    path = excel_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        wb = load_workbook(path) if path.exists() else Workbook()
        if not path.exists():
            wb.active.title = "Contacts"
        ws = wb[sheet] if sheet in wb.sheetnames else wb.create_sheet(sheet)
        header = [c.value for c in ws[1] if c.value]
        for col in COLUMNS:
            if col not in header:
                header.append(col)
                ws.cell(row=1, column=len(header), value=col)

        key = "email" if sheet == "Contacts" else "post_id"
        if row.get(key):
            idx = header.index(key)
            for values in ws.iter_rows(min_row=2, values_only=True):
                if str(values[idx] or "").lower() == str(row[key]).lower():
                    return "duplicate"

        r = ws.max_row + 1
        for i, col in enumerate(header, 1):
            value = row.get(col)
            if isinstance(value, str):
                value = ILLEGAL_CHARACTERS_RE.sub("", value)[:32000]
            cell = ws.cell(row=r, column=i, value=value)
            if isinstance(value, str):
                cell.data_type = "s"  # scraped text must never run as a formula
        wb.save(path)
        return "ok"
    except PermissionError:
        return "Excel file is open. Close it and save again"


def _upsert_record(
    db,
    lead: Lead,
    *,
    status: str,
    skip_reason: str | None = None,
    reviewed_data: dict | None = None,
    contact_id: int | None = None,
    preserve_terminal: bool = False,
    preserve_existing_data: bool = False,
) -> LeadRecord:
    record = db.scalar(select(LeadRecord).where(LeadRecord.post_id == lead.post_id))
    if record is None:
        record = LeadRecord(post_id=lead.post_id, source=lead.source, status=status)
        db.add(record)

    terminal_record = preserve_terminal and record.status in {"review", "saved", "duplicate"}
    record.source = lead.source
    record.post_url = lead.post_url or None
    record.query = lead.query or None
    record.raw_text = lead.raw_text or lead.jd or None
    record.raw_links = lead.raw_links or None
    record.contact_info_text = lead.contact_info_text or None
    has_structured_data = bool(record.company or record.matched_role or record.emails)
    preserve_payload = terminal_record or (preserve_existing_data and has_structured_data)
    if not preserve_payload:
        record.author_name = lead.author_name or None
        record.author_profile_url = lead.author_profile_url or None
        record.author_headline = lead.author_headline or None
        record.recruiter_name = lead.recruiter_name or None
        record.company = lead.company or None
        record.company_source = lead.company_source or None
        record.matched_role = lead.matched_role or None
        record.location = lead.location or None
        record.emails = lead.emails or None
        record.contact_links = lead.contact_links or None
        record.jd = lead.jd or None
        record.needs_review = lead.needs_review
        record.exp_min = lead.exp_min
        record.exp_max = lead.exp_max
        record.skill_matches = lead.skill_matches or None
        record.match_score = lead.match_score
        record.warnings = lead.warnings or None
        record.scraped_at = lead.scraped_at
    if not terminal_record:
        record.skip_reason = skip_reason
        record.status = status
    if reviewed_data is not None:
        record.reviewed_data = reviewed_data
    if contact_id is not None:
        record.contact_id = contact_id
    return record


def record_lead_preview(lead: Lead) -> int:
    """Persist an extraction immediately, before the user decides whether to save a contact."""
    with _lock:
        with session_scope() as db:
            record = _upsert_record(db, lead, status="preview", preserve_terminal=True)
            db.flush()
            return record.id


def record_skipped_post(raw: dict, *, query: str, reason: str) -> int:
    """Keep rejected search posts too, with raw text, links, and the filter reason."""
    text = raw.get("text") or ""
    links = list(raw.get("links") or [])
    urn = raw.get("urn") or ""
    post_url, author_url = pick_links(urn, links)
    lead = Lead(
        post_id=make_post_id(urn, text), source="linkedin_search", query=query,
        post_url=post_url, author_profile_url=author_url, raw_text=text, raw_links=links,
    )
    with _lock:
        with session_scope() as db:
            record = _upsert_record(db, lead, status="skipped", skip_reason=reason,
                                    preserve_terminal=True, preserve_existing_data=True)
            db.flush()
            return record.id


def save_lead(lead: Lead, *, extracted_lead: Lead | None = None) -> dict:
    """Save a source record always; create a pipeline contact only when fields are valid."""
    snapshot = extracted_lead or lead
    # Commit source data first so a later Excel/database error cannot erase the extraction.
    record_id = record_lead_preview(snapshot)
    email = lead.primary_email.strip().lower()
    company, role = lead.company.strip(), lead.matched_role.strip()
    valid_email = bool(email and EMAIL_RE.fullmatch(email))
    row = {
        "email": email, "recruiter_name": lead.recruiter_name, "company": company, "role": role,
        "jd": lead.jd, "source": lead.source, "post_url": lead.post_url, "post_id": lead.post_id,
        "author_profile_url": lead.author_profile_url,
        "contact_links": ", ".join(lead.contact_links),
        "exp_min": lead.exp_min, "exp_max": lead.exp_max,
        "skills": ", ".join(lead.skill_matches), "other_emails": ", ".join(lead.emails[1:]),
        "added_at": datetime.now().isoformat(timespec="seconds"),
    }
    reviewed_data = {
        "email": email, "company": company, "role": role,
        "recruiter_name": lead.recruiter_name, "jd": lead.jd,
    }

    with _lock:
        if not (valid_email and company and role):
            res = _append("Review", row)
            status = {"ok": "review", "duplicate": "duplicate"}.get(res, "error")
            message = (
                "Saved to the Excel Review sheet and lead_records. A valid email, company, "
                "and role are required before adding a row to contacts."
                if status == "review" else
                "This post is already in Excel Review; the lead record remains in lead_records."
                if status == "duplicate" else res
            )
            if status == "error":
                log.error("Could not save lead to Excel Review: %s", res)
            else:
                log.warning(
                    "Lead saved for review: lead_record_id=%s contacts_db=not_inserted "
                    "email_valid=%s company_present=%s role_present=%s",
                    record_id, valid_email, bool(company), bool(role),
                )
            with session_scope() as db:
                _upsert_record(db, snapshot, status="review", reviewed_data=reviewed_data)
            return {"status": status, "message": message, "lead_record_id": record_id}

        res = _append("Contacts", row)
        if res not in ("ok", "duplicate"):
            log.error("Lead stored in lead_records id=%s; Excel Contacts write failed: %s", record_id, res)
            return {"status": "error", "message": res, "lead_record_id": record_id}

        try:
            with session_scope() as db:
                contact = db.scalar(select(Contact).where(Contact.email == email))
                if contact is not None:
                    _upsert_record(db, snapshot, status="duplicate", reviewed_data=reviewed_data,
                                   contact_id=contact.id)
                    log.info(
                        "Lead record linked to existing contact: lead_record_id=%s contact_id=%s",
                        record_id, contact.id,
                    )
                    return {
                        "status": "duplicate",
                        "message": "This email already exists in contacts; the source post is preserved in lead_records.",
                        "lead_record_id": record_id,
                    }
                contact = Contact(email=email, company=company[:200], role=role[:200],
                                  recruiter_name=lead.recruiter_name[:200] or None,
                                  jd=lead.jd or None)
                db.add(contact)
                db.flush()
                _upsert_record(db, snapshot, status="saved", reviewed_data=reviewed_data,
                               contact_id=contact.id)
        except Exception:
            log.exception(
                "Lead record %s is preserved; contacts database insert failed after Excel write",
                record_id,
            )
            raise

    log.info(
        "Lead saved: lead_record_id=%s contact_id=%s Excel=Contacts database=contacts source=%s",
        record_id, contact.id, lead.source,
    )
    return {
        "status": "saved",
        "message": "Full source saved to lead_records; recipient saved to Excel Contacts and contacts table.",
        "lead_record_id": record_id,
        "contact_id": contact.id,
    }
