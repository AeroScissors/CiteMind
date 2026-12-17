"""Citation normalisation, classification and support checking."""
from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from ..agents.text import content_tokens, sentences

TRACKING_PARAMS = re.compile(r"^(utm_\w+|gclid|fbclid|msclkid|mc_cid|mc_eid|ref|ref_src|srsltid)$", re.I)
REDIRECT_HOSTS = {"vertexaisearch.cloud.google.com"}


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower().removeprefix("www.")
    port = f":{parts.port}" if parts.port and parts.port not in (80, 443) else ""
    query = urlencode([(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if not TRACKING_PARAMS.match(k)])
    path = parts.path or "/"
    if len(path) > 1:
        path = path.rstrip("/")
    return urlunsplit(("https" if parts.scheme in ("http", "https") else parts.scheme, host + port, path, query, ""))


def citation_domain(url: str, title: str | None = None) -> str:
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    if host in REDIRECT_HOSTS and title and re.fullmatch(r"[a-z0-9.-]+\.[a-z]{2,}", title.strip().lower()):
        return title.strip().lower().removeprefix("www.")
    return host


def registrable(host: str) -> str:
    """Approximate registrable domain (last two labels, three for common
    second-level public suffixes such as co.uk)."""
    labels = host.split(".")
    if len(labels) >= 3 and labels[-2] in {"co", "com", "org", "net", "ac", "gov", "edu"} and len(labels[-1]) == 2:
        return ".".join(labels[-3:])
    return ".".join(labels[-2:])


def classify(domain: str, own_domain: str, competitor_domains: dict[str, int]) -> tuple[str, int | None]:
    reg = registrable(domain)
    if own_domain and reg == registrable(own_domain):
        return "own", None
    for d, bid in competitor_domains.items():
        if d and reg == registrable(d):
            return "competitor", bid
    return "third_party", None


def support_score(claim: str, source_text: str) -> float:
    """Best share of the claim's content words found in one passage of the
    source (a window of three sentences)."""
    claim_tokens = set(content_tokens(claim))
    if not claim_tokens or not source_text:
        return 0.0
    sents = sentences(source_text)
    best = 0.0
    for i in range(len(sents)):
        window = set(content_tokens(" ".join(sents[i : i + 3])))
        score = len(claim_tokens & window) / len(claim_tokens)
        if score > best:
            best = score
            if best >= 0.999:
                break
    return best


def support_status(score: float | None) -> str:
    if score is None:
        return "unverifiable"
    if score >= 0.6:
        return "supported"
    if score >= 0.3:
        return "partial"
    return "unsupported"
