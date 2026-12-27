from pydantic import BaseModel, Field


class DraftSlots(BaseModel):
    """Structured output the LLM must return (the only free-text slot is jd_hook)."""

    jd_hook: str = Field(
        description="1-2 sentences (max 30 words) linking ONE concrete need from the JD to ONE resume fact."
    )
    highlight_ids: list[str] = Field(
        description="Exactly 2 ids chosen from the provided resume highlights.",
        min_length=2,
        max_length=2,
    )
    subject_id: str = Field(description="One of the allowed subject ids.")
