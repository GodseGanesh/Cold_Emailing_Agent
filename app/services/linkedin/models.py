from __future__ import annotations

from datetime import datetime, timezone

from pydantic import BaseModel, Field


class RoleSpec(BaseModel):
    name: str
    aliases: list[str] = Field(default_factory=list)

    @property
    def phrases(self) -> list[str]:
        return [self.name, *self.aliases]


class SearchConfig(BaseModel):
    date_posted: str = "past-week"
    sort_by: str = "date_posted"
    search_aliases: bool = False
    require_hiring_phrase: bool = True
    require_role_match: bool = True
    require_contact_signal: bool = True
    contact_phrases: list[str] = Field(default_factory=lambda: [
        "email", "e-mail", "contact", "reach out", "dm me", "message me",
        "send your resume", "send your cv", "apply here",
    ])
    location_keywords: list[str] = Field(default_factory=list)
    max_required_years: int | None = 5      # drop posts whose minimum required experience is above this
    min_skill_matches: int = 0              # drop posts mentioning fewer of your skills than this
    extra_skills: list[str] = Field(default_factory=list)  # added to the skills taken from resume.yaml
    hiring_phrases: list[str] = Field(default_factory=lambda: ["hiring", "looking for", "opening"])
    roles: list[RoleSpec]


class Lead(BaseModel):
    """One hiring post, normalised. `jd` is the post text (used as the JD in the cold email)."""

    post_id: str
    post_url: str = ""
    author_name: str = ""
    author_profile_url: str = ""
    author_headline: str = ""
    recruiter_name: str = ""          # author_name when the author is a person
    company: str = ""
    company_source: str = ""          # author_page | headline | body | ""
    matched_role: str = ""
    location: str = ""
    query: str = ""
    emails: list[str] = Field(default_factory=list)
    contact_links: list[str] = Field(default_factory=list)
    raw_text: str = ""
    raw_links: list[str] = Field(default_factory=list)
    contact_info_text: str = ""
    jd: str = ""
    needs_review: bool = False        # company missing/low-confidence
    source: str = "linkedin_search"   # linkedin_search | linkedin_post_url | linkedin_post_paste | manual
    exp_min: int | None = None        # minimum years of experience asked in the post
    exp_max: int | None = None
    skill_matches: list[str] = Field(default_factory=list)  # your skills mentioned in the post
    match_score: int = 0              # len(skill_matches)
    warnings: list[str] = Field(default_factory=list)
    scraped_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat(timespec="seconds"))

    @property
    def primary_email(self) -> str:
        return self.emails[0] if self.emails else ""

    @property
    def has_email(self) -> bool:
        return bool(self.emails)
