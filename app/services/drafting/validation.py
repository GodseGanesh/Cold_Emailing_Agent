"""Post-render checks from docs/templates/cold_email.yaml -> validation. Pure functions, easy to test."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.core.enums import EmailKind
from app.services.drafting.resume_loader import Resume
from app.services.drafting.template_service import RenderedEmail

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
BANNED_PHRASES = [
    "hope this email finds you well",
    "passionate",
    "excited to apply",
    "to whom it may concern",
    "dear sir",
    "perfect fit",
]
METRIC_RE = re.compile(r"~\s?[\d][\d.,]*")


@dataclass
class ValidationResult:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _jd_pasted(jd: str, text: str, window: int = 8) -> bool:
    words = jd.split()
    body_norm = " ".join(text.split()).lower()
    for i in range(0, max(len(words) - window + 1, 0)):
        if " ".join(words[i : i + window]).lower() in body_norm:
            return True
    return False


def validate_email(
    email: RenderedEmail,
    *,
    to_email: str,
    jd: str | None,
    highlight_ids: list[str],
    resume: Resume,
    rules: dict,
) -> ValidationResult:
    r = ValidationResult()
    text = f"{email.subject}\n{email.body}"
    lowered = text.lower()

    if "{{" in text or "}}" in text or "{%" in text:
        r.errors.append("unresolved template placeholder left in email")
    if not EMAIL_RE.match(to_email or ""):
        r.errors.append(f"invalid recipient email: {to_email!r}")
    if not resume.has_highlights(highlight_ids) or not highlight_ids:
        r.errors.append(f"unknown highlight ids: {highlight_ids}")

    max_words = 80 if email.kind == EmailKind.FOLLOW_UP.value else rules.get("body_max_words", 150)
    n_words = len(email.body.split())
    if n_words > max_words:
        r.errors.append(f"body too long: {n_words} words (max {max_words})")

    if len(email.subject) > rules.get("subject_max_chars", 60):
        r.errors.append(f"subject too long: {len(email.subject)} chars")
    else:
        lo, hi = rules.get("subject_target_chars", [36, 50])
        if not (lo <= len(email.subject) <= hi):
            r.warnings.append(f"subject length {len(email.subject)} outside target {lo}-{hi}")

    if "!" in text:
        r.errors.append("exclamation mark found")
    for phrase in BANNED_PHRASES:
        if phrase in lowered:
            r.errors.append(f"banned phrase: {phrase!r}")

    # every ~metric in the email must exist verbatim in resume.yaml
    for m in METRIC_RE.findall(email.body):
        m = m.rstrip(".,")
        if m.replace(" ", "") not in resume.raw_text.replace(" ", ""):
            r.errors.append(f"metric not found in resume: {m!r}")

    if jd and _jd_pasted(jd, email.body):
        r.errors.append("JD text appears to be pasted into the email")

    return r
