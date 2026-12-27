"""Central configuration. All values come from environment / .env (see .env.example)."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from urllib.parse import quote_plus

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.enums import SendMode

BASE_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env", env_file_encoding="utf-8", extra="ignore"
    )

    # App
    app_env: str = "dev"
    log_level: str = "INFO"
    log_format: str = "text"  # text | json
    log_dir: Path = Path("logs")
    timezone: str = "Asia/Kolkata"

    # Database
    postgres_user: str = "cold_email"
    postgres_password: str = "change_me"
    postgres_db: str = "cold_email_agent"
    postgres_host: str = "localhost"
    postgres_port: int = 5432
    database_url: str | None = None

    # LLM
    groq_api_key: str | None = None
    groq_model: str = "llama-3.3-70b-versatile"
    nvidia_api_key: str | None = None
    nvidia_model: str = "meta/llama-3.3-70b-instruct"
    llm_temperature: float = 0.3
    llm_timeout_seconds: int = 60

    # Sending behaviour
    send_mode: SendMode = SendMode.DRY_RUN
    daily_draft_cap: int = Field(15, ge=1)
    business_hours_start: int = Field(10, ge=0, le=23)
    business_hours_end: int = Field(18, ge=1, le=24)

    # Scheduler
    scheduler_enabled: bool = False
    scheduler_interval_minutes: int = Field(20, ge=1)

    # LinkedIn (use a throwaway account; never commit .env)
    linkedin_email: str | None = None
    linkedin_password: SecretStr | None = None
    linkedin_profile_dir: Path = Path("data/linkedin_profile")
    linkedin_search_yaml: Path = Path("docs/linkedin/search.yaml")
    linkedin_headless: bool = False
    linkedin_delay_seconds: float = Field(5, ge=2)
    linkedin_manual_wait_seconds: int = Field(180, ge=30)
    chrome_devtools_mcp_package: str = "chrome-devtools-mcp@1.16.0"
    linkedin_debug_dir: Path = Path("logs/linkedin")
    linkedin_capture_screenshots: bool = True
    linkedin_capture_rejected_posts: bool = True

    # Data source and Gmail
    leads_excel: Path = Path("data/contacts.xlsx")
    gmail_credentials_file: Path = Path("credentials.json")
    gmail_token_file: Path = Path("token.json")

    # Files (relative paths are resolved against the project root)
    resume_yaml: Path = Path("docs/resume/resume.yaml")
    resume_pdf: Path = Path("docs/resume/Ganesh_Godse_Resume.pdf")
    email_template_yaml: Path = Path("docs/templates/cold_email.yaml")

    @model_validator(mode="after")
    def _build_database_url(self) -> "Settings":
        if not self.database_url:
            self.database_url = (
                f"postgresql+psycopg://{quote_plus(self.postgres_user)}:"
                f"{quote_plus(self.postgres_password)}@{self.postgres_host}:"
                f"{self.postgres_port}/{self.postgres_db}"
            )
        return self

    def resolve(self, p: Path) -> Path:
        """Resolve a configured path against the project root."""
        return p if p.is_absolute() else BASE_DIR / p

    @property
    def log_path(self) -> Path:
        return self.resolve(self.log_dir)


@lru_cache
def get_settings() -> Settings:
    return Settings()
