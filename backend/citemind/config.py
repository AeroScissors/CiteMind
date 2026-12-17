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
    # "nvidia_chat" in CITEMIND_PROVIDERS asks an NVIDIA NIM chat model the
    # benchmark questions with no web search. Its answers are real model
    # output labelled model_only, never observed AI search data. Defaults to
    # NVIDIA_MODEL.
    nvidia_answer_model: str | None = None
    provider_timeout_seconds: float = 60.0
    provider_requests_per_minute: int = 30
    cache_ttl_hours: int = 24
    # JSON price table: {"openai:gpt-x": {"input_per_mtok": 1.0, "output_per_mtok": 2.0, "per_search": 0.01}}
    # Prices are not shipped as defaults because they change; costs are
    # reported as unknown until configured.
    price_table: str = "{}"
    # Per-provider request/token/search limits per run and per day, JSON
    # provider id -> limits (see providers/budgets.py). Empty: the defaults
    # for the paid providers apply.
    provider_budgets: str = ""

    # Provider keys use their vendors' conventional names (no prefix).
    openai_api_key: str | None = Field(default=None, validation_alias="OPENAI_API_KEY")
    gemini_api_key: str | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    perplexity_api_key: str | None = Field(default=None, validation_alias="PERPLEXITY_API_KEY")

    # ---- Analysis model (LLM) ------------------------------------------------
    # The analysis model reads crawled pages and observed AI answers and
    # writes model analysis (entities, gaps, reports, plans). It never stands
    # in for observed AI search data. "auto" uses NVIDIA NIM when
    # NVIDIA_API_KEY is set and otherwise skips model analysis; "mock" is a
    # deterministic, labelled stand-in for demos and tests.
    llm_provider: str = "auto"
    nvidia_api_key: str | None = Field(default=None, validation_alias="NVIDIA_API_KEY")
    nvidia_model: str = Field(default="nvidia/nemotron-3.5-lightning-30b-a3b", validation_alias="NVIDIA_MODEL")
    nvidia_base_url: str = Field(default="https://integrate.api.nvidia.com/v1", validation_alias="NVIDIA_BASE_URL")
    llm_timeout_seconds: float = 120.0
    llm_max_retries: int = 3
    llm_max_concurrency: int = 4
    llm_requests_per_minute: int = 30
    llm_max_output_tokens: int = 4096
    # "json_object" sends response_format {"type": "json_object"}; "prompt"
    # relies on the instructions alone. Output is schema-validated either way.
    llm_json_mode: str = "json_object"
    llm_thinking: bool = False
    # Native tool calling in the planner: "auto" uses it only for models whose
    # tool support was checked (llm/models.py); "on" tries it for any model
    # (used by the benchmark); "off" always sends the evidence inline.
    llm_tools: str = "auto"
    llm_cache_ttl_hours: int = 24
    run_max_llm_requests: int = 20
    run_max_llm_tokens: int = 200_000

    @field_validator("execution_mode")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in {"inline", "worker"}:
            raise ValueError("CITEMIND_EXECUTION_MODE must be 'inline' or 'worker'")
        return v

    @field_validator("llm_provider")
    @classmethod
    def _llm(cls, v: str) -> str:
        v = v.strip().lower()
        if v not in {"auto", "nvidia", "mock", "none"}:
            raise ValueError("CITEMIND_LLM_PROVIDER must be auto, nvidia, mock or none")
        return v

    @field_validator("llm_json_mode")
    @classmethod
    def _json_mode(cls, v: str) -> str:
        if v not in {"json_object", "prompt"}:
            raise ValueError("CITEMIND_LLM_JSON_MODE must be 'json_object' or 'prompt'")
        return v

    @field_validator("nvidia_base_url")
    @classmethod
    def _base_url(cls, v: str) -> str:
        if not v.startswith("https://") and not v.startswith("http://localhost") and not v.startswith("http://127.0.0.1"):
            raise ValueError("NVIDIA_BASE_URL must be an https URL (or a local self-hosted NIM)")
        return v.rstrip("/")

    @property
    def llm_active(self) -> str:
        """The analysis provider in effect: nvidia, mock or none."""
        if self.llm_provider == "auto":
            return "nvidia" if self.nvidia_api_key else "none"
        return self.llm_provider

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
            "max_llm_requests": self.run_max_llm_requests,
            "max_llm_tokens": self.run_max_llm_tokens,
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
