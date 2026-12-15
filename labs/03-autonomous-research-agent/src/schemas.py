"""Strict Pydantic v2 schemas for the Autonomous Research Agent workflow."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


SourceType = Literal["annual_report", "job_posting", "tech_blog", "news", "case_study"]
ViolationSeverity = Literal["error", "warning"]
WorkflowStatus = Literal["in_progress", "approved", "needs_revision", "escalated_hitl"]


class ResearchDocument(BaseModel):
    """A traceable piece of company intelligence retrieved from the corpus."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str = Field(..., min_length=3, description="Unique citation identifier")
    company: str = Field(..., min_length=1)
    source_type: SourceType
    title: str = Field(..., min_length=3)
    content: str = Field(..., min_length=10)
    published_at: str = Field(..., description="ISO date string (YYYY-MM-DD)")
    url: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class CompanyProfile(BaseModel):
    """Structured account intelligence synthesized strictly from retrieved documents."""

    model_config = ConfigDict(extra="forbid")

    company_name: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=3)
    industry: str = Field(..., min_length=2)
    key_initiatives: list[str] = Field(default_factory=list)
    tech_stack: list[str] = Field(default_factory=list)
    hiring_signals: list[str] = Field(default_factory=list)
    pain_points: list[str] = Field(default_factory=list)
    cited_doc_ids: list[str] = Field(..., min_length=1)

    @field_validator("domain")
    @classmethod
    def validate_domain(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if "." not in cleaned or " " in cleaned:
            raise ValueError("domain must be a valid hostname (e.g., acme.io)")
        return cleaned


class OutreachDraft(BaseModel):
    """A candidate outbound message linked to its supporting evidence citations."""

    model_config = ConfigDict(extra="forbid")

    recipient_name: str = Field(..., min_length=1)
    recipient_role: str = Field(..., min_length=2)
    company_name: str = Field(..., min_length=1)
    subject: str = Field(..., min_length=3)
    body: str = Field(..., min_length=10)
    citations: list[str] = Field(default_factory=list)
    revision_number: int = Field(default=1, ge=1)


class GuardrailViolation(BaseModel):
    """A single deterministic policy or grounding violation."""

    model_config = ConfigDict(extra="forbid")

    rule_id: str = Field(..., min_length=2)
    severity: ViolationSeverity
    message: str = Field(..., min_length=5)
    matched_text: str | None = None


class JudgeVerdict(BaseModel):
    """Evaluation output produced by an LLM-as-a-Judge or deterministic judge."""

    model_config = ConfigDict(extra="forbid")

    approved: bool
    grounding_score: float = Field(..., ge=0.0, le=1.0)
    relevance_score: float = Field(..., ge=0.0, le=1.0)
    tone_score: float = Field(..., ge=0.0, le=1.0)
    conciseness_score: float = Field(..., ge=0.0, le=1.0)
    overall_score: float = Field(..., ge=0.0, le=1.0)
    feedback: str = Field(..., min_length=3)
    revision_instructions: list[str] = Field(default_factory=list)


class AgentState(BaseModel):
    """Mutable state carried across nodes in the cyclic research workflow."""

    model_config = ConfigDict(extra="forbid")

    company_name: str = Field(..., min_length=1)
    domain: str = Field(..., min_length=3)
    recipient_name: str = Field(..., min_length=1)
    recipient_role: str = Field(..., min_length=2)
    query: str = Field(..., min_length=2)

    retrieved_docs: list[ResearchDocument] = Field(default_factory=list)
    profile: CompanyProfile | None = None
    current_draft: OutreachDraft | None = None
    draft_history: list[OutreachDraft] = Field(default_factory=list)
    guardrail_violations: list[GuardrailViolation] = Field(default_factory=list)
    judge_verdict: JudgeVerdict | None = None

    attempt: int = Field(default=0, ge=0)
    max_attempts: int = Field(default=3, ge=1, le=10)
    status: WorkflowStatus = "in_progress"
    trace: list[str] = Field(default_factory=list)
    escalation_reason: str | None = None
