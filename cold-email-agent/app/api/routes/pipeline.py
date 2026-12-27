from fastapi import APIRouter

from app.core.config import get_settings
from app.scheduler.scheduler import scheduler_running
from app.services.pipeline.runner import drafts_created_today, run_once, within_business_hours

router = APIRouter(prefix="/pipeline", tags=["pipeline"])


@router.get("/status")
def status() -> dict:
    s = get_settings()
    return {
        "send_mode": s.send_mode.value,
        "scheduler_enabled": s.scheduler_enabled,
        "scheduler_running": scheduler_running(),
        "interval_minutes": s.scheduler_interval_minutes,
        "within_business_hours": within_business_hours(),
        "drafts_today": drafts_created_today(),
        "daily_cap": s.daily_draft_cap,
    }


@router.post("/run-once")
def run_pipeline_once(contact_id: int | None = None) -> dict:
    """Manually draft the next pending contact (or a specific one). Ignores business hours."""
    return run_once(force=True, contact_id=contact_id)
