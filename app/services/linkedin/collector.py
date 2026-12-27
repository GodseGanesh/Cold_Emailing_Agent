"""The LinkedIn search agent: search by role -> filter by experience/skills -> save."""
from __future__ import annotations

import logging
import threading

import yaml

from app.core.config import get_settings
from app.services.ingestion.store import record_skipped_post, save_lead
from app.services.linkedin import parser
from app.services.linkedin.browser import run_in_browser, search_url
from app.services.linkedin.extractor import lead_from_raw, resume_skills
from app.services.linkedin.models import RoleSpec, SearchConfig

log = logging.getLogger(__name__)
_state: dict = {"running": False}
_state_lock = threading.Lock()


def load_search_config(roles: list[str] | None = None, max_years: int | None = None,
                       skills: list[str] | None = None, locations: list[str] | None = None) -> SearchConfig:
    path = get_settings().resolve(get_settings().linkedin_search_yaml)
    cfg = SearchConfig(**yaml.safe_load(path.read_text(encoding="utf-8")))
    if roles:
        known = {phrase.casefold(): role for role in cfg.roles for phrase in role.phrases}
        selected = []
        for value in roles:
            parts = [part.strip() for part in value.split("|") if part.strip()]
            if not parts:
                continue
            selected.append(RoleSpec(name=parts[0], aliases=parts[1:])
                            if len(parts) > 1 else known.get(parts[0].casefold(), RoleSpec(name=parts[0])))
        if selected:
            cfg.roles = selected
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
        role_budgets = [max_posts // len(cfg.roles) + (i < max_posts % len(cfg.roles))
                        for i in range(len(cfg.roles))]
        for role, role_budget in zip(cfg.roles, role_budgets):
            if role_budget <= 0:
                continue
            titles = role.phrases if cfg.search_aliases else [role.name]
            title_budgets = [role_budget // len(titles) + (i < role_budget % len(titles))
                             for i in range(len(titles))]
            seen_for_role: set[str] = set()
            for title, title_budget in zip(titles, title_budgets):
                if title_budget <= 0:
                    continue
                query = f"hiring {title}" if cfg.require_hiring_phrase else title
                url = search_url(query, cfg.date_posted, cfg.sort_by)
                log.info("LinkedIn query for %s: %s candidate_limit=%s", role.name, query, title_budget)
                for raw in await browser.search(url, title_budget):
                    identity = raw.get("urn") or (raw.get("text") or "")[:300]
                    if identity in seen_for_role:
                        continue
                    seen_for_role.add(identity)
                    counts["seen"] += 1
                    post_ref = raw.get("urn") or (raw.get("text") or "")[:80]
                    try:
                        post_url, _ = parser.pick_links(raw.get("urn", ""), raw.get("links") or [])
                        if post_url:
                            try:
                                detailed = await browser.single_post(post_url, capture_screenshot=False)
                                if len(detailed.get("text") or "") > len(raw.get("text") or ""):
                                    raw["text"] = detailed["text"]
                                raw["links"] = list(dict.fromkeys(
                                    [*(raw.get("links") or []), *(detailed.get("links") or [])]
                                ))
                                raw["urn"] = detailed.get("urn") or raw.get("urn", "")
                            except Exception as exc:
                                log.warning(
                                    "Could not open full post ref=%s (%s); using search-card content: %s",
                                    post_ref, type(exc).__name__, exc,
                                )
                        found_emails = parser.extract_emails(
                            "\n".join([raw.get("text") or "", *(raw.get("links") or [])])
                        )
                        if not found_emails:
                            _, author_url = parser.pick_links(raw.get("urn", ""), raw.get("links") or [])
                            if author_url.startswith("https://www.linkedin.com/in/"):
                                try:
                                    info = await browser.profile_contact_info(author_url)
                                    raw["contact_info_text"] = info.get("text") or ""
                                    raw["links"] = list(raw.get("links") or []) + list(info.get("links") or [])
                                except Exception as exc:
                                    log.warning(
                                        "Profile contact lookup failed ref=%s (%s): %s",
                                        post_ref, type(exc).__name__, exc,
                                    )
                        lead, reason = parser.build_lead(raw, query=query, role_phrases=role.phrases,
                                                         role_name=role.name, cfg=cfg, skills=skills)
                        if not lead:
                            record_id = record_skipped_post(raw, query=query, reason=reason)
                            counts["skipped"][reason] = counts["skipped"].get(reason, 0) + 1
                            parser.record_rejected_post(raw, reason=reason, query=query, role_name=role.name)
                            log.info(
                                "LinkedIn post persisted as skipped: lead_record_id=%s ref=%s reason=%s",
                                record_id, post_ref, reason,
                            )
                            continue
                        filtered_role = lead.matched_role
                        lead = lead_from_raw(
                            raw, source="linkedin_search", query=query, role_hint=role.name
                        )
                        lead.matched_role = filtered_role or lead.matched_role
                        extracted_lead = lead.model_copy(deep=True)
                        if lead.needs_review:  # unsure company: never queue it for emailing
                            lead.company = ""
                        result = save_lead(lead, extracted_lead=extracted_lead)
                        status = result.get("status", "error")
                        counts[status if status in counts else "error"] += 1
                        if status == "error":
                            log.error(
                                "LinkedIn post storage failed ref=%s lead_record_id=%s message=%s",
                                post_ref, result.get("lead_record_id"),
                                result.get("message", "No storage error message returned"),
                            )
                        else:
                            log.info(
                                "LinkedIn post processed ref=%s status=%s lead_record_id=%s contact_id=%s",
                                post_ref, status, result.get("lead_record_id"), result.get("contact_id"),
                            )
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
