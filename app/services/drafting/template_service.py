"""Loads docs/templates/cold_email.yaml and renders subject/body with Jinja2 (no LLM here)."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import StrictUndefined
from jinja2.sandbox import SandboxedEnvironment

from app.core.config import get_settings
from app.core.enums import EmailKind
from app.services.drafting.resume_loader import Resume

_env = SandboxedEnvironment(undefined=StrictUndefined, keep_trailing_newline=False)


@dataclass
class RenderedEmail:
    kind: str
    subject_id: str
    subject: str
    body: str


class TemplateService:
    def __init__(self, data: dict[str, Any]):
        self.data = data
        self.subjects = {s["id"]: s["template"] for s in data["subjects"]}
        self.bodies = data["bodies"]
        self.validation = data["validation"]
        self.fallback_jd_hook = data["llm_slots"]["fallback_jd_hook"]

    # ---- choosing -------------------------------------------------------
    @staticmethod
    def choose_kind(jd: str | None, is_follow_up: bool = False) -> EmailKind:
        if is_follow_up:
            return EmailKind.FOLLOW_UP
        return EmailKind.ROLE_SPECIFIC if (jd or "").strip() else EmailKind.GENERAL_INTEREST

    def allowed_subject_ids(self, kind: EmailKind | str) -> list[str]:
        return list(self.bodies[str(getattr(kind, "value", kind))]["subject_ids"])

    # ---- rendering ------------------------------------------------------
    def render(
        self,
        kind: EmailKind,
        subject_id: str | None,
        *,
        resume: Resume,
        company: str,
        role: str,
        recruiter_name: str | None,
        jd_hook: str | None,
        highlight_ids: list[str],
        original_subject: str | None = None,
    ) -> RenderedEmail:
        allowed = self.allowed_subject_ids(kind)
        if subject_id not in allowed:
            subject_id = allowed[0]

        proofs = [resume.highlight_text(h) for h in highlight_ids]
        ctx = {
            "recruiter_name": (recruiter_name or "").split(" ")[0] or "Hiring Team",
            "company": company,
            "role": role,
            "jd_hook": (jd_hook or self.fallback_jd_hook).strip(),
            "proof_1": proofs[0] if len(proofs) > 0 else "",
            "proof_2": proofs[1] if len(proofs) > 1 else "",
            "proof_3": proofs[2] if len(proofs) > 2 else (proofs[0] if proofs else ""),
            "sender_name": resume.basics["name"],
            "phone": resume.basics["phone"],
            "linkedin": resume.basics["linkedin"],
            "github": resume.basics["github"],
            "current_company": resume.current_company,
            "original_subject": original_subject or "",
        }
        subject = _env.from_string(self.subjects[subject_id]).render(**ctx).strip()
        body = _env.from_string(self.bodies[kind.value]["template"]).render(**ctx).strip()
        return RenderedEmail(kind=kind.value, subject_id=subject_id, subject=subject, body=body)


@lru_cache
def load_templates(path: str | None = None) -> TemplateService:
    s = get_settings()
    p = Path(path) if path else s.resolve(s.email_template_yaml)
    return TemplateService(yaml.safe_load(p.read_text(encoding="utf-8")))
