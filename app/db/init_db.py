"""Create tables. Phase 0 uses create_all; switch to Alembic once the schema settles."""
import json
import logging

from sqlalchemy import MetaData, Table, inspect, select, text, update

from app.db.base import Base
from app.db.session import engine
from app import models  # noqa: F401  (registers models on Base.metadata)
from app.models import LeadRecord

log = logging.getLogger(__name__)

_LEAD_RECORD_COLUMNS = {
    "author_name": "VARCHAR(250)",
    "author_profile_url": "TEXT",
    "author_headline": "TEXT",
    "recruiter_name": "VARCHAR(250)",
    "company": "VARCHAR(250)",
    "company_source": "VARCHAR(40)",
    "matched_role": "VARCHAR(250)",
    "location": "VARCHAR(250)",
    "emails": "JSON",
    "contact_links": "JSON",
    "contact_info_text": "TEXT",
    "jd": "TEXT",
    "needs_review": "BOOLEAN",
    "exp_min": "INTEGER",
    "exp_max": "INTEGER",
    "skill_matches": "JSON",
    "match_score": "INTEGER",
    "warnings": "JSON",
    "scraped_at": "VARCHAR(50)",
}


def _migrate_flat_lead_records() -> None:
    """Add search-result columns and copy fields from the earlier extracted_data JSON."""
    with engine.begin() as conn:
        inspector = inspect(conn)
        if "lead_records" not in inspector.get_table_names():
            return
        existing = {column["name"] for column in inspector.get_columns("lead_records")}
        for name, sql_type in _LEAD_RECORD_COLUMNS.items():
            if name not in existing:
                conn.execute(text(f"ALTER TABLE lead_records ADD COLUMN {name} {sql_type}"))

    # Older installations have an extracted_data JSON column. Keep it as a backup
    # and copy its values into the new first-class columns without overwriting data.
    with engine.begin() as conn:
        table = Table("lead_records", MetaData(), autoload_with=conn)
        if "extracted_data" not in table.c:
            return
        for row in conn.execute(select(table)).mappings():
            data = row.get("extracted_data")
            if isinstance(data, str):
                try:
                    data = json.loads(data)
                except json.JSONDecodeError:
                    log.warning("Could not migrate legacy lead JSON for lead_record_id=%s", row["id"])
                    continue
            if not isinstance(data, dict):
                continue
            values = {
                name: data[name]
                for name in _LEAD_RECORD_COLUMNS
                if row[name] is None and name in data
            }
            if values:
                conn.execute(
                    update(LeadRecord.__table__).where(LeadRecord.id == row["id"]).values(**values)
                )


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    _migrate_flat_lead_records()
    log.info("Database tables ready; lead_records uses flat search-result fields")
