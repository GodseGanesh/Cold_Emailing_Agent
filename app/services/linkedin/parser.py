"""Pure text parsing for LinkedIn post data (no browser needed -> unit tested).

LinkedIn's HTML changes often, so the browser layer only grabs each post's innerText and links;
everything else (author, headline, company, emails, hiring/role match) is derived here.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
from datetime import datetime, timezone
from urllib.parse import urlsplit, urlunsplit

from app.core.config import get_settings
from app.services.linkedin.models import Lead, SearchConfig

log = logging.getLogger(__name__)
_debug_lock = threading.Lock()

# ----------------------------------------------------------------------------- emails
_AT = re.compile(r"\s*[\[\(\{]\s*at\s*[\]\)\}]\s*", re.I)
_DOT = re.compile(r"\s*[\[\(\{]\s*dot\s*[\]\)\}]\s*", re.I)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)*\.[A-Za-z]{2,}")
_JUNK_LOCAL = ("noreply", "no-reply", "donotreply", "do-not-reply")
_JUNK_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg")
_JUNK_DOMAINS = {"linkedin.com", "example.com", "domain.com", "yourcompany.com"}


def extract_emails(text: str) -> list[str]:
    """Unique, lower-cased emails in order of appearance. Handles 'name [at] company [dot] com'."""
    t = _DOT.sub(".", _AT.sub("@", text or ""))
    seen: dict[str, None] = {}
    for m in EMAIL_RE.findall(t):
        e = m.strip(".,;:)>]").lower()
        local, _, domain = e.partition("@")
        if not local or not domain or e.endswith(_JUNK_SUFFIX) or domain in _JUNK_DOMAINS:
            continue
        if local.startswith(_JUNK_LOCAL):
            continue
        seen.setdefault(e)
    return list(seen)


# ----------------------------------------------------------------------------- post text
_SKIP_EXACT = {"follow", "+ follow", "following", "promoted", "connect", "+ connect", "…", "...", "hashtag",
               "like", "comment", "repost", "send", "share", "…more", "... more", "see more", "more"}
_FEED_POST_RE = re.compile(r"^feed post( number \d+)?$", re.I)
_DEGREE_RE = re.compile(r"^[•·]?\s*(1st|2nd|3rd\+?|3rd)\b", re.I)
_TIME_RE = re.compile(r"^\d+\s*(s|m|h|d|w|mo|yr|y)\b(\s*[•·].*)?$", re.I)
_COUNT_RE = re.compile(r"^[\d.,]+[kKmM]?\s*(comments?|reposts?|likes?|reactions?|impressions?)$", re.I)
_TAIL_NOISE_RE = re.compile(r"(\s*[…\.]{1,3}\s*)?(see )?more\s*$", re.I)


def cut_at_action_bar(raw: str) -> str:
    """Drop everything after the Like / Comment / Repost bar: comments hold OTHER people's emails."""
    lines = (raw or "").splitlines()
    for i, l in enumerate(lines):
        if l.strip().lower() == "like":
            nxt = [x.strip().lower() for x in lines[i + 1 : i + 5]]
            if "comment" in nxt or "repost" in nxt:
                return "\n".join(lines[:i])
    return raw or ""


def clean_lines(raw: str) -> list[str]:
    lines = []
    for l in (raw or "").replace("\u00a0", " ").splitlines():
        s = l.strip()
        if not s or s.lower() in _SKIP_EXACT or _FEED_POST_RE.match(s) or _COUNT_RE.match(s):
            continue
        lines.append(s)
    return lines


def parse_post_text(raw: str) -> tuple[str, str, str]:
    """-> (author_name, author_headline, body). Heuristic: name, headline, time, then post body."""
    lines = clean_lines(cut_at_action_bar(raw))
    if not lines:
        return "", "", ""
    name = re.sub(r"\s*[•·]\s*(1st|2nd|3rd\+?|3rd).*$", "", lines[0], flags=re.I).strip()
    i = 1
    while i < len(lines) and (lines[i] == name or _DEGREE_RE.match(lines[i])):
        i += 1
    headline = ""
    if i < len(lines) and not _TIME_RE.match(lines[i]):
        headline = lines[i]
        i += 1
    while i < len(lines) and (_TIME_RE.match(lines[i]) or _DEGREE_RE.match(lines[i])):
        i += 1
    body = "\n".join(lines[i:]).strip()
    body = _TAIL_NOISE_RE.sub("", body).strip()
    return name, headline, body


# ----------------------------------------------------------------------------- company
_BAD_COMPANY = {"we", "we're", "i", "our team", "team", "company", "hiring", "us", "the company"}
_HEADLINE_RE = re.compile(r"(?:\bat\b|@)\s+(.+?)(?:\s*[|•·,(]|\s+-\s|\s+–\s|$)", re.I)
_BODY_PATTERNS = [
    re.compile(r"([A-Z][A-Za-z0-9&.'\-]+(?:\s[A-Z][A-Za-z0-9&.'\-]+){0,3})\s+is\s+(?:currently\s+)?hiring"),
    re.compile(r"hiring\s+at\s+([A-Z][A-Za-z0-9&.'\-]+(?:\s[A-Z][A-Za-z0-9&.'\-]+){0,3})"),
    re.compile(r"(?:hiring|opening|vacancy|position|role)\b[^.\n!]{0,70}?\s(?:at|@)\s+([A-Z][A-Za-z0-9&.'\-]+(?:\s[A-Z][A-Za-z0-9&.'\-]+){0,3})"),
    re.compile(r"Company\s*[:\-]\s*([A-Z][A-Za-z0-9&.'\- ]{1,40}?)(?:\n|$|\||,)"),
]


def _ok_company(c: str) -> bool:
    c = c.strip()
    return 1 < len(c) <= 60 and c.lower() not in _BAD_COMPANY


def extract_company(headline: str, body: str, author_name: str, author_url: str) -> tuple[str, str]:
    """-> (company, source) where source in {'author_page','headline','body',''}."""
    if "/company/" in author_url and _ok_company(author_name):
        return author_name, "author_page"
    m = _HEADLINE_RE.search(headline or "")
    if m and _ok_company(m.group(1)):
        return m.group(1).strip(), "headline"
    for pat in _BODY_PATTERNS:
        m = pat.search(body or "")
        if m and _ok_company(m.group(1)):
            return m.group(1).strip(), "body"
    return "", ""


# ----------------------------------------------------------------------------- matching
def _contains(text: str, phrase: str) -> bool:
    return bool(phrase) and re.search(r"(?<![A-Za-z0-9])" + re.escape(phrase.lower()) + r"(?![A-Za-z0-9])", text.lower()) is not None


def is_hiring_post(text: str, phrases: list[str]) -> bool:
    low = text.lower()
    return any(p.lower() in low for p in phrases)


def match_role(text: str, role_phrases: list[str]) -> str | None:
    for p in role_phrases:
        if _contains(text, p):
            return p
    return None


def location_ok(text: str, keywords: list[str]) -> bool:
    return not keywords or any(k.lower() in text.lower() for k in keywords)


# ----------------------------------------------------------------------------- experience / skills
_EXP_RANGE = re.compile(r"(\d{1,2})\s*(?:-|–|—|to)\s*(\d{1,2})\s*\+?\s*(?:years?|yrs?)", re.I)
_EXP_SINGLE = re.compile(r"(\d{1,2})\s*\+?\s*(?:years?|yrs?)", re.I)


def parse_experience(text: str) -> tuple[int | None, int | None]:
    """Years of experience asked for: '2-4 years' -> (2, 4); '3+ years' -> (3, None); none -> (None, None)."""
    ranges = _EXP_RANGE.findall(text or "")
    if ranges:
        return min(int(a) for a, _ in ranges), max(int(b) for _, b in ranges)
    singles = [int(x) for x in _EXP_SINGLE.findall(text or "")]
    return (min(singles), None) if singles else (None, None)


def skill_overlap(text: str, skills: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for sk in skills:
        if len(sk.strip()) >= 2 and _contains(text, sk.strip()):
            seen.setdefault(sk.strip())
    return list(seen)


# ----------------------------------------------------------------------------- links / ids
def _strip_query(url: str) -> str:
    p = urlsplit(url)
    return urlunsplit((p.scheme, p.netloc, p.path.rstrip("/") + "/", "", ""))


def pick_links(urn: str, links: list[str]) -> tuple[str, str]:
    """-> (post_url, author_profile_url)."""
    post_url = ""
    author_url = ""
    for l in links:
        if not author_url and re.search(r"linkedin\.com/(in|company)/[^/?#]+", l):
            author_url = _strip_query(re.match(r"(https?://[^/]+/(?:in|company)/[^/?#]+)", l).group(1))
        if not post_url and re.search(r"linkedin\.com/(feed/update|posts)/", l):
            post_url = _strip_query(l)
    if not post_url and urn.startswith("urn:li:"):
        post_url = f"https://www.linkedin.com/feed/update/{urn}/"
    return post_url, author_url


def extract_contact_links(links: list[str]) -> list[str]:
    """Keep external HTTP links that may be application or contact destinations."""
    found: dict[str, None] = {}
    for link in links:
        try:
            p = urlsplit(link)
        except ValueError:
            continue
        if p.scheme in {"http", "https"} and p.hostname and not (
            p.hostname.lower() == "linkedin.com" or p.hostname.lower().endswith(".linkedin.com")
        ):
            found.setdefault(link)
    return list(found)


def record_rejected_post(raw: dict, *, reason: str, query: str, role_name: str) -> None:
    """Write rejected post text locally for parser tuning; never put it in app.log."""
    s = get_settings()
    if not s.linkedin_capture_rejected_posts or reason != "role_not_mentioned":
        return
    path = s.resolve(s.linkedin_debug_dir) / "rejected_posts.jsonl"
    entry = {"captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "reason": reason, "role": role_name, "query": query,
             "urn": raw.get("urn", ""), "text": raw.get("text", ""),
             "links": raw.get("links", [])}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with _debug_lock, path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        log.info("Rejected post diagnostic saved: %s", path)
    except OSError:
        log.exception("Could not write rejected post diagnostic")


def make_post_id(urn: str, text: str) -> str:
    return urn if urn else hashlib.sha1((text or "")[:300].encode("utf-8")).hexdigest()[:16]


# ----------------------------------------------------------------------------- main entry
MAX_JD_CHARS = 8000


def build_lead(raw: dict, *, query: str, role_phrases: list[str], role_name: str, cfg: SearchConfig,
               skills: list[str] | None = None) -> tuple[Lead | None, str]:
    """raw = {'urn','text','links'} from the browser. Returns (lead or None, reason_if_skipped)."""
    text = raw.get("text") or ""
    name, headline, body = parse_post_text(text)
    if len(body) < 40:
        return None, "empty_or_short_body"
    if cfg.require_hiring_phrase and not is_hiring_post(body, cfg.hiring_phrases):
        return None, "no_hiring_phrase"
    matched = match_role(body, role_phrases)
    if cfg.require_role_match and not matched:
        return None, "role_not_mentioned"
    if not location_ok(f"{headline}\n{body}", cfg.location_keywords):
        return None, "location_mismatch"

    exp_min, exp_max = parse_experience(body)
    if cfg.max_required_years is not None and exp_min is not None and exp_min > cfg.max_required_years:
        return None, "experience_too_high"
    matches = skill_overlap(body, [*(skills or []), *cfg.extra_skills])
    if len(matches) < cfg.min_skill_matches:
        return None, "skills_mismatch"

    post_url, author_url = pick_links(raw.get("urn", ""), raw.get("links") or [])
    contact_links = extract_contact_links(raw.get("links") or [])
    contact_info_text = raw.get("contact_info_text") or ""
    emails = extract_emails("\n".join([body, contact_info_text, *(raw.get("links") or [])]))
    contact_mentioned = any(
        p.lower() in f"{body}\n{contact_info_text}".lower() for p in cfg.contact_phrases
    )
    if cfg.require_contact_signal and not emails and not (
        contact_mentioned and (author_url or contact_links)
    ):
        return None, "no_contact_details"
    company, source = extract_company(headline, body, name, author_url)
    is_person = "/in/" in author_url
    return Lead(
        post_id=make_post_id(raw.get("urn", ""), text),
        post_url=post_url,
        author_name=name,
        author_profile_url=author_url,
        author_headline=headline,
        recruiter_name=name if is_person else "",
        company=company,
        company_source=source,
        matched_role=role_name,
        query=query,
        emails=emails,
        contact_links=contact_links,
        raw_text=text,
        raw_links=list(raw.get("links") or []),
        contact_info_text=contact_info_text,
        jd=body[:MAX_JD_CHARS],
        needs_review=source not in ("author_page", "headline"),
        exp_min=exp_min, exp_max=exp_max, skill_matches=matches, match_score=len(matches),
    ), ""
