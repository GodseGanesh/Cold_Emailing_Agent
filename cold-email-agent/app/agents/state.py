from __future__ import annotations

from typing import TypedDict


class DraftState(TypedDict, total=False):
    contact_id: int
    contact: dict
    kind: str
    slots: dict          # {jd_hook, highlight_ids, subject_id}
    rendered: dict       # {kind, subject_id, subject, body}
    errors: list[str]
    warnings: list[str]
    attempts: int
    outcome: str         # "drafted" | "failed"
    draft_id: int
