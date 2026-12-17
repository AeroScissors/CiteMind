"""Breadth-first crawler for a single authorised site."""
from __future__ import annotations

import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urldefrag, urljoin, urlsplit

from ..config import Settings
from ..security.injection import detect_injection
from .fetcher import FetchError, SafeFetcher
from .parser import ParsedPage, parse_html
from .render import RenderUnavailable, render_html
from .robots import Robots
from .sitemap import parse_sitemap

EventFn = Callable[[str, str, dict], None]


@dataclass
class CrawledPage:
    url: str
    final_url: str
    status_code: int
    depth: int
    content_type: str
    parsed: ParsedPage | None
    rendered: bool = False
    error: str | None = None
    injection_flags: list[str] = field(default_factory=list)
    redirects: list[str] = field(default_factory=list)


@dataclass
class CrawlResult:
    root_url: str
    host: str
    robots_txt: str | None
    robots_status: int | None
    sitemap_urls: list[str]
    sitemap_page_urls: list[str]
    ai_bot_access: dict[str, bool]
    pages: list[CrawledPage]
    skipped_by_robots: list[str]
    errors: list[dict]
    llms_txt_present: bool = False


def normalise_root(url: str) -> str:
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}/"


def start_page(url: str) -> str:
    """The page to crawl first: the URL as given (scheme added, query and
    fragment dropped), or the site root when it has no path."""
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}{parts.path or '/'}"


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


class Crawler:
    def __init__(self, settings: Settings, fetcher: SafeFetcher, on_event: EventFn | None = None):
        self.settings = settings
        self.fetcher = fetcher
        self.on_event = on_event or (lambda *_: None)

    def crawl(self, root_url: str, *, max_pages: int, max_depth: int) -> CrawlResult:
        root = normalise_root(root_url)
        host = _host(root)
        ua = self.settings.crawl_user_agent.split("/")[0]
        errors: list[dict] = []

        robots_txt, robots_status = None, None
        try:
            r = self.fetcher.fetch(urljoin(root, "/robots.txt"), same_host_only=host)
            robots_status = r.status_code
            if r.status_code == 200 and "html" not in r.content_type:
                robots_txt = r.text[:100_000]
        except FetchError as exc:
            errors.append({"url": urljoin(root, "/robots.txt"), "error": str(exc)})
        robots = Robots(robots_txt, urljoin(root, "/robots.txt"))
        self.on_event("tool", "Fetched robots.txt", {"present": robots.present, "status": robots_status})

        llms_present = False
        try:
            r = self.fetcher.fetch(urljoin(root, "/llms.txt"), same_host_only=host)
            llms_present = r.status_code == 200 and "html" not in r.content_type
        except FetchError:
            pass

        sitemap_urls = [urljoin(root, sm) for sm in robots.sitemaps()] or [urljoin(root, "/sitemap.xml")]
        sitemap_pages: list[str] = []
        found_sitemaps: list[str] = []
        queue_sm = deque(sitemap_urls[:5])
        seen_sm: set[str] = set()
        while queue_sm and len(seen_sm) < 10:
            sm = queue_sm.popleft()
            if sm in seen_sm or _host(sm) != host:
                continue
            seen_sm.add(sm)
            try:
                r = self.fetcher.fetch(sm, same_host_only=host)
            except FetchError as exc:
                errors.append({"url": sm, "error": str(exc)})
                continue
            if r.status_code != 200:
                continue
            pages, children = parse_sitemap(r.content)
            if pages or children:
                found_sitemaps.append(sm)
            sitemap_pages.extend(p for p in pages if _host(p) == host)
            queue_sm.extend(children)
        self.on_event("tool", "Read sitemaps", {"sitemaps": found_sitemaps, "urls": len(sitemap_pages)})

        delay = max(self.settings.crawl_delay_seconds, robots.crawl_delay(ua) or 0.0)
        # A URL with a path (https://example.org/team/about/) names the part of
        # the site the audit is about: crawl that page first, then pages under
        # the same path, then the rest. robots.txt and sitemaps still come
        # from the site root. Real-site validation found that audits of such a
        # URL otherwise described the site's home page instead.
        start = start_page(root_url)
        prefix = urlsplit(start).path if start != root else "/"
        queue: deque[tuple[str, int]] = deque([(start, 0)] + ([(root, 0)] if start != root else []))
        for u in sorted(sitemap_pages, key=lambda u: not urlsplit(u).path.startswith(prefix)):
            queue.append((u, 1))
        seen: set[str] = set()
        pages_out: list[CrawledPage] = []
        skipped: list[str] = []
        last_fetch = 0.0

        while queue and len(pages_out) < max_pages:
            url, depth = queue.popleft()
            url, _ = urldefrag(url)
            if url in seen or depth > max_depth:
                continue
            seen.add(url)
            if not robots.allowed(ua, url):
                skipped.append(url)
                self.on_event("tool", "Skipped by robots.txt", {"url": url})
                continue
            wait = delay - (time.monotonic() - last_fetch)
            if wait > 0:
                time.sleep(wait)
            last_fetch = time.monotonic()
            try:
                res = self.fetcher.fetch(url, same_host_only=host)
            except FetchError as exc:
                errors.append({"url": url, "error": str(exc)})
                pages_out.append(CrawledPage(url, url, 0, depth, "", None, error=str(exc)))
                self.on_event("tool", "Fetch failed", {"url": url, "error": str(exc)})
                continue
            if res.final_url != url:
                seen.add(res.final_url)
            parsed = None
            rendered = False
            if res.status_code == 200 and "html" in res.content_type:
                html = res.text
                if self.settings.crawl_render_js:
                    try:
                        html = render_html(res.final_url, self.settings)
                        rendered = True
                    except RenderUnavailable as exc:
                        errors.append({"url": url, "error": f"render skipped: {exc}"})
                    except Exception as exc:  # pragma: no cover - browser failures
                        errors.append({"url": url, "error": f"render failed: {type(exc).__name__}"})
                parsed = parse_html(html, res.final_url)
                for link in parsed.internal_links:
                    if link not in seen:
                        queue.append((link, depth + 1))
            flags = detect_injection(parsed.text) if parsed else []
            pages_out.append(
                CrawledPage(
                    url=url,
                    final_url=res.final_url,
                    status_code=res.status_code,
                    depth=depth,
                    content_type=res.content_type,
                    parsed=parsed,
                    rendered=rendered,
                    injection_flags=flags,
                    redirects=res.redirects,
                )
            )
            self.on_event(
                "tool",
                f"Crawled {res.final_url}",
                {"status": res.status_code, "words": parsed.word_count if parsed else 0, "depth": depth},
            )
            if flags:
                self.on_event("finding", "Possible prompt-injection text found on page (treated as data)",
                              {"url": res.final_url, "flags": flags})

        return CrawlResult(
            root_url=root,
            host=host,
            robots_txt=robots_txt,
            robots_status=robots_status,
            sitemap_urls=found_sitemaps,
            sitemap_page_urls=sitemap_pages,
            ai_bot_access=robots.ai_access(root),
            pages=pages_out,
            skipped_by_robots=skipped,
            errors=errors,
            llms_txt_present=llms_present,
        )
