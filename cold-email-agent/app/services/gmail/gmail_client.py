"""PHASE 3 (not built yet): Gmail API integration.

Planned: OAuth (scope gmail.compose), create_draft(...) with the resume PDF attached,
and later send/thread handling for follow-ups.
"""
from __future__ import annotations

from pathlib import Path


def create_draft(
    *, to: str, subject: str, body: str, attachment: Path | None = None, thread_id: str | None = None
) -> dict:
    """Return {'draft_id': str, 'thread_id': str}."""
    raise NotImplementedError("Gmail drafts are built in Phase 3")
