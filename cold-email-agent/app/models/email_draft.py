from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class EmailDraft(Base):
    """Every email the agent generated (dry run, Gmail draft or sent)."""

    __tablename__ = "email_drafts"

    id: Mapped[int] = mapped_column(primary_key=True)
    contact_id: Mapped[int] = mapped_column(ForeignKey("contacts.id", ondelete="CASCADE"), index=True)

    kind: Mapped[str] = mapped_column(String(30))            # EmailKind value
    mode: Mapped[str] = mapped_column(String(30))            # SendMode value at creation time
    subject_id: Mapped[str | None] = mapped_column(String(50))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    highlight_ids: Mapped[list | None] = mapped_column(JSON)
    jd_hook: Mapped[str | None] = mapped_column(Text)
    warnings: Mapped[list | None] = mapped_column(JSON)

    llm_provider: Mapped[str | None] = mapped_column(String(50))
    gmail_draft_id: Mapped[str | None] = mapped_column(String(200))
    gmail_thread_id: Mapped[str | None] = mapped_column(String(200))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    contact: Mapped["Contact"] = relationship(back_populates="drafts")
