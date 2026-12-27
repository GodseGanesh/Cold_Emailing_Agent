"""The LinkedIn search agent: search by role -> filter by experience/skills -> save."""
from __future__ import annotations

import logging
import threading

import yaml

from app.core.config import get_settings
from app.services.ingestion.store import save_lead
from app.services.linkedin import parser
from app.services.linkedin.browser import run_in_browser, search_url
from app.services.linkedin.extractor import resume_skills
from app.services.linkedin.models import RoleSpec, SearchConfig

log = logging.getLogger(__name__)
_state: dict = {"running": False}
_state_lock = threading.Lock()


def load_search_config(roles: list[str] | None = None, max_years: int | None = None,
                       skills: list[str] | None = None, locations: list[str] | None = None) -> SearchConfig:
    path = get_settings().resolve(get_settings().linkedin_search_yaml)
    cfg = SearchConfig(**yaml.safe_load(path.read_text(encoding="utf-8")))
    if roles:
        cfg.roles = [RoleSpec(name=r) for r in roles]
    if max_years is not None:
        cfg.max_required_years = max_years
    if skills:
        cfg.extra_skills = skills
    if locations:
        cfg.location_keywords = locations
    return cfg


def collect(cfg: SearchConfig, max_posts: int) -> dict:
    skills = resume_skills()
    counts = {"seen": 0, "saved": 0, "review": 0, "duplicate": 0, "error": 0, "skipped": {}}
    log.info("LinkedIn collection started roles=%s max_posts=%s screenshot_dir=%s",
             [role.name for role in cfg.roles], max_posts,
             get_settings().resolve(get_settings().linkedin_debug_dir))

    async def task(browser):
        per_role = max(1, max_posts // len(cfg.roles))
        for role in cfg.roles:
            phrases = role.phrases if cfg.search_aliases else [role.name]
            for phrase in phrases:
                query = f"hiring {phrase}"
                url = search_url(query, cfg.date_posted, cfg.sort_by)
                for raw in await browser.search(url, per_role):
                    counts["seen"] += 1
                    post_ref = raw.get("urn") or (raw.get("text") or "")[:80]
                    try:
                        lead, reason = parser.build_lead(raw, query=query, role_phrases=role.phrases,
                                                         role_name=role.name, cfg=cfg, skills=skills)
                        if lead and not lead.has_email:
                            lead, reason = None, "no_email"
                        if not lead:
                            counts["skipped"][reason] = counts["skipped"].get(reason, 0) + 1
                            log.info("LinkedIn post skipped ref=%s reason=%s", post_ref, reason)
                            continue
                        if lead.needs_review:  # unsure company: never queue it for emailing
                            lead.company = ""
                        result = save_lead(lead)
                        status = result.get("status", "error")
                        counts[status if status in counts else "error"] += 1
                        if status == "error":
                            log.error("LinkedIn post storage failed ref=%s message=%s", post_ref,
                                      result.get("message", "No storage error message returned"))
                        else:
                            log.info("LinkedIn post processed ref=%s status=%s", post_ref, status)
                    except Exception:
                        counts["error"] += 1
                        log.exception("LinkedIn post processing failed ref=%s", post_ref)

    run_in_browser(task)
    log.info("LinkedIn collection finished counts=%s", counts)
    return counts


def start_search(cfg: SearchConfig, max_posts: int) -> bool:
    """Run in the background. False if a search is already running."""
    with _state_lock:
        if _state["running"]:
            return False
        _state.clear()
        _state["running"] = True

    def job():
        try:
            _state["result"] = collect(cfg, max_posts)
        except Exception as exc:
            log.exception("LinkedIn search failed; partial result=%s", _state.get("result"))
            _state["error"] = str(exc)
        finally:
            _state["running"] = False

    threading.Thread(target=job, daemon=True).start()
    return True


def search_status() -> dict:
    return dict(_state)
