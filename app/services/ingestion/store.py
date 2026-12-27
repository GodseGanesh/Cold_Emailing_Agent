"""One save path for every source: Excel (your data source) + the `contacts` table."""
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
from app.models import Contact
from app.services.linkedin.models import Lead
from app.services.linkedin.parser import EMAIL_RE

log = logging.getLogger(__name__)
_lock = threading.Lock()

COLUMNS = ["email", "recruiter_name", "company", "role", "jd", "source", "post_url", "post_id",
           "exp_min", "exp_max", "skills", "other_emails", "added_at"]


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


def save_lead(lead: Lead) -> dict:
    """status: saved | duplicate | review (missing email/company/role) | error."""
    email = lead.primary_email.strip().lower()
    company, role = lead.company.strip(), lead.matched_role.strip()
    row = {
        "email": email, "recruiter_name": lead.recruiter_name, "company": company, "role": role,
        "jd": lead.jd, "source": lead.source, "post_url": lead.post_url, "post_id": lead.post_id,
        "exp_min": lead.exp_min, "exp_max": lead.exp_max,
        "skills": ", ".join(lead.skill_matches), "other_emails": ", ".join(lead.emails[1:]),
        "added_at": datetime.now().isoformat(timespec="seconds"),
    }
    with _lock:
        if not (email and EMAIL_RE.fullmatch(email) and company and role):
            res = _append("Review", row)
            status = {"ok": "review", "duplicate": "duplicate"}.get(res, "error")
            return {"status": status, "message": "" if status != "error" else res}

        res = _append("Contacts", row)
        if res not in ("ok", "duplicate"):
            return {"status": "error", "message": res}
        with session_scope() as db:
            if db.scalar(select(Contact.id).where(Contact.email == email)):
                return {"status": "duplicate", "message": "This email is already a contact"}
            db.add(Contact(email=email, company=company[:200], role=role[:200],
                           recruiter_name=lead.recruiter_name[:200] or None, jd=lead.jd or None))
    log.info("Saved contact %s (%s) from %s", email, company, lead.source)
    return {"status": "saved", "message": ""}
