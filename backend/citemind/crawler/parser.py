"""HTML parsing into the facts the audit and discovery agents need."""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urldefrag, urljoin, urlsplit

from bs4 import BeautifulSoup

_WS = re.compile(r"\s+")


@dataclass
class ParsedPage:
    title: str | None = None
    meta_description: str | None = None
    canonical: str | None = None
    lang: str | None = None
    meta_robots: str | None = None
    headings: list[dict[str, Any]] = field(default_factory=list)
    structured_data: list[Any] = field(default_factory=list)
    structured_data_errors: list[str] = field(default_factory=list)
    open_graph: dict[str, str] = field(default_factory=dict)
    internal_links: list[str] = field(default_factory=list)
    external_links: list[str] = field(default_factory=list)
    images_total: int = 0
    images_missing_alt: int = 0
    text: str = ""
    word_count: int = 0
    script_count: int = 0
    content_hash: str = ""
    paragraphs: list[str] = field(default_factory=list)


def _clean(s: str | None) -> str | None:
    if s is None:
        return None
    s = _WS.sub(" ", s).strip()
    return s or None


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").lower().removeprefix("www.")


def parse_html(html: str, base_url: str) -> ParsedPage:
    soup = BeautifulSoup(html, "lxml")
    page = ParsedPage()
    page.script_count = len(soup.find_all("script", src=True)) + len(
        [s for s in soup.find_all("script") if not s.get("type") or "javascript" in (s.get("type") or "")]
    )

    if soup.title and soup.title.string:
        page.title = _clean(soup.title.string)
    html_tag = soup.find("html")
    if html_tag and html_tag.get("lang"):
        page.lang = str(html_tag.get("lang"))[:32]

    for meta in soup.find_all("meta"):
        name = (meta.get("name") or "").lower()
        prop = (meta.get("property") or "").lower()
        content = meta.get("content")
        if content is None:
            continue
        if name == "description":
            page.meta_description = _clean(content)
        elif name == "robots":
            page.meta_robots = _clean(content)
        elif prop.startswith("og:"):
            page.open_graph[prop] = _clean(content) or ""

    link = soup.find("link", rel=lambda v: v and "canonical" in (v if isinstance(v, list) else [v]))
    if link and link.get("href"):
        page.canonical = urljoin(base_url, link["href"])

    for script in soup.find_all("script", type="application/ld+json"):
        raw = script.string or script.get_text() or ""
        try:
            data = json.loads(raw)
            if isinstance(data, list):
                page.structured_data.extend(data)
            else:
                page.structured_data.append(data)
        except json.JSONDecodeError as exc:
            page.structured_data_errors.append(f"invalid JSON-LD: {exc.msg}")

    base_host = _host(base_url)
    internal: list[str] = []
    external: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        absolute, _ = urldefrag(urljoin(base_url, href))
        if not absolute.startswith(("http://", "https://")):
            continue
        host = _host(absolute)
        (internal if host == base_host else external).append(absolute)
    page.internal_links = sorted(set(internal))
    page.external_links = sorted(set(external))

    imgs = soup.find_all("img")
    page.images_total = len(imgs)
    page.images_missing_alt = sum(1 for i in imgs if not (i.get("alt") or "").strip())

    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()

    for h in soup.find_all(re.compile(r"^h[1-6]$")):
        txt = _clean(h.get_text(" "))
        if txt:
            page.headings.append({"level": int(h.name[1]), "text": txt[:300]})

    paragraphs = []
    for el in soup.find_all(["p", "li", "dd", "td", "blockquote"]):
        txt = _clean(el.get_text(" "))
        if txt and len(txt) > 20:
            paragraphs.append(txt)
    page.paragraphs = paragraphs[:400]

    body = soup.body or soup
    text = _clean(body.get_text(" ")) or ""
    page.text = text[:100_000]
    page.word_count = len(text.split())
    page.content_hash = hashlib.sha256(text.encode()).hexdigest()
    return page
