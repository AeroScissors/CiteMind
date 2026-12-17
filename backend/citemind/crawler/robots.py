"""robots.txt parsing, including which AI crawlers a site allows."""
from __future__ import annotations

from urllib.robotparser import RobotFileParser

# Documented crawler user agents of AI search and training systems.
AI_USER_AGENTS = [
    "GPTBot",
    "OAI-SearchBot",
    "ChatGPT-User",
    "Google-Extended",
    "PerplexityBot",
    "ClaudeBot",
    "CCBot",
    "Bingbot",
    "Googlebot",
]


class Robots:
    def __init__(self, text: str | None, url: str):
        self.text = text
        self.parser = RobotFileParser()
        self.parser.set_url(url)
        self.parser.parse((text or "").splitlines())
        self.present = text is not None

    def allowed(self, user_agent: str, url: str) -> bool:
        if not self.present:
            return True
        return self.parser.can_fetch(user_agent, url)

    def sitemaps(self) -> list[str]:
        return list(self.parser.site_maps() or [])

    def crawl_delay(self, user_agent: str) -> float | None:
        d = self.parser.crawl_delay(user_agent)
        return float(d) if d is not None else None

    def ai_access(self, root_url: str) -> dict[str, bool]:
        return {ua: self.allowed(ua, root_url) for ua in AI_USER_AGENTS}
