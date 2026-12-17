"""Citation verification: does the cited page exist, can it be read, and does
it support what the answer says?

A page that loads (HTTP 200) is not evidence. Each citation gets one status:

* ``verified`` - the page was read and supports the claim it is cited for:
  most of the claim's words appear together in one passage, every number in
  the claim is on the page, and a bare reference ("Website: monzo.com") lands
  on the named organisation's site.
* ``unsupported`` - the page was read but does not back the claim.
* ``broken`` - the page does not exist: the domain does not resolve, the
  server answers 404 or 410, or the server answers 200 with a "page not
  found" page or by sending a deep link to its home page.
* ``inaccessible`` - the page may exist but could not be read: robots.txt
  forbids it, the server refuses (401, 403, 429, 451), errors (5xx), times
  out, or sends something other than HTML.
* ``unchecked`` - not checked: a reserved or placeholder domain
  (example.com in a code sample), or the fetch budget for the run was spent.

The rules are deterministic; no model is asked.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urljoin, urlsplit

from ..agents.text import content_tokens, sentences
from .citations import support_score

STATUSES = ("verified", "unsupported", "broken", "inaccessible", "unchecked")
RESERVED = (".example", ".test", ".invalid", ".localhost")
# RFC 2606 example domains: answers use them in code samples ("curl
# https://api.example.com/users"); they are placeholders, not citations.
PLACEHOLDER = re.compile(r"(?:^|\.)example\.(?:com|org|net)$")
_BARE_DOMAIN = re.compile(r"\b(?:www\.)?[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}(?:/\S*)?", re.I)
_PROPER = re.compile(r"\b[A-Z][\w'’&-]+(?:\s+(?:of|the|and|for|de|&)?\s*[A-Z][\w'’&-]+)*")
SOFT_404 = re.compile(r"\b(?:page (?:not found|cannot be found|could not be found|doesn'?t exist|does not exist|is missing|"
                      r"you (?:requested|were looking for) (?:could not|cannot|was not|wasn't))|404 (?:error|not found|page)|"
                      r"error 404|not found|sorry,? (?:we|this) (?:can'?t|couldn'?t) find|no longer (?:exists|available))\b", re.I)
_NUM = re.compile(r"\b(?:19|20)\d{2}\b|\b\d+(?:[.,]\d+)?%|\b\d{2,}(?:[.,]\d+)?\b")
_MD_LINK = re.compile(r"\[([^\]]*)\]\((https?://[^)\s]+)\)")
SUPPORTED_AT = 0.6


@dataclass
class Verdict:
    status: str
    reason: str
    http_status: int | None = None
    final_url: str | None = None
    score: float | None = None
    claim: str = ""
    claim_kind: str = "statement"
    missing: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"status": self.status, "reason": self.reason, "http_status": self.http_status,
                "final_url": self.final_url, "score": self.score, "claim": self.claim[:500],
                "claim_kind": self.claim_kind, "missing": self.missing[:10],
                "checked_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}

    @property
    def support_status(self) -> str:
        """The older support_status vocabulary, kept for existing readers."""
        return {"verified": "supported", "unsupported": "unsupported"}.get(self.status, "unverifiable")


def claim_for_url(answer: str, url: str) -> tuple[str, str]:
    """The sentence of ``answer`` that cites ``url``, with links and markup
    removed, and whether it is a statement or a bare reference."""
    target = url.rstrip("/")
    for s in sentences(answer or ""):
        if target in s or url in s:
            plain = _MD_LINK.sub(lambda m: m.group(1), s)
            plain = re.sub(r"https?://\S+", " ", plain)
            plain = re.sub(r"[*_`#>]+", " ", plain)
            plain = " ".join(plain.split())
            return plain, claim_kind(plain)
    return "", "reference"


_REF_WORDS = {"website", "site", "official", "visit", "link", "source", "sources", "more", "information", "learn", "url",
              "see", "page", "details", "read", "check", "find", "available"}


def claim_kind(claim: str) -> str:
    """"statement" when the text asserts something checkable, "reference"
    when it only points at a page ("Website: monzo.com")."""
    # Domain names are pointers, not claims ("Website: wise.com | revolut.com").
    rest = _BARE_DOMAIN.sub(" ", claim or "")
    words = [w for w in content_tokens(rest) if w not in _REF_WORDS]
    return "statement" if len(words) >= 3 else "reference"


def is_placeholder(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    return any(host.endswith(r) for r in RESERVED) or bool(PLACEHOLDER.search(host))


def fetch_kind(error: str) -> tuple[str, str]:
    m = error.lower()
    if "cannot resolve" in m or "gaierror" in m or "name or service not known" in m:
        return "broken", "the domain does not resolve"
    if "connecterror" in m:
        return "broken", "nothing answered at this address"
    if "timeout" in m:
        return "inaccessible", "the server did not answer in time"
    if "blocked" in m:
        return "inaccessible", "the address was refused by the fetcher's safety rules"
    if "too many redirects" in m:
        return "inaccessible", "too many redirects"
    return "inaccessible", "the page could not be fetched"


def judge_response(url: str, status_code: int, final_url: str, content_type: str, title: str, text: str) -> Verdict | None:
    """Status from the HTTP response alone, or None if the page was read."""
    if status_code in (404, 410):
        return Verdict("broken", f"the server answered {status_code}", status_code, final_url)
    if status_code in (401, 403, 407, 429, 451):
        return Verdict("inaccessible", f"the server refused access ({status_code})", status_code, final_url)
    if status_code >= 400:
        return Verdict("inaccessible", f"the server answered {status_code}", status_code, final_url)
    if "html" not in (content_type or ""):
        return Verdict("inaccessible", f"content type {content_type or 'unknown'} was not read", status_code, final_url)
    src, dst = urlsplit(url), urlsplit(final_url or url)
    deep = len([p for p in src.path.split("/") if p]) >= 1
    # A move to another host (torproject.org/donate -> donate.torproject.org)
    # is the page moving, not a dead link sent home.
    same_host = (src.hostname or "").lower().removeprefix("www.") == (dst.hostname or "").lower().removeprefix("www.")
    if deep and same_host and (dst.path in ("", "/") or re.fullmatch(r"/[a-z]{2}(?:-[a-z]{2})?/?", dst.path or "", re.I)) \
            and src.path.rstrip("/") != dst.path.rstrip("/"):
        return Verdict("broken", "the link redirects to the site's home page, so the cited page no longer exists",
                       status_code, final_url)
    head = f"{title or ''} {(text or '')[:600]}"
    if SOFT_404.search(title or "") or (len((text or "").split()) < 150 and SOFT_404.search(head)):
        return Verdict("broken", "the server answered 200 with a 'page not found' page", status_code, final_url)
    return None


def judge_support(claim: str, kind: str, page_text: str, page_title: str, *, names: list[str],
                  final_url: str, http_status: int | None) -> Verdict:
    """Does a page that was read back the claim?"""
    blob = f"{page_title} {page_text}"
    low = blob.lower()
    if kind == "reference":
        named = [n for n in names if n and n.lower() in low]
        if named or not names:
            return Verdict("verified", "the page exists and is the named organisation's page" if named else
                           "the page exists; the answer cites it without a claim", http_status, final_url, 1.0, claim, kind)
        return Verdict("unsupported", "the page does not name the organisation it is cited for", http_status, final_url,
                       0.0, claim, kind, names[:3])
    score = support_score(claim, blob)
    home = urlsplit(final_url or "").path in ("", "/")
    if home and not _NUM.search(claim):
        # A sentence describing an organisation, cited to that organisation's
        # home page ("London School of Economics - publishes policy briefs"):
        # the page is the organisation's own, though the description is not
        # checked word by word.
        orgs = [m.group(0) for m in _PROPER.finditer(claim) if len(m.group(0)) > 3]
        orgs = [o for o in orgs if o.lower() not in _REF_WORDS]
        named = [o for o in orgs if (" " in o and o.lower() in low) or (" " not in o and o in (page_title or ""))]
        if named and score < SUPPORTED_AT:
            return Verdict("verified", f"the organisation's own home page ({named[0]}); the description itself was not checked "
                           "word by word", http_status, final_url, round(score, 3), claim, "reference")
    nums = {n.rstrip("%").replace(",", "") for n in _NUM.findall(claim)}
    page_nums = {n.rstrip("%").replace(",", "") for n in _NUM.findall(blob)}
    missing_nums = sorted(nums - page_nums)
    claim_tokens = set(content_tokens(claim))
    page_tokens = set(content_tokens(blob))
    missing = sorted(claim_tokens - page_tokens)[:10]
    if score >= SUPPORTED_AT and not missing_nums:
        return Verdict("verified", f"{round(score * 100)}% of the claim's key words appear together on the page",
                       http_status, final_url, round(score, 3), claim, kind, missing)
    why = (f"the page does not contain {', '.join(missing_nums[:3])}" if missing_nums and score >= SUPPORTED_AT else
           f"only {round(score * 100)}% of the claim's key words appear together on the page")
    return Verdict("unsupported", why, http_status, final_url, round(score, 3), claim, kind, missing_nums + missing)


class Verifier:
    """Fetches cited pages politely (robots.txt, one request per host per
    ``delay`` seconds, a fixed budget) and judges each citation."""

    def __init__(self, fetcher, user_agent: str, *, budget: int = 20, delay: float = 1.0, parse=None):
        from ..crawler.robots import Robots

        self._Robots = Robots
        self.fetcher = fetcher
        self.ua = user_agent.split("/")[0]
        self.budget = budget
        self.delay = delay
        self.robots: dict[str, Any] = {}
        self.dead: dict[str, str] = {}
        self.last: dict[str, float] = {}
        self.cache: dict[str, tuple[Verdict | None, str, str, int | None, str]] = {}
        if parse is None:
            from ..crawler.parser import parse_html
            parse = parse_html
        self.parse = parse

    def _robots_for(self, origin: str):
        if origin not in self.robots and origin not in self.dead:
            try:
                r = self.fetcher.fetch(urljoin(origin, "/robots.txt"))
                body = r.text if r.status_code == 200 and "html" not in r.content_type else None
                self.robots[origin] = self._Robots(body, urljoin(origin, "/robots.txt"))
            except Exception as exc:  # noqa: BLE001 - recorded as the reason
                self.dead[origin] = str(exc)
        return self.robots.get(origin)

    def page(self, url: str) -> tuple[Verdict | None, str, str, int | None, str]:
        """(early verdict or None, title, text, http status, final url)."""
        if url in self.cache:
            return self.cache[url]
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        if any(host.endswith(r) for r in RESERVED):
            out: tuple = (Verdict("unchecked", "reserved test domain (simulated data)"), "", "", None, url)
            self.cache[url] = out
            return out
        if PLACEHOLDER.search(host):
            out = (Verdict("unchecked", "placeholder example domain, as used in code samples; not a citation"), "", "", None, url)
            self.cache[url] = out
            return out
        if self.budget <= 0:
            return (Verdict("unchecked", "the run's page-check budget was used up"), "", "", None, url)
        origin = f"{parts.scheme}://{parts.netloc}"
        rb = self._robots_for(origin)
        if origin in self.dead:
            status, why = fetch_kind(self.dead[origin])
            out = (Verdict(status, why), "", "", None, url)
            self.cache[url] = out
            return out
        if rb is not None and not rb.allowed(self.ua, url):
            out = (Verdict("inaccessible", "robots.txt does not allow this page to be fetched"), "", "", None, url)
            self.cache[url] = out
            return out
        wait = self.delay - (time.monotonic() - self.last.get(origin, 0.0))
        if wait > 0:
            time.sleep(wait)
        self.last[origin] = time.monotonic()
        self.budget -= 1
        try:
            res = self.fetcher.fetch(url)
        except Exception as exc:  # noqa: BLE001
            status, why = fetch_kind(str(exc))
            out = (Verdict(status, why), "", "", None, url)
            self.cache[url] = out
            return out
        title, text = "", ""
        if res.status_code == 200 and "html" in res.content_type:
            parsed = self.parse(res.text, res.final_url)
            title, text = parsed.title or "", parsed.text or ""
        early = judge_response(url, res.status_code, res.final_url, res.content_type, title, text)
        out = (early, title, text, res.status_code, res.final_url)
        self.cache[url] = out
        return out

    def verify(self, url: str, claim: str, kind: str, names: list[str], *, known_text: str | None = None,
               known_title: str = "") -> Verdict:
        if known_text is not None:
            return judge_support(claim, kind, known_text, known_title, names=names, final_url=url, http_status=200)
        early, title, text, status, final = self.page(url)
        if early is not None:
            early.claim, early.claim_kind = claim, kind
            if early.http_status is None:
                early.http_status = status
            return early
        return judge_support(claim, kind, text, title, names=names, final_url=final, http_status=status)
