"""The three ways to add a lead: manual, pasted post / URL, LinkedIn search."""
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.ingestion.excel_importer import import_contacts
from app.services.ingestion.store import excel_path, save_lead
from app.services.linkedin import collector
from app.services.linkedin.browser import LinkedInError
from app.services.linkedin.extractor import lead_from_text, lead_from_url
from app.services.linkedin.models import Lead
from app.services.linkedin.parser import make_post_id

router = APIRouter(prefix="/leads", tags=["leads"])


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


class SearchRequest(BaseModel):
    roles: list[str] = Field(default_factory=list, max_length=8)
    skills: list[str] = Field(default_factory=list)
    locations: list[str] = Field(default_factory=list)
    max_years: int | None = Field(None, ge=0, le=30)
    max_posts: int = Field(30, ge=1, le=100)


# Plain `def` endpoints run in a worker thread, so blocking browser work is fine here.
@router.post("/extract")
def extract(req: ExtractRequest) -> Lead:
    """Preview only. Nothing is saved until /leads/save."""
    try:
        if req.text.strip():
            return lead_from_text(req.text, source="linkedin_post_paste", post_url=req.url.strip())
        if req.url.strip():
            return lead_from_url(req.url)
    except LinkedInError as exc:
        raise HTTPException(400, str(exc))
    raise HTTPException(422, "Paste a post or a post link")


@router.post("/save")
def save(req: SaveRequest) -> dict:
    lead = Lead(
        post_id=make_post_id("", req.post_url or f"{req.email}|{req.role}|{req.jd}"),
        post_url=req.post_url, source=req.source, company=req.company,
        matched_role=req.role, recruiter_name=req.recruiter_name, jd=req.jd,
        emails=[req.email] if req.email.strip() else [],
    )
    result = save_lead(lead)
    if result["status"] == "error":
        raise HTTPException(409, result["message"])
    return result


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
