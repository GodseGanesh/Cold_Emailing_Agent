"""LangGraph pipeline that drafts ONE email for ONE contact.

load_contact -> generate_slots (LLM) -> render -> validate
                    ^                               |
                    |__ retry with feedback (max 2) _|--ok--> save_draft -> END
                                                     |--fail-> mark_failed -> END

`save_draft` honours SEND_MODE: dry_run writes to logs/dry_run/, other modes call the Gmail
client (Phase 3). Dependencies are injectable so the graph is testable without a real LLM/DB.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from contextlib import AbstractContextManager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from langgraph.graph import END, StateGraph
from sqlalchemy.orm import Session

from app.agents.state import DraftState
from app.core.config import get_settings
from app.core.enums import ContactStatus, EmailKind, SendMode
from app.db.session import session_scope
from app.llm import prompts
from app.llm.provider import configured_providers, structured_chain
from app.llm.schemas import DraftSlots
from app.models import Contact, EmailDraft
from app.services.drafting.resume_loader import DEFAULT_HIGHLIGHT_IDS, load_resume
from app.services.drafting.template_service import RenderedEmail, load_templates
from app.services.drafting.validation import validate_email

log = logging.getLogger(__name__)
MAX_ATTEMPTS = 2

SessionFactory = Callable[[], AbstractContextManager[Session]]


def build_graph(session_factory: SessionFactory = session_scope, chain: Any | None = None,
                send_mode: SendMode | None = None):
    settings = get_settings()
    run_mode = send_mode or settings.send_mode
    resume = load_resume()
    templates = load_templates()
    _chain: dict[str, Any] = {"c": chain}

    def get_chain():
        if _chain["c"] is None:
            _chain["c"] = structured_chain(DraftSlots)
        return _chain["c"]

    # ---------------------------------------------------------------- nodes
    def load_contact(state: DraftState) -> DraftState:
        with session_factory() as db:
            c = db.get(Contact, state["contact_id"])
            if c is None:
                return {"errors": ["contact not found"], "attempts": MAX_ATTEMPTS}
            contact = {
                "id": c.id, "email": c.email, "recruiter_name": c.recruiter_name,
                "company": c.company, "role": c.role, "jd": c.jd or "",
            }
        kind = templates.choose_kind(contact["jd"])
        log.info("Drafting contact=%s kind=%s", contact["id"], kind.value, extra={"contact_id": contact["id"]})
        return {"contact": contact, "kind": kind.value, "attempts": 0, "errors": [], "warnings": []}

    def generate_slots(state: DraftState) -> DraftState:
        c = state["contact"]
        feedback = ""
        if state.get("errors"):
            feedback = prompts.FEEDBACK_BLOCK.format(errors="\n".join(f"- {e}" for e in state["errors"]))
        messages = [
            ("system", prompts.SYSTEM_PROMPT),
            ("human", prompts.USER_PROMPT.format(
                role=c["role"], company=c["company"], jd=c["jd"] or "(none provided)",
                highlights=resume.highlights_for_prompt(),
                subject_ids=", ".join(templates.allowed_subject_ids(state["kind"])),
                feedback=feedback,
            )),
        ]
        attempts = state.get("attempts", 0) + 1
        try:
            out: DraftSlots = get_chain().invoke(messages)
        except Exception as exc:  # all providers failed
            log.exception("LLM call failed", extra={"contact_id": c["id"]})
            return {"errors": [f"llm error: {exc}"], "attempts": MAX_ATTEMPTS, "slots": {}}
        return {"slots": out.model_dump(), "attempts": attempts, "errors": []}

    def render(state: DraftState) -> DraftState:
        if state.get("slots") is None or not state["slots"]:
            return {}
        c, slots = state["contact"], state["slots"]
        ids = slots.get("highlight_ids") or []
        if not resume.has_highlights(ids) or len(ids) < 2:
            return {"errors": [f"unknown/insufficient highlight ids from LLM: {slots.get('highlight_ids')}"]}
        email = templates.render(
            EmailKind(state["kind"]), slots.get("subject_id"), resume=resume,
            company=c["company"], role=c["role"], recruiter_name=c["recruiter_name"],
            jd_hook=slots.get("jd_hook"), highlight_ids=ids,
        )
        return {"rendered": email.__dict__, "errors": []}

    def validate(state: DraftState) -> DraftState:
        if state.get("errors") or not state.get("rendered"):
            return {}
        c, slots = state["contact"], state["slots"]
        result = validate_email(
            RenderedEmail(**state["rendered"]), to_email=c["email"], jd=c["jd"],
            highlight_ids=slots["highlight_ids"], resume=resume, rules=templates.validation,
        )
        if result.errors:
            log.warning("Validation failed: %s", result.errors, extra={"contact_id": c["id"]})
        return {"errors": result.errors, "warnings": result.warnings}

    def route(state: DraftState) -> str:
        if not state.get("errors"):
            return "save_draft"
        # LLM outage sets attempts=MAX so we do not loop
        return "generate_slots" if state.get("attempts", 0) < MAX_ATTEMPTS else "mark_failed"

    def save_draft(state: DraftState) -> DraftState:
        c, r, slots = state["contact"], state["rendered"], state["slots"]
        mode = run_mode
        gmail_ids: dict = {}
        try:
            if mode == SendMode.DRY_RUN:
                _write_dry_run_file(c, r, state.get("warnings", []))
            else:
                from app.services.gmail import gmail_client

                pdf = settings.resolve(settings.resume_pdf)
                deliver = gmail_client.send_email if mode == SendMode.SEND else gmail_client.create_draft
                gmail_ids = deliver(
                    to=c["email"], subject=r["subject"], body=r["body"], attachment=pdf
                )
        except Exception as exc:
            log.exception("save_draft failed", extra={"contact_id": c["id"]})
            return {"errors": [f"{type(exc).__name__}: {exc}"], "attempts": MAX_ATTEMPTS, "outcome": "failed"}

        with session_factory() as db:
            draft = EmailDraft(
                contact_id=c["id"], kind=r["kind"], mode=mode.value,
                subject_id=r["subject_id"], subject=r["subject"], body=r["body"],
                highlight_ids=slots["highlight_ids"], jd_hook=slots.get("jd_hook"),
                warnings=state.get("warnings") or [],
                llm_provider=",".join(configured_providers()) or None,
                gmail_draft_id=gmail_ids.get("draft_id"), gmail_thread_id=gmail_ids.get("thread_id"),
            )
            db.add(draft)
            contact = db.get(Contact, c["id"])
            contact.status = ContactStatus.DRAFTED.value
            contact.drafted_at = datetime.now(timezone.utc)
            if mode == SendMode.SEND:
                contact.status = ContactStatus.SENT.value
                contact.sent_at = contact.drafted_at
            contact.error = None
            db.flush()
            draft_id = draft.id
        log.info("Draft saved id=%s mode=%s", draft_id, mode.value, extra={"contact_id": c["id"]})
        return {"outcome": "drafted", "draft_id": draft_id}

    def mark_failed(state: DraftState) -> DraftState:
        cid = state.get("contact_id")
        msg = "; ".join(state.get("errors") or ["unknown error"])[:2000]
        with session_factory() as db:
            contact = db.get(Contact, cid) if cid else None
            if contact:
                contact.status = ContactStatus.FAILED.value
                contact.error = msg
        log.error("Contact %s failed: %s", cid, msg, extra={"contact_id": cid})
        return {"outcome": "failed"}

    # ---------------------------------------------------------------- wiring
    g = StateGraph(DraftState)
    g.add_node("load_contact", load_contact)
    g.add_node("generate_slots", generate_slots)
    g.add_node("render", render)
    g.add_node("validate", validate)
    g.add_node("save_draft", save_draft)
    g.add_node("mark_failed", mark_failed)

    g.set_entry_point("load_contact")
    g.add_conditional_edges(
        "load_contact", lambda s: "mark_failed" if s.get("errors") else "generate_slots",
        {"mark_failed": "mark_failed", "generate_slots": "generate_slots"},
    )
    g.add_conditional_edges(
        "generate_slots", lambda s: "mark_failed" if (s.get("errors") and not s.get("slots")) else "render",
        {"mark_failed": "mark_failed", "render": "render"},
    )
    g.add_edge("render", "validate")
    g.add_conditional_edges(
        "validate", route,
        {"save_draft": "save_draft", "generate_slots": "generate_slots", "mark_failed": "mark_failed"},
    )
    g.add_conditional_edges(
        "save_draft", lambda s: "mark_failed" if s.get("outcome") == "failed" else END,
        {"mark_failed": "mark_failed", END: END},
    )
    g.add_edge("mark_failed", END)
    return g.compile()


def _write_dry_run_file(contact: dict, rendered: dict, warnings: list[str]) -> Path:
    out_dir = get_settings().log_path / "dry_run"
    out_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"contact_{contact['id']}_{ts}.txt"
    path.write_text(
        f"To: {contact['email']}\nSubject: {rendered['subject']}\nKind: {rendered['kind']}\n"
        f"Warnings: {warnings or 'none'}\n{'-' * 60}\n{rendered['body']}\n",
        encoding="utf-8",
    )
    log.info("DRY RUN email written to %s", path)
    return path
