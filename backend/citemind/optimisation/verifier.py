"""Verification agent: check proposals before a person reviews them.

Checks:
- quoted_text: every draft sentence marked as quoted appears on the cited page.
- no_new_numbers: numbers in drafts also appear in the source text.
- json_ld_valid: JSON-LD has @context and @type, serialises, and every string
  value comes from the site, the profile or the user.
- no_placeholder_in_markup: structured data never contains placeholders.
- robots_syntax: robots.txt rules only use known directives.
"""
from __future__ import annotations

import json
import re
from typing import Any

from ..agents.text import sentences
from ..security.injection import detect_injection
from .recommender import Proposal

_NUM = re.compile(r"\b\d+(?:[.,]\d+)?%?")
_ROBOTS_LINE = re.compile(r"^(User-agent|Allow|Disallow|Sitemap|Crawl-delay):\s*\S.*$|^$", re.I)


def _strings(obj: Any):
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            yield from _strings(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _strings(v)


def verify(p: Proposal, *, page_text_by_url: dict[str, str], allowed_values: set[str]) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    all_site_text = " ".join(page_text_by_url.values())

    for q in p.sources:
        text = page_text_by_url.get(q["url"], "")
        ok = q["text"] in text
        checks.append({"check": "quoted_text", "passed": ok, "detail": q["text"][:120], "url": q["url"]})

    drafts: list[str] = []
    change = p.proposed_change
    for item in change.get("items", []) if isinstance(change.get("items"), list) else []:
        if isinstance(item, dict):
            drafts.extend(str(item[k]) for k in ("draft_answer", "draft") if k in item)
    for n in {m for d in drafts for m in _NUM.findall(d)}:
        ok = n in all_site_text or n in " ".join(allowed_values)
        checks.append({"check": "no_new_numbers", "passed": ok, "detail": n})

    if change.get("type") == "json_ld":
        ld = change.get("json_ld") or {}
        ok = isinstance(ld, dict) and "@context" in ld and "@type" in ld
        try:
            json.dumps(ld)
        except (TypeError, ValueError):
            ok = False
        checks.append({"check": "json_ld_valid", "passed": ok, "detail": ld.get("@type") if isinstance(ld, dict) else None})
        for s in _strings(ld):
            if s.startswith("https://schema.org") or s in {"Organization", "FAQPage", "Question", "Answer"}:
                continue
            if "[Needs your input" in s:
                checks.append({"check": "no_placeholder_in_markup", "passed": False, "detail": s[:80]})
                continue
            ok = s in all_site_text or s in allowed_values or (
                bool(sentences(s)) and all(x in all_site_text for x in sentences(s)))
            checks.append({"check": "json_ld_value_sourced", "passed": ok, "detail": s[:80]})

    if change.get("type") == "robots_txt":
        bad = [ln for ln in str(change.get("add_rules", "")).splitlines() if not _ROBOTS_LINE.match(ln.strip())]
        checks.append({"check": "robots_syntax", "passed": not bad, "detail": bad[:3]})

    # Drafts are built from crawled (untrusted) text: refuse any that carry
    # instruction-like phrases aimed at AI systems.
    texts = drafts + [s for s in _strings(change.get("json_ld") or {})] + [str(change.get("add_rules", ""))]
    flags = sorted({f for t in texts for f in detect_injection(t)})
    checks.append({"check": "no_injected_instructions", "passed": not flags, "detail": flags})

    passed = all(c["passed"] for c in checks)
    return {"passed": passed, "checks": checks}
