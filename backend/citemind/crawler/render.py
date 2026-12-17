"""Optional JavaScript rendering with Playwright.

Disabled by default (``CITEMIND_CRAWL_RENDER_JS``). Requires
``pip install playwright && playwright install chromium``. The rendered page
is only requested for URLs that already passed the SSRF checks, and every
sub-request the browser makes is checked again.
"""
from __future__ import annotations

from ..config import Settings
from ..security.ssrf import UnsafeURLError, validate_url


class RenderUnavailable(RuntimeError):
    pass


def render_html(url: str, settings: Settings) -> str:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:  # pragma: no cover - optional dependency
        raise RenderUnavailable("playwright is not installed") from exc

    def _guard(route):  # pragma: no cover - needs a browser
        try:
            validate_url(route.request.url, settings.allow_hosts)
        except UnsafeURLError:
            return route.abort()
        return route.continue_()

    with sync_playwright() as p:  # pragma: no cover - needs a browser
        browser = p.chromium.launch()
        try:
            page = browser.new_page(user_agent=settings.crawl_user_agent)
            page.route("**/*", _guard)
            page.goto(url, timeout=int(settings.crawl_timeout_seconds * 1000), wait_until="networkidle")
            return page.content()
        finally:
            browser.close()
