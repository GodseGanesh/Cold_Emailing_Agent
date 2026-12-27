"""Orchestrates one scheduler tick: guard rails -> pick next pending contact -> run the graph."""
from __future__ import annotations

import logging
from datetime import datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from app.agents.graph import SessionFactory, build_graph
from app.core.config import get_settings
from app.core.enums import ContactStatus, SendMode
from app.db.session import session_scope
from app.models import Contact, EmailDraft

log = logging.getLogger(__name__)
_graphs: dict[SendMode, Any] = {}
# Compatibility hook for callers/tests that inject a single prebuilt graph.
_graph: Any | None = None


def _get_graph(send_mode: SendMode | None = None):
    if send_mode is None and _graph is not None:
        return _graph
    mode = send_mode or get_settings().send_mode
    if mode not in _graphs:
        _graphs[mode] = build_graph(send_mode=mode)
    return _graphs[mode]


def _tz() -> ZoneInfo:
    return ZoneInfo(get_settings().timezone)


def within_business_hours(now: datetime | None = None) -> bool:
    s = get_settings()
    now = now or datetime.now(_tz())
    return s.business_hours_start <= now.hour < s.business_hours_end


def drafts_created_today(session_factory: SessionFactory = session_scope) -> int:
    tz = _tz()
    start_local = datetime.combine(datetime.now(tz).date(), time.min, tzinfo=tz)
    start_utc = start_local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    with session_factory() as db:
        return db.scalar(
            select(func.count(EmailDraft.id)).where(EmailDraft.created_at >= start_utc)
        ) or 0


def run_once(
    *, force: bool = False, contact_id: int | None = None,
    send_mode: SendMode | None = None,
    session_factory: SessionFactory = session_scope, graph: Any | None = None,
) -> dict:
    """Draft one email. `force` skips the business-hours check (manual API runs)."""
    s = get_settings()
    if not force and not within_business_hours():
        log.info("Outside business hours (%s-%s %s); skipping tick",
                 s.business_hours_start, s.business_hours_end, s.timezone)
        return {"status": "skipped", "reason": "outside_business_hours"}

    done = drafts_created_today(session_factory)
    if done >= s.daily_draft_cap:
        log.info("Daily cap reached (%s/%s); skipping tick", done, s.daily_draft_cap)
        return {"status": "skipped", "reason": "daily_cap_reached", "count": done}

    with session_factory() as db:
        if contact_id:
            contact = db.get(Contact, contact_id)
        else:
            contact = db.scalars(
                select(Contact).where(Contact.status == ContactStatus.PENDING.value)
                .order_by(Contact.id).limit(1)
            ).first()
        if contact is None:
            return {"status": "idle", "reason": "no_pending_contacts"}
        if contact.status != ContactStatus.PENDING.value:
            return {
                "status": "blocked",
                "reason": "contact_not_pending",
                "contact_id": contact.id,
                "contact_status": contact.status,
            }
        cid = contact.id

    result = (graph or _get_graph(send_mode)).invoke({"contact_id": cid})
    return {
        "status": result.get("outcome", "unknown"),
        "contact_id": cid,
        "draft_id": result.get("draft_id"),
        "errors": result.get("errors") or [],
        "warnings": result.get("warnings") or [],
    }
