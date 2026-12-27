"""The three ways to add a lead: manual, pasted post / URL, LinkedIn search."""
import logging
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.ingestion.excel_importer import import_contacts
from app.models import LeadRecord
from app.services.ingestion.store import excel_path, record_lead_preview, save_lead
from app.services.linkedin import collector
from app.services.linkedin.browser import LinkedInError
from app.services.linkedin.extractor import lead_from_text, lead_from_url
from app.services.linkedin.models import Lead
from app.services.linkedin.parser import make_post_id

router = APIRouter(prefix="/leads", tags=["leads"])
log = logging.getLogger(__name__)


class ExtractRequest(BaseModel):
    url: str = ""
    text: str = Field("", max_length=30000)


class SaveRequest(BaseModel):
    email: str
    company: str
    role: str
    recruiter_name: str = ""
    jd: str = ""
    post_url: str = ""
    source: Literal["manual", "linkedin_post_paste", "linkedin_post_url"] = "manual"
    lead_snapshot: Lead | None = None


class SearchRequest(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=8)
    skills: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    max_years: int | None = Field(None, ge=0, le=30)
    max_posts: int = Field(30, ge=1, le=100)


# Plain `def` endpoints run in a worker thread, so blocking browser work is fine here.
@router.post("/extract")
def extract(req: ExtractRequest) -> Lead:
    """Persist the complete source/extraction record; contact promotion waits for review."""
    try:
        if req.text.strip():
            lead = lead_from_text(req.text, source="linkedin_post_paste", post_url=req.url.strip())
        elif req.url.strip():
            lead = lead_from_url(req.url)
        else:
            log.warning("Lead extraction rejected: no post text or URL supplied")
            raise HTTPException(422, "Paste a post or a post link")
    except LinkedInError as exc:
        log.warning("Lead extraction failed: %s", exc)
        raise HTTPException(400, str(exc))

    record_id = record_lead_preview(lead)

    log.info(
        "Lead extraction persisted: lead_record_id=%s source=%s email_count=%d company_found=%s "
        "role_found=%s recruiter_found=%s needs_review=%s warnings=%s; contacts_db=not_inserted_until_review",
        record_id, lead.source, len(lead.emails), bool(lead.company), bool(lead.matched_role),
        bool(lead.recruiter_name), lead.needs_review, lead.warnings or "none",
    )
    return lead


@router.post("/save")
def save(req: SaveRequest) -> dict:
    lead = req.lead_snapshot or Lead(
        post_id=make_post_id("", req.post_url or f"{req.email}|{req.role}|{req.jd}"),
        source=req.source, post_url=req.post_url, jd=req.jd,
    )
    lead = lead.model_copy(update={
        "post_url": req.post_url or lead.post_url,
        "source": req.source,
        "company": req.company,
        "matched_role": req.role,
        "recruiter_name": req.recruiter_name,
        "jd": req.jd,
        "emails": [req.email] if req.email.strip() else [],
    })
    log.info(
        "Lead save requested: source=%s email_present=%s company_present=%s role_present=%s",
        req.source, bool(req.email.strip()), bool(req.company.strip()), bool(req.role.strip()),
    )
    try:
        result = save_lead(lead, extracted_lead=req.lead_snapshot)
    except Exception:
        log.exception("Lead save failed before completion")
        raise
    if result["status"] == "error":
        raise HTTPException(409, result["message"])
    return result


@router.get("/records")
def list_lead_records(status: str | None = None, limit: int = 100,
                      db: Session = Depends(get_db)) -> list[dict]:
    query = select(LeadRecord).order_by(LeadRecord.id.desc()).limit(min(max(limit, 1), 500))
    if status:
        query = query.where(LeadRecord.status == status)
    records = db.scalars(query).all()
    return [{
        "id": record.id,
        "post_id": record.post_id,
        "post_url": record.post_url,
        "author_name": record.author_name,
        "author_profile_url": record.author_profile_url,
        "author_headline": record.author_headline,
        "recruiter_name": record.recruiter_name,
        "company": record.company,
        "company_source": record.company_source,
        "matched_role": record.matched_role,
        "location": record.location,
        "query": record.query,
        "emails": record.emails or [],
        "contact_links": record.contact_links or [],
        "raw_text": record.raw_text,
        "raw_links": record.raw_links or [],
        "contact_info_text": record.contact_info_text,
        "jd": record.jd,
        "needs_review": record.needs_review,
        "source": record.source,
        "exp_min": record.exp_min,
        "exp_max": record.exp_max,
        "skill_matches": record.skill_matches or [],
        "match_score": record.match_score,
        "warnings": record.warnings or [],
        "scraped_at": record.scraped_at,
        "status": record.status,
        "skip_reason": record.skip_reason,
        "contact_id": record.contact_id,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    } for record in records]


@router.get("/records/{record_id}")
def get_lead_record(record_id: int, db: Session = Depends(get_db)) -> dict:
    record = db.get(LeadRecord, record_id)
    if record is None:
        raise HTTPException(404, "Lead record not found")
    return {
        "id": record.id,
        "post_id": record.post_id,
        "source": record.source,
        "post_url": record.post_url,
        "author_name": record.author_name,
        "author_profile_url": record.author_profile_url,
        "author_headline": record.author_headline,
        "recruiter_name": record.recruiter_name,
        "company": record.company,
        "company_source": record.company_source,
        "matched_role": record.matched_role,
        "location": record.location,
        "query": record.query,
        "emails": record.emails or [],
        "contact_links": record.contact_links or [],
        "raw_text": record.raw_text,
        "raw_links": record.raw_links or [],
        "contact_info_text": record.contact_info_text,
        "jd": record.jd,
        "needs_review": record.needs_review,
        "exp_min": record.exp_min,
        "exp_max": record.exp_max,
        "skill_matches": record.skill_matches or [],
        "match_score": record.match_score,
        "warnings": record.warnings or [],
        "scraped_at": record.scraped_at,
        "reviewed_data": record.reviewed_data,
        "status": record.status,
        "skip_reason": record.skip_reason,
        "contact_id": record.contact_id,
        "created_at": record.created_at,
        "updated_at": record.updated_at,
    }


@router.post("/search", status_code=202)
def search(req: SearchRequest) -> dict:
    cfg = collector.load_search_config(req.roles, req.max_years, req.skills, req.locations)
    if not collector.start_search(cfg, req.max_posts):
        raise HTTPException(409, "A search is already running")
    return {"status": "started"}


@router.get("/search/status")
def search_status() -> dict:
    return collector.search_status()


@router.post("/import-excel")
def import_excel(payload: dict) -> dict:  # JSON body required, so other websites cannot trigger it
    try:
        return import_contacts(excel_path())
    except (FileNotFoundError, ValueError, PermissionError) as exc:
        raise HTTPException(400, str(exc))
