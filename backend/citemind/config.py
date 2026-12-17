"""Runtime configuration.

All settings come from environment variables (prefix ``CITEMIND_``) or a local
``.env`` file. Provider API keys are read from their conventional variable
names and are never written to the database, logs or API responses.
"""
from __future__ import annotations

import json
from functools import lru_cache
from typing import Any

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="CITEMIND_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://citemind:citemind@localhost:5432/citemind"
    # When set, every API request must send ``Authorization: Bearer <token>``.
    api_token: str | None = None
    cors_origins: str = "http://localhost:3000"
    # "inline" runs agent workflows in a background thread of the API process.
    # "worker" leaves queued runs for ``python -m citemind.worker``.
    execution_mode: str = "inline"

    # ---- Crawl limits -------------------------------------------------
    crawl_max_pages: int = 25
    crawl_max_depth: int = 2
    crawl_timeout_seconds: float = 15.0
    crawl_max_bytes: int = 2_000_000
    crawl_delay_seconds: float = 0.5
    crawl_user_agent: str = "CiteMindBot/0.1 (+https://github.com/AeroScissors/CiteMind)"
    crawl_max_redirects: int = 5
    # SSRF guard: private, loopback and link-local addresses are refused unless
    # the host is listed here (used for local fixtures and tests only).
    crawl_allow_hosts: str = ""
    crawl_render_js: bool = False  # Playwright rendering, needs `playwright install chromium`

    # ---- Agent budgets (per run) ---------------------------------------
    run_max_ai_requests: int = 60
    run_max_cost_usd: float = 2.0
    run_max_seconds: int = 900
    run_max_retries: int = 2
    trials_per_prompt: int = 3
    max_prompts_per_run: int = 12
    loop_max_iterations: int = 5
    experiment_min_wait_days: int = 14

    # ---- Providers ------------------------------------------------------
    # Comma-separated provider ids to query. "mock" is the deterministic
    # development provider and is always labelled as mock data.
    providers: str = "mock"
    openai_model: str = "gpt-6.3-astra"
    gemini_model: str = "gemini-3.8-flash"
    perplexity_model: str = "perplexity/sonar"
    provider_timeout_seconds: float = 60.0
    provider_requests_per_minute: int = 30
    cache_ttl_hours: int = 24
    # JSON price table: {"openai:gpt-x": {"input_per_mtok": 1.0, "output_per_mtok": 2.0, "per_search": 0.01}}
    # Prices are not shipped as defaults because they change; costs are
    # reported as unknown until configured.
    price_table: str = "{}"

    # Provider keys use their vendors' conventional names (no prefix).
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    gemini_api_key: str | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    perplexity_api_key: str | None = Field(default=None, validation_alias="PERPLEXITY_API_KEY")

    @field_validator("execution_mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in {"inline", "worker"}:
            raise ValueError("CITEMIND_EXECUTION_MODE must be 'inline' or 'worker'")
        return v

    @property
    def provider_list(self) -> list[str]:
        return [p.strip().lower() for p in self.providers.split(",") if p.strip()]

    @property
    def allow_hosts(self) -> set[str]:
        return {h.strip().lower() for h in self.crawl_allow_hosts.split(",") if h.strip()}

    @property
    def prices(self) -> dict[str, dict[str, float]]:
        try:
            data: Any = json.loads(self.price_table or "{}")
        except json.JSONDecodeError as exc:  # pragma: no cover - config error
            raise ValueError("CITEMIND_PRICE_TABLE must be valid JSON") from exc
        return data if isinstance(data, dict) else {}

    def default_budget(self) -> dict[str, Any]:
        return {
            "max_ai_requests": self.run_max_ai_requests,
            "max_cost_usd": self.run_max_cost_usd,
            "max_seconds": self.run_max_seconds,
            "max_retries": self.run_max_retries,
            "crawl_max_pages": self.crawl_max_pages,
            "crawl_max_depth": self.crawl_max_depth,
            "trials_per_prompt": self.trials_per_prompt,
            "max_prompts": self.max_prompts_per_run,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
