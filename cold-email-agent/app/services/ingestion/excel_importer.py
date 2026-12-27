"""PHASE 1 (not built yet): import recipients from Excel into the `contacts` table.

Expected columns (header row): email | recruiter_name | company | role | jd
- email, company, role are required; recruiter_name and jd optional.
- Dedupe on email (unique). Invalid emails are reported, not inserted.
"""
from __future__ import annotations

from pathlib import Path

REQUIRED_COLUMNS = ["email", "company", "role"]
OPTIONAL_COLUMNS = ["recruiter_name", "jd"]


def import_contacts(xlsx_path: Path) -> dict:
    """Return {'inserted': n, 'skipped_duplicates': n, 'invalid': [rows...]}."""
    raise NotImplementedError("Excel import is built in Phase 1")
