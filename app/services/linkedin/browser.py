"""LinkedIn access through the Chrome DevTools MCP server.

Code (not an LLM) chooses every browser action, so credentials never reach a model and
text inside a post cannot steer the browser. CAPTCHAs / checkpoints are NOT bypassed:
you solve them by hand in the visible window.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import sys
import threading
import time
from datetime import datetime
from urllib.parse import quote, urlsplit

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from app.core.config import get_settings

log = logging.getLogger(__name__)
_browser_lock = threading.Lock()  # one Chrome profile = one run at a time

_STATE_JS = """() => ({path: location.pathname,
  hasNav: !!document.querySelector('#global-nav, header nav, a[href*="/feed/"]')})"""

_LOGIN_JS = """() => {
  const set = (el, v) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(el, v);
    el.dispatchEvent(new Event('input', {bubbles: true}));
  };
  const visible = s => [...document.querySelectorAll(s)].find(e => e.offsetParent);
  const u = visible('#username, input[autocomplete^="username"], input[type="email"]');
  const p = visible('#password, input[type="password"]');
  if (!u || !p) return {ok: false};
  set(u, %s); set(p, %s);
  const b = visible('button[type="submit"]') ||
    [...document.querySelectorAll('button')].find(e => /^sign in$/i.test(e.innerText.trim()));
  if (b) b.click();
  return {ok: !!b};
}"""

_POSTS_JS = """() => {
  document.querySelectorAll('button').forEach(b => {
    if (/^(…\\s*)?(see )?more$/i.test(b.innerText.trim())) b.click();
  });
  let nodes = [...document.querySelectorAll('[data-urn^="urn:li:activity"], .feed-shared-update-v2')];
  if (!nodes.length) nodes = [...document.querySelectorAll('main [role="listitem"]')];
  nodes = nodes.filter(n => !nodes.some(o => o !== n && o.contains(n)));
  return nodes.map(n => ({
    urn: n.getAttribute('data-urn') || (n.querySelector('[data-urn]')?.getAttribute('data-urn')) || '',
    text: n.innerText,
    links: [...n.querySelectorAll('a[href]')].map(a => a.href)
  }));
}"""

_SINGLE_FALLBACK_JS = """() => {
  const m = document.querySelector('main') || document.body;
  return [{urn: '', text: m.innerText, links: [...m.querySelectorAll('a[href]')].map(a => a.href)}];
}"""

_CONTACT_INFO_CLICK_JS = """() => {
  const items = [...document.querySelectorAll('button, a, [role="button"]')];
  const item = items.find(e => /^contact info(?:rmation)?$/i.test(
    (e.innerText || e.getAttribute('aria-label') || '').trim()
  ));
  if (item) item.click();
  return !!item;
}"""

_CONTACT_INFO_READ_JS = """() => {
  const dialog = document.querySelector('[role="dialog"]');
  const main = document.querySelector('main');
  const heading = [...(main || document).querySelectorAll('h1,h2,h3')]
    .find(e => /contact info(?:rmation)?/i.test(e.innerText.trim()));
  const root = dialog || (heading && (heading.closest('section') || heading.parentElement.parentElement));
  if (!root) return {text: '', links: []};
  return {text: root.innerText || '', links: [...root.querySelectorAll('a[href]')].map(a => a.href)};
}"""

_SCROLL_JS = """() => {
  window.scrollTo(0, document.body.scrollHeight);
  const m = document.querySelector('main'); if (m) m.scrollTop = m.scrollHeight;
  [...document.querySelectorAll('button')]
    .find(b => /show more results|load more/i.test(b.innerText))?.click();
  return true;
}"""


class LinkedInError(RuntimeError):
    pass


def validate_post_url(url: str) -> str:
    """Only real LinkedIn post URLs may be opened."""
    p = urlsplit((url or "").strip())
    host = (p.hostname or "").lower()
    if p.scheme != "https" or not (host == "linkedin.com" or host.endswith(".linkedin.com")):
        raise LinkedInError("Only https://www.linkedin.com post links are accepted")
    if not p.path.startswith(("/posts/", "/feed/update/")):
        raise LinkedInError("That is not a LinkedIn post link (/posts/... or /feed/update/...)")
    return url.strip()


def search_url(query: str, date_posted: str, sort_by: str) -> str:
    return ("https://www.linkedin.com/search/results/content/"
            f"?keywords={quote(query)}&datePosted=%22{date_posted}%22&sortBy=%22{sort_by}%22")


class Browser:
    def __init__(self, session: ClientSession):
        self.session = session
        self.page_id = 1

    async def _call(self, tool: str, args: dict) -> str:
        started = time.monotonic()
        log.debug("Chrome DevTools MCP call started: %s", tool)
        try:
            res = await self.session.call_tool(tool, args)
        except Exception:
            log.exception("Chrome DevTools MCP call raised: %s", tool)
            raise
        text = "\n".join(getattr(c, "text", "") for c in res.content)
        if res.is_error:
            log.error("Chrome DevTools MCP call failed: %s (%d chars)", tool, len(text))
            raise LinkedInError(f"{tool} failed: {text[:300]}")
        log.debug("Chrome DevTools MCP call finished: %s elapsed_ms=%d", tool,
                  int((time.monotonic() - started) * 1000))
        return text

    async def select_page(self) -> None:
        m = re.search(r"^(\d+):.*\[selected\]", await self._call("list_pages", {}), re.M)
        if m:
            self.page_id = int(m.group(1))

    async def js(self, function: str):
        out = await self._call("evaluate_script", {"pageId": self.page_id, "function": function})
        m = re.search(r"```json\s*(.*?)\s*```", out, re.S)
        if not m:
            raise LinkedInError("Unexpected reply from the browser")
        return json.loads(m.group(1))

    async def goto(self, url: str) -> None:
        await self._call("navigate_page", {"pageId": self.page_id, "type": "url", "url": url})
        await asyncio.sleep(get_settings().linkedin_delay_seconds)

    async def capture_screenshot(self, label: str) -> None:
        """Save a best-effort screenshot without allowing diagnostics to break collection."""
        s = get_settings()
        if not s.linkedin_capture_screenshots:
            return
        safe_label = re.sub(r"[^A-Za-z0-9_-]+", "_", label).strip("_")[:60] or "page"
        try:
            out_dir = s.resolve(s.linkedin_debug_dir)
            out_dir.mkdir(parents=True, exist_ok=True)
            path = out_dir / f"{datetime.now():%Y%m%d_%H%M%S_%f}_{safe_label}.png"
            await self._call("take_screenshot", {"pageId": self.page_id, "filePath": str(path)})
            log.info("LinkedIn screenshot captured: %s", path)
        except Exception:
            log.exception("Could not capture LinkedIn screenshot for %s", safe_label)

    async def logged_in(self) -> bool:
        st = await self.js(_STATE_JS)
        blocked = st["path"].startswith(("/login", "/authwall", "/checkpoint", "/uas", "/signup"))
        return st["hasNav"] and not blocked and st["path"] != "/"

    async def ensure_login(self) -> None:
        s = get_settings()
        await self.goto("https://www.linkedin.com/feed/")
        if await self.logged_in():
            return
        if s.linkedin_email and s.linkedin_password:
            await self.goto("https://www.linkedin.com/login")
            await self.js(_LOGIN_JS % (json.dumps(s.linkedin_email),
                                       json.dumps(s.linkedin_password.get_secret_value())))
        log.warning("Waiting up to %ss for login (solve any check in the browser window)",
                    s.linkedin_manual_wait_seconds)
        for _ in range(s.linkedin_manual_wait_seconds // 5):
            await asyncio.sleep(5)
            if await self.logged_in():
                return
        raise LinkedInError("Not logged in. Check LINKEDIN_EMAIL / LINKEDIN_PASSWORD or log in by hand")

    async def search(self, url: str, limit: int) -> list[dict]:
        await self.goto(url)
        found: dict[str, dict] = {}
        stale = 0
        while len(found) < limit and stale < 3:
            before = len(found)
            posts = await self.js(_POSTS_JS)
            await self.capture_screenshot(f"search_batch_{stale + 1}")
            for post in posts:
                found[post["urn"] or post["text"][:200]] = post
            log.info("LinkedIn search batch: page=%s posts=%s total_unique=%s", url, len(posts), len(found))
            stale = stale + 1 if len(found) == before else 0
            await self.js(_SCROLL_JS)
            await asyncio.sleep(get_settings().linkedin_delay_seconds)
        return list(found.values())[:limit]

    async def single_post(self, url: str, *, capture_screenshot: bool = True) -> dict:
        await self.goto(validate_post_url(url))
        await self.js(_POSTS_JS)  # expands "see more"
        await asyncio.sleep(1)
        if capture_screenshot:
            await self.capture_screenshot("single_post")
        posts = await self.js(_POSTS_JS) or await self.js(_SINGLE_FALLBACK_JS)
        return posts[0]

    async def profile_contact_info(self, url: str) -> dict:
        """Read only contact details exposed on a LinkedIn profile's Contact info panel."""
        p = urlsplit((url or "").strip())
        host = (p.hostname or "").lower()
        if (p.scheme != "https" or not (host == "linkedin.com" or host.endswith(".linkedin.com"))
                or not p.path.startswith("/in/")):
            raise LinkedInError("Only LinkedIn member profile URLs can be used for contact lookup")
        await self.goto(url)
        await self.js(_CONTACT_INFO_CLICK_JS)
        await asyncio.sleep(0.8)
        details = await self.js(_CONTACT_INFO_READ_JS)
        log.info("LinkedIn profile contact panel read: profile_path=%s chars=%s links=%s",
                 p.path, len(details.get("text") or ""), len(details.get("links") or []))
        return details


def _server_params() -> StdioServerParameters:
    s = get_settings()
    npx = shutil.which("npx")
    if not npx:
        raise LinkedInError("npx not found. Install Node.js 22 or newer")
    profile = s.resolve(s.linkedin_profile_dir)
    profile.mkdir(parents=True, exist_ok=True)
    args = ["-y", s.chrome_devtools_mcp_package, "--no-usage-statistics",
            "--no-performance-crux", f"--userDataDir={profile}"]
    if s.linkedin_capture_screenshots:
        debug_dir = s.resolve(s.linkedin_debug_dir)
        debug_dir.mkdir(parents=True, exist_ok=True)
        args.append(f"--filesystemRoot={debug_dir}")
    if s.linkedin_headless:
        args.append("--headless")
    return StdioServerParameters(command=npx, args=args)


def run_in_browser(task):
    """Run `await task(browser)` in a logged-in session. Blocking; call from a worker thread."""
    async def main():
        error = result = None
        async with stdio_client(_server_params()) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                browser = Browser(session)
                try:
                    await browser.select_page()
                    await browser.ensure_login()
                    result = await task(browser)
                except Exception as exc:  # raise outside the MCP task group
                    error = exc
                    log.exception("LinkedIn browser run failed")
                    try:
                        await browser.capture_screenshot("browser_error")
                    except Exception:
                        log.exception("Could not capture browser error screenshot")
        if error:
            raise error
        return result

    if not _browser_lock.acquire(blocking=False):
        raise LinkedInError("The browser is busy with another run")
    try:
        factory = asyncio.ProactorEventLoop if sys.platform == "win32" else None
        with asyncio.Runner(loop_factory=factory) as runner:
            return runner.run(main())
    finally:
        _browser_lock.release()
