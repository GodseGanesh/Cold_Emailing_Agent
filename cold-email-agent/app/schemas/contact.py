from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class ContactCreate(BaseModel):
    email: str = Field(..., pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    recruiter_name: str | None = None
    company: str
    role: str
    jd: str | None = None


class ContactOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    recruiter_name: str | None
    company: str
    role: str
    status: str
    error: str | None
    follow_up_count: int
    created_at: datetime
    drafted_at: datetime | None
    sent_at: datetime | None


class DraftOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    contact_id: int
    kind: str
    mode: str
    subject: str
    body: str
    highlight_ids: list | None
    warnings: list | None
    llm_provider: str | None
    gmail_draft_id: str | None
    created_at: datetime
