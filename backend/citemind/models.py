"""Persistent data model.

Every metric CiteMind reports is derived from rows in these tables, so the
raw evidence (responses, citations, mentions, findings) is always kept.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base, Embedding


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class User(TimestampMixin, Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(320), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    projects: Mapped[list[Project]] = relationship(back_populates="owner")


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    owner_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    website_url: Mapped[str] = mapped_column(String(2048))
    business_description: Mapped[str] = mapped_column(Text, default="")
    # Per-project overrides of the default budget/limits.
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # Domains the owner has confirmed they may crawl and audit.
    authorised_domains: Mapped[list[str]] = mapped_column(JSON, default=list)
    owner: Mapped[User | None] = relationship(back_populates="projects")
    websites: Mapped[list[Website]] = relationship(back_populates="project", cascade="all, delete-orphan")
    brands: Mapped[list[Brand]] = relationship(back_populates="project", cascade="all, delete-orphan")


class Website(TimestampMixin, Base):
    __tablename__ = "websites"
    __table_args__ = (UniqueConstraint("project_id", "domain"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    root_url: Mapped[str] = mapped_column(String(2048))
    domain: Mapped[str] = mapped_column(String(255))
    robots_txt: Mapped[str | None] = mapped_column(Text)
    sitemap_urls: Mapped[list[str]] = mapped_column(JSON, default=list)
    ai_bot_access: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    last_crawled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    project: Mapped[Project] = relationship(back_populates="websites")


class Page(TimestampMixin, Base):
    __tablename__ = "pages"
    __table_args__ = (Index("ix_pages_website_url", "website_id", "url"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    website_id: Mapped[int] = mapped_column(ForeignKey("websites.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True)
    url: Mapped[str] = mapped_column(String(2048))
    final_url: Mapped[str] = mapped_column(String(2048))
    status_code: Mapped[int] = mapped_column(Integer)
    depth: Mapped[int] = mapped_column(Integer, default=0)
    content_type: Mapped[str] = mapped_column(String(200), default="")
    title: Mapped[str | None] = mapped_column(Text)
    meta_description: Mapped[str | None] = mapped_column(Text)
    canonical: Mapped[str | None] = mapped_column(String(2048))
    lang: Mapped[str | None] = mapped_column(String(32))
    meta_robots: Mapped[str | None] = mapped_column(String(200))
    headings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    structured_data: Mapped[list[Any]] = mapped_column(JSON, default=list)
    open_graph: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    internal_links: Mapped[list[str]] = mapped_column(JSON, default=list)
    external_links: Mapped[list[str]] = mapped_column(JSON, default=list)
    images_total: Mapped[int] = mapped_column(Integer, default=0)
    images_missing_alt: Mapped[int] = mapped_column(Integer, default=0)
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="")
    content_hash: Mapped[str] = mapped_column(String(64), default="")
    rendered: Mapped[bool] = mapped_column(Boolean, default=False)
    script_count: Mapped[int] = mapped_column(Integer, default=0)
    injection_flags: Mapped[list[str]] = mapped_column(JSON, default=list)
    paragraphs: Mapped[list[str]] = mapped_column(JSON, default=list)
    structured_data_errors: Mapped[list[str]] = mapped_column(JSON, default=list)
    redirects: Mapped[list[str]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class Brand(TimestampMixin, Base):
    __tablename__ = "brands"
    __table_args__ = (UniqueConstraint("project_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    domain: Mapped[str | None] = mapped_column(String(255))
    is_own: Mapped[bool] = mapped_column(Boolean, default=False)
    # user | discovered | ai_response
    source: Mapped[str] = mapped_column(String(32), default="user")
    confirmed: Mapped[bool] = mapped_column(Boolean, default=True)
    description: Mapped[str] = mapped_column(Text, default="")
    entities: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    project: Mapped[Project] = relationship(back_populates="brands")


class BenchmarkPrompt(TimestampMixin, Base):
    __tablename__ = "benchmark_prompts"
    __table_args__ = (UniqueConstraint("project_id", "text"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    text: Mapped[str] = mapped_column(Text)
    # commercial | informational | comparison | local | brand
    intent: Mapped[str] = mapped_column(String(32), index=True)
    topic: Mapped[str] = mapped_column(String(200), default="")
    source: Mapped[str] = mapped_column(String(32), default="generated")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # A stable prompt is part of the fixed benchmark set used for comparisons.
    is_benchmark: Mapped[bool] = mapped_column(Boolean, default=True)


class ProviderConfig(TimestampMixin, Base):
    __tablename__ = "provider_configs"
    __table_args__ = (UniqueConstraint("project_id", "provider"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    settings: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class AgentRun(TimestampMixin, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (Index("ix_agent_runs_status_created", "status", "created_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    # audit (full pipeline) | evaluation (re-measure for an experiment)
    kind: Mapped[str] = mapped_column(String(32), default="audit")
    # queued | running | succeeded | failed | cancelled | budget_exceeded
    status: Mapped[str] = mapped_column(String(32), default="queued")
    plan: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    current_step: Mapped[str | None] = mapped_column(String(64))
    budget: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    usage: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    providers: Mapped[list[str]] = mapped_column(JSON, default=list)
    uses_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    experiment_id: Mapped[int | None] = mapped_column(
        ForeignKey("experiments.id", ondelete="SET NULL", use_alter=True, name="fk_agent_runs_experiment_id"))
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    worker_id: Mapped[str | None] = mapped_column(String(64))
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    steps: Mapped[list[AgentStep]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="AgentStep.position"
    )


class AgentStep(TimestampMixin, Base):
    """One step of a run. ``output`` is the durable checkpoint used to resume."""

    __tablename__ = "agent_steps"
    __table_args__ = (UniqueConstraint("run_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    position: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(64))
    agent: Mapped[str] = mapped_column(String(64))
    depends_on: Mapped[list[str]] = mapped_column(JSON, default=list)
    # pending | running | succeeded | failed | skipped
    status: Mapped[str] = mapped_column(String(32), default="pending")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    output: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    run: Mapped[AgentRun] = relationship(back_populates="steps")


class AgentEvent(TimestampMixin, Base):
    __tablename__ = "agent_events"
    __table_args__ = (Index("ix_agent_events_run_id_id", "run_id", "id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    step: Mapped[str | None] = mapped_column(String(64))
    agent: Mapped[str | None] = mapped_column(String(64))
    # info | warning | error
    level: Mapped[str] = mapped_column(String(16), default="info")
    # status | tool | finding | error | budget
    type: Mapped[str] = mapped_column(String(32), default="status")
    message: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class AIResponse(TimestampMixin, Base):
    __tablename__ = "ai_responses"
    __table_args__ = (Index("ix_ai_responses_run_prompt", "run_id", "prompt_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    prompt_id: Mapped[int] = mapped_column(ForeignKey("benchmark_prompts.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(32), index=True)
    model: Mapped[str] = mapped_column(String(120))
    model_version: Mapped[str | None] = mapped_column(String(120))
    # "api": a developer API with web search. "consumer": a consumer AI search
    # product (no adapter ships for this yet; reserved so the two never mix).
    result_source: Mapped[str] = mapped_column(String(16), default="api")
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    trial_index: Mapped[int] = mapped_column(Integer, default=0)
    text: Mapped[str] = mapped_column(Text, default="")
    raw: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    search_queries: Mapped[list[str]] = mapped_column(JSON, default=list)
    provider_citations: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    from_cache: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
    injection_flags: Mapped[list[str]] = mapped_column(JSON, default=list)


class BrandMention(TimestampMixin, Base):
    __tablename__ = "brand_mentions"
    __table_args__ = (UniqueConstraint("response_id", "brand_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    response_id: Mapped[int] = mapped_column(ForeignKey("ai_responses.id", ondelete="CASCADE"), index=True)
    brand_id: Mapped[int] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"), index=True)
    count: Mapped[int] = mapped_column(Integer, default=0)
    first_position: Mapped[int | None] = mapped_column(Integer)
    list_rank: Mapped[int | None] = mapped_column(Integer)
    recommended: Mapped[bool] = mapped_column(Boolean, default=False)
    contexts: Mapped[list[str]] = mapped_column(JSON, default=list)
    # recommended | conditional | negative_comparison | descriptive
    mention_class: Mapped[str] = mapped_column(String(32), default="descriptive", server_default="descriptive")
    # How the name was resolved (forms, confidence, rejected look-alikes) and
    # the sentences behind the class.
    match: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")


class Citation(TimestampMixin, Base):
    __tablename__ = "citations"
    __table_args__ = (Index("ix_citations_domain", "domain"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    response_id: Mapped[int] = mapped_column(ForeignKey("ai_responses.id", ondelete="CASCADE"), index=True)
    url: Mapped[str] = mapped_column(String(4096))
    normalized_url: Mapped[str] = mapped_column(String(2048), index=True)
    domain: Mapped[str] = mapped_column(String(255))
    title: Mapped[str | None] = mapped_column(Text)
    # provider_annotation | provider_source | text_url
    origin: Mapped[str] = mapped_column(String(32), default="provider_annotation")
    start_index: Mapped[int | None] = mapped_column(Integer)
    end_index: Mapped[int | None] = mapped_column(Integer)
    claim_text: Mapped[str | None] = mapped_column(Text)
    # own | competitor | third_party
    classification: Mapped[str] = mapped_column(String(32), default="third_party")
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id", ondelete="SET NULL"))
    # supported | partial | unsupported | unverifiable | unchecked
    support_status: Mapped[str] = mapped_column(String(32), default="unchecked")
    support_score: Mapped[float | None] = mapped_column(Float)
    support_detail: Mapped[str | None] = mapped_column(Text)
    # verified | unsupported | broken | inaccessible | unchecked (see analysis/verification.py)
    verification_status: Mapped[str] = mapped_column(String(32), default="unchecked", server_default="unchecked")
    http_status: Mapped[int | None] = mapped_column(Integer)
    verification: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")


class AuditFinding(TimestampMixin, Base):
    __tablename__ = "audit_findings"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    page_id: Mapped[int | None] = mapped_column(ForeignKey("pages.id", ondelete="CASCADE"))
    check_id: Mapped[str] = mapped_column(String(64), index=True)
    # critical | high | medium | low | info
    severity: Mapped[str] = mapped_column(String(16))
    category: Mapped[str] = mapped_column(String(32))
    title: Mapped[str] = mapped_column(Text)
    detail: Mapped[str] = mapped_column(Text, default="")
    url: Mapped[str | None] = mapped_column(String(2048))
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class Recommendation(TimestampMixin, Base):
    __tablename__ = "recommendations"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    strategy_key: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(Text)
    rationale: Mapped[str] = mapped_column(Text)
    target_url: Mapped[str | None] = mapped_column(String(2048))
    proposed_change: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    priority: Mapped[float] = mapped_column(Float, default=0.0)
    # proposed | verified | failed_verification | pending_approval | approved
    # | rejected | implemented
    status: Mapped[str] = mapped_column(String(32), default="proposed", index=True)
    verification: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class ApprovalRequest(TimestampMixin, Base):
    __tablename__ = "approval_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    recommendation_id: Mapped[int | None] = mapped_column(ForeignKey("recommendations.id", ondelete="CASCADE"))
    experiment_id: Mapped[int | None] = mapped_column(ForeignKey("experiments.id", ondelete="CASCADE"))
    # apply_recommendation | start_experiment | publish_external
    action: Mapped[str] = mapped_column(String(64))
    summary: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    # pending | approved | rejected
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    decided_by: Mapped[str | None] = mapped_column(String(200))
    decision_note: Mapped[str | None] = mapped_column(Text)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Experiment(TimestampMixin, Base):
    __tablename__ = "experiments"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    hypothesis: Mapped[str] = mapped_column(Text)
    strategy_key: Mapped[str] = mapped_column(String(64), index=True)
    recommendation_ids: Mapped[list[int]] = mapped_column(JSON, default=list)
    target_metric: Mapped[str] = mapped_column(String(64), default="brand_mention_rate")
    baseline_run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    followup_run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    # awaiting_approval | awaiting_implementation | awaiting_evaluation
    # | evaluating | evaluated | abandoned
    status: Mapped[str] = mapped_column(String(32), default="awaiting_approval")
    min_wait_days: Mapped[int] = mapped_column(Integer, default=14)
    implemented_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    evaluated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    result: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class MetricSnapshot(TimestampMixin, Base):
    __tablename__ = "metric_snapshots"
    __table_args__ = (Index("ix_metric_snapshots_project_metric", "project_id", "metric", "created_at"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    metric: Mapped[str] = mapped_column(String(64))
    provider: Mapped[str | None] = mapped_column(String(32))
    brand_id: Mapped[int | None] = mapped_column(ForeignKey("brands.id", ondelete="CASCADE"))
    value: Mapped[float | None] = mapped_column(Float)
    numerator: Mapped[float | None] = mapped_column(Float)
    denominator: Mapped[float | None] = mapped_column(Float)
    ci_low: Mapped[float | None] = mapped_column(Float)
    ci_high: Mapped[float | None] = mapped_column(Float)
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)


class MemoryRecord(TimestampMixin, Base):
    __tablename__ = "memory_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    # observation | experiment_outcome | failed_approach | strategy_note
    kind: Mapped[str] = mapped_column(String(32), index=True)
    strategy_key: Mapped[str | None] = mapped_column(String(64), index=True)
    content: Mapped[str] = mapped_column(Text)
    data: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"))
    experiment_id: Mapped[int | None] = mapped_column(ForeignKey("experiments.id", ondelete="SET NULL"))
    embedding: Mapped[list[float] | None] = mapped_column(Embedding())


class StrategyStat(Base):
    """Evidence tally per optimisation strategy (Beta-Binomial posterior)."""

    __tablename__ = "strategy_stats"
    __table_args__ = (UniqueConstraint("project_id", "strategy_key"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    strategy_key: Mapped[str] = mapped_column(String(64))
    successes: Mapped[int] = mapped_column(Integer, default=0)
    failures: Mapped[int] = mapped_column(Integer, default=0)
    inconclusive: Mapped[int] = mapped_column(Integer, default=0)
    evidence_is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class UsageRecord(TimestampMixin, Base):
    __tablename__ = "usage_records"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120))
    request_type: Mapped[str] = mapped_column(String(32), default="search_answer")
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    search_calls: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Float)
    cached: Mapped[bool] = mapped_column(Boolean, default=False)


class RequestCache(TimestampMixin, Base):
    __tablename__ = "request_cache"
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120))
    response: Mapped[dict[str, Any]] = mapped_column(JSON)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class LLMCall(TimestampMixin, Base):
    """One request to the analysis model (or a cache hit), for usage,
    latency and cost tracking. Prompts and outputs are not stored here."""
    __tablename__ = "llm_calls"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    run_id: Mapped[int | None] = mapped_column(ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True)
    task: Mapped[str] = mapped_column(String(48))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120))
    status: Mapped[str] = mapped_column(String(24))  # ok | cached | error
    attempts: Mapped[int] = mapped_column(Integer, default=1)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer)
    completion_tokens: Mapped[int | None] = mapped_column(Integer)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
    finish_reason: Mapped[str | None] = mapped_column(String(32))
    cache_key: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(Text)
    notes: Mapped[list[str]] = mapped_column(JSON, default=list)


class Analysis(TimestampMixin, Base):
    """Model analysis of observed evidence. Always labelled as model output:
    it is never counted as observed AI search data."""
    __tablename__ = "analyses"
    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"), index=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(48))
    provider: Mapped[str] = mapped_column(String(32))
    model: Mapped[str] = mapped_column(String(120))
    is_mock: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(24))  # ok | needs_review | failed | skipped
    content: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    checks: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    error: Mapped[str | None] = mapped_column(Text)
    cached: Mapped[bool] = mapped_column(Boolean, default=False)
