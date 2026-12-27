"""Loads docs/resume/resume.yaml. The LLM may only use facts that come from here."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

from app.core.config import get_settings

DEFAULT_HIGHLIGHT_IDS = ["intent_routing", "multi_agent"]


class Resume:
    def __init__(self, data: dict[str, Any], raw_text: str):
        self.data = data
        self.raw_text = raw_text
        self.highlights: dict[str, dict] = {h["id"]: h for h in data.get("highlights", [])}

    @property
    def basics(self) -> dict:
        return self.data["basics"]

    @property
    def current_company(self) -> str:
        for exp in self.data.get("experience", []):
            if exp.get("current"):
                return exp["company"]
        return ""

    def highlight_text(self, highlight_id: str) -> str:
        return self.highlights[highlight_id]["text"]

    def has_highlights(self, ids: list[str]) -> bool:
        return all(i in self.highlights for i in ids)

    def highlights_for_prompt(self) -> str:
        """Compact list shown to the LLM so it can choose IDs."""
        return "\n".join(
            f"- {h['id']} | tags: {', '.join(h.get('tags', []))} | {h['text']}"
            for h in self.highlights.values()
        )


@lru_cache
def load_resume(path: str | None = None) -> Resume:
    s = get_settings()
    p = Path(path) if path else s.resolve(s.resume_yaml)
    raw = p.read_text(encoding="utf-8")
    return Resume(yaml.safe_load(raw), raw)
