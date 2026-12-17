from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

INTENTS = ("commercial", "informational", "comparison", "local", "brand")


class CompetitorIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    domain: str | None = Field(default=None, max_length=255)
    # Other names the competitor goes by (abbreviations, former names).
    aliases: list[str] = Field(default_factory=list, max_length=20)


class ProviderLimitsIn(BaseModel):
    """Per-provider limits for one run. They can only tighten the server's
    configured limits (see providers/budgets.py)."""
    max_requests_per_run: int | None = Field(default=None, ge=0, le=2000)
    max_tokens_per_run: int | None = Field(default=None, ge=0, le=10_000_000)
    max_search_calls_per_run: int | None = Field(default=None, ge=0, le=5000)


class BudgetIn(BaseModel):
    max_ai_requests: int | None = Field(default=None, ge=1, le=2000)
    max_cost_usd: float | None = Field(default=None, ge=0, le=500)
    max_seconds: int | None = Field(default=None, ge=30, le=86_400)
    max_retries: int | None = Field(default=None, ge=0, le=5)
    crawl_max_pages: int | None = Field(default=None, ge=1, le=500)
    crawl_max_depth: int | None = Field(default=None, ge=0, le=6)
    trials_per_prompt: int | None = Field(default=None, ge=1, le=10)
    max_prompts: int | None = Field(default=None, ge=1, le=100)
    provider_limits: dict[str, ProviderLimitsIn] | None = None

    def as_dict(self) -> dict:
        d = {k: v for k, v in self.model_dump().items() if v is not None}
        if "provider_limits" in d:
            d["provider_limits"] = {p: {k: v for k, v in lim.items() if v is not None}
                                    for p, lim in d["provider_limits"].items()}
        return d


class ProjectCreate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    website_url: str = Field(min_length=4, max_length=2048)
    business_description: str = Field(default="", max_length=5000)
    brand_name: str | None = Field(default=None, max_length=200)
    aliases: list[str] = Field(default_factory=list, max_length=20)
    category: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    competitors: list[CompetitorIn] = Field(default_factory=list, max_length=20)
    # The person must confirm they own or are authorised to crawl the site.
    confirm_authorised: bool = False
    budget: BudgetIn | None = None
    start_audit: bool = False


class MonitoringIn(BaseModel):
    """Scheduled monitoring runs (executed by the worker process only)."""
    enabled: bool = False
    interval_hours: int = Field(default=168, ge=6, le=24 * 90)
    max_runs: int | None = Field(default=None, ge=1, le=500)


class ProjectUpdate(BaseModel):
    name: str | None = Field(default=None, max_length=200)
    business_description: str | None = Field(default=None, max_length=5000)
    brand_name: str | None = Field(default=None, max_length=200)
    aliases: list[str] | None = Field(default=None, max_length=20)
    category: str | None = Field(default=None, max_length=200)
    location: str | None = Field(default=None, max_length=200)
    competitors: list[CompetitorIn] | None = Field(default=None, max_length=20)
    confirm_authorised: bool | None = None
    budget: BudgetIn | None = None
    monitoring: MonitoringIn | None = None


class RunCreate(BaseModel):
    kind: Literal["audit", "monitor"] = "audit"
    providers: list[str] | None = Field(default=None, max_length=6)
    budget: BudgetIn | None = None


class PromptCreate(BaseModel):
    text: str = Field(min_length=5, max_length=500)
    intent: Literal["commercial", "informational", "comparison", "local", "brand"]
    topic: str = Field(default="", max_length=200)
    is_benchmark: bool = True


class PromptUpdate(BaseModel):
    is_active: bool | None = None
    is_benchmark: bool | None = None
    intent: Literal["commercial", "informational", "comparison", "local", "brand"] | None = None


class OfferingsUpdate(BaseModel):
    """The services or products the user confirms during onboarding.
    ``confirmed`` replaces the confirmed list (custom names allowed);
    ``rejected`` lists proposals that are not offerings."""
    confirmed: list[str] = Field(default_factory=list, max_length=30)
    rejected: list[str] = Field(default_factory=list, max_length=60)
    # Retire the generated benchmark questions so the next audit writes new
    # ones from this list. Comparisons with earlier runs then start afresh.
    refresh_questions: bool = False


class BrandUpdate(BaseModel):
    confirmed: bool | None = None
    name: str | None = Field(default=None, max_length=200)
    aliases: list[str] | None = Field(default=None, max_length=20)
    domain: str | None = Field(default=None, max_length=255)

    @field_validator("domain")
    @classmethod
    def _domain(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
        return v or None


class Decision(BaseModel):
    decision: Literal["approve", "reject"]
    note: str | None = Field(default=None, max_length=2000)
    decided_by: str | None = Field(default=None, max_length=200)


class ImplementedIn(BaseModel):
    note: str | None = Field(default=None, max_length=2000)


class EvaluateIn(BaseModel):
    # Evaluating before the discovery wait is allowed but recorded and
    # reported as a caveat.
    allow_early: bool = False
    providers: list[str] | None = Field(default=None, max_length=6)


class MemorySearch(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    kinds: list[str] | None = None
    limit: int = Field(default=8, ge=1, le=50)
