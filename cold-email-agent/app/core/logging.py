"""Logging setup: console + rotating files (app.log, error.log), text or JSON format.

Call `setup_logging()` once at startup (done in app.main lifespan / scripts).
Use `logging.getLogger(__name__)` everywhere else.
"""
from __future__ import annotations

import json
import logging
import logging.config
from datetime import datetime, timezone

from app.core.config import get_settings


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key in ("request_id", "contact_id", "node"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


TEXT_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def setup_logging() -> None:
    s = get_settings()
    log_dir = s.log_path
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "dry_run").mkdir(parents=True, exist_ok=True)

    fmt = "json" if s.log_format.lower() == "json" else "text"
    level = s.log_level.upper()

    config = {
        "version": 1,
        "disable_existing_loggers": False,
        "formatters": {
            "text": {"format": TEXT_FORMAT, "datefmt": "%Y-%m-%d %H:%M:%S"},
            "json": {"()": JsonFormatter},
        },
        "handlers": {
            "console": {"class": "logging.StreamHandler", "formatter": fmt, "level": level},
            "app_file": {
                "class": "logging.handlers.RotatingFileHandler",
                "filename": str(log_dir / "app.log"),
                "maxBytes": 5_000_000,
                "backupCount": 5,
                "encoding": "utf-8",
                "formatter": fmt,
                "level": level,
            },
            "error_file": {
                "class": "logging.handlers.RotatingFileHandler",
                "filename": str(log_dir / "error.log"),
                "maxBytes": 5_000_000,
                "backupCount": 5,
                "encoding": "utf-8",
                "formatter": fmt,
                "level": "ERROR",
            },
        },
        "root": {"level": level, "handlers": ["console", "app_file", "error_file"]},
        "loggers": {
            # Route uvicorn through our handlers (no duplicate lines)
            "uvicorn": {"handlers": [], "level": "INFO", "propagate": True},
            "uvicorn.error": {"handlers": [], "level": "INFO", "propagate": True},
            "uvicorn.access": {"handlers": [], "level": "WARNING", "propagate": True},
            # Quiet noisy libraries
            "httpx": {"level": "WARNING"},
            "httpcore": {"level": "WARNING"},
            "urllib3": {"level": "WARNING"},
            "apscheduler": {"level": "INFO"},
            "sqlalchemy.engine": {"level": "WARNING"},
        },
    }
    logging.config.dictConfig(config)
    logging.getLogger(__name__).info(
        "Logging ready (level=%s, format=%s, dir=%s)", level, fmt, log_dir
    )
