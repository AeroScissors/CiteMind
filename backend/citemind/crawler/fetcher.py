"""HTTP fetching with SSRF checks on every hop, size caps and timeouts."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from urllib.parse import urljoin

import httpx

from ..config import Settings
from ..security.ssrf import UnsafeURLError, validate_url


@dataclass
class FetchResult:
    url: str
    final_url: str
    status_code: int
    headers: dict[str, str]
    content: bytes
    redirects: list[str] = field(default_factory=list)
    elapsed_ms: int = 0
    truncated: bool = False

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()

    @property
    def text(self) -> str:
        charset = "utf-8"
        ct = self.headers.get("content-type", "")
        if "charset=" in ct:
            charset = ct.split("charset=")[-1].split(";")[0].strip() or "utf-8"
        try:
            return self.content.decode(charset, errors="replace")
        except LookupError:
            return self.content.decode("utf-8", errors="replace")


class FetchError(Exception):
    pass


class SafeFetcher:
    def __init__(self, settings: Settings, client: httpx.Client | None = None, *, resolver=None):
        self.settings = settings
        self._own_client = client is None
        self.client = client or httpx.Client(
            timeout=settings.crawl_timeout_seconds,
            follow_redirects=False,
            headers={"User-Agent": settings.crawl_user_agent, "Accept": "text/html,application/xhtml+xml,*/*;q=0.5"},
        )
        self._resolver = resolver

    def close(self) -> None:
        if self._own_client:
            self.client.close()

    def __enter__(self) -> SafeFetcher:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _validate(self, url: str) -> None:
        kwargs = {"resolver": self._resolver} if self._resolver else {}
        validate_url(url, self.settings.allow_hosts, **kwargs)

    def fetch(self, url: str, *, same_host_only: str | None = None) -> FetchResult:
        """Fetch ``url`` following at most ``crawl_max_redirects`` redirects.

        ``same_host_only`` (a registrable host) refuses redirects that leave
        that site, which blocks malicious off-site redirects during crawls.
        """
        redirects: list[str] = []
        current = url
        start = time.monotonic()
        for _ in range(self.settings.crawl_max_redirects + 1):
            try:
                self._validate(current)
            except UnsafeURLError as exc:
                raise FetchError(f"blocked: {exc}") from exc
            if same_host_only and not _same_site(current, same_host_only):
                raise FetchError(f"blocked: redirect left the site ({current})")
            try:
                with self.client.stream("GET", current) as resp:
                    if resp.status_code in (301, 302, 303, 307, 308) and "location" in resp.headers:
                        nxt = urljoin(current, resp.headers["location"])
                        redirects.append(nxt)
                        current = nxt
                        continue
                    chunks: list[bytes] = []
                    size = 0
                    truncated = False
                    for chunk in resp.iter_bytes():
                        size += len(chunk)
                        if size > self.settings.crawl_max_bytes:
                            truncated = True
                            break
                        chunks.append(chunk)
                    return FetchResult(
                        url=url,
                        final_url=current,
                        status_code=resp.status_code,
                        headers={k.lower(): v for k, v in resp.headers.items()},
                        content=b"".join(chunks),
                        redirects=redirects,
                        elapsed_ms=int((time.monotonic() - start) * 1000),
                        truncated=truncated,
                    )
            except httpx.HTTPError as exc:
                raise FetchError(f"network error: {type(exc).__name__}") from exc
        raise FetchError("too many redirects")


def _host(url: str) -> str:
    return (httpx.URL(url).host or "").lower().removeprefix("www.")


def _same_site(url: str, site_host: str) -> bool:
    host = _host(url)
    site = site_host.lower().removeprefix("www.")
    return host == site or host.endswith("." + site)
