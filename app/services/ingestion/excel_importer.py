"""Import the Contacts sheet (rows you typed or fixed by hand) into the `contacts` table.

Columns: email | recruiter_name | company | role | jd  (email, company, role required).
"""
from __future__ import annotations

from pathlib import Path

from openpyxl import load_workbook
from sqlalchemy import select

from app.db.session import session_scope
from app.models import Contact
from app.services.linkedin.parser import EMAIL_RE

REQUIRED_COLUMNS = ["email", "company", "role"]


def import_contacts(xlsx_path: Path) -> dict:
    """Return {'inserted': n, 'skipped_duplicates': n, 'invalid': [rows...]}."""
    result = {"inserted": 0, "skipped_duplicates": 0, "invalid": []}
    wb = load_workbook(xlsx_path, read_only=True, data_only=True)
    try:
        ws = wb["Contacts"] if "Contacts" in wb.sheetnames else wb.worksheets[0]
        rows = ws.iter_rows(values_only=True)
        header = [str(h or "").strip().lower() for h in next(rows, [])]
        missing = [c for c in REQUIRED_COLUMNS if c not in header]
        if missing:
            raise ValueError(f"Missing columns: {', '.join(missing)}")
        with session_scope() as db:
            seen = set(db.scalars(select(Contact.email)))
            for number, values in enumerate(rows, 2):
                row = {k: str(v).strip() for k, v in zip(header, values) if v is not None}
                if not row:
                    continue
                email = row.get("email", "").lower()
                if not (EMAIL_RE.fullmatch(email) and row.get("company") and row.get("role")):
                    result["invalid"].append(number)
                elif email in seen:
                    result["skipped_duplicates"] += 1
                else:
                    db.add(Contact(email=email, company=row["company"][:200], role=row["role"][:200],
                                   recruiter_name=row.get("recruiter_name", "")[:200] or None,
                                   jd=row.get("jd") or None))
                    seen.add(email)
                    result["inserted"] += 1
    finally:
        wb.close()
    return result
