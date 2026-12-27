"""Create tables. Phase 0 uses create_all; switch to Alembic once the schema settles."""
import logging

from app.db.base import Base
from app.db.session import engine
from app import models  # noqa: F401  (registers models on Base.metadata)

log = logging.getLogger(__name__)


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    log.info("Database tables ready")
