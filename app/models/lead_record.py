from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class LeadRecord(Base):
    """Durable source record for every post or manual lead seen by the app."""

    __tablename__ = "lead_records"

    id: Mapped[int] = mapped_column(primary_key=True)
    post_id: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    source: Mapped[str] = mapped_column(String(40), index=True)
    post_url: Mapped[str | None] = mapped_column(Text)
    author_name: Mapped[str | None] = mapped_column(String(250))
    author_profile_url: Mapped[str | None] = mapped_column(Text)
    author_headline: Mapped[str | None] = mapped_column(Text)
    recruiter_name: Mapped[str | None] = mapped_column(String(250))
    company: Mapped[str | None] = mapped_column(String(250), index=True)
    company_source: Mapped[str | None] = mapped_column(String(40))
    matched_role: Mapped[str | None] = mapped_column(String(250), index=True)
    location: Mapped[str | None] = mapped_column(String(250))
    query: Mapped[str | None] = mapped_column(Text)
    emails: Mapped[list | None] = mapped_column(JSON)
    contact_links: Mapped[list | None] = mapped_column(JSON)
    raw_text: Mapped[str | None] = mapped_column(Text)
    raw_links: Mapped[list | None] = mapped_column(JSON)
    contact_info_text: Mapped[str | None] = mapped_column(Text)
    jd: Mapped[str | None] = mapped_column(Text)
    needs_review: Mapped[bool | None] = mapped_column(Boolean)
    exp_min: Mapped[int | None] = mapped_column(Integer)
    exp_max: Mapped[int | None] = mapped_column(Integer)
    skill_matches: Mapped[list | None] = mapped_column(JSON)
    match_score: Mapped[int | None] = mapped_column(Integer)
    warnings: Mapped[list | None] = mapped_column(JSON)
    scraped_at: Mapped[str | None] = mapped_column(String(50))

    reviewed_data: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(30), index=True, default="preview")
    skip_reason: Mapped[str | None] = mapped_column(String(100))
    contact_id: Mapped[int | None] = mapped_column(
        ForeignKey("contacts.id", ondelete="SET NULL"), index=True
    )

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
