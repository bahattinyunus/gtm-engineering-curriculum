"""Stateful cyclic workflow engine mirroring LangGraph's StateGraph execution model."""

from __future__ import annotations

from typing import Protocol, Sequence

from .guardrails import DeterministicGuardrails
from .judge import LLMAsAJudge, RuleAndGroundingJudge
from .retriever import HybridRetriever
from .schemas import (
    AgentState,
    CompanyProfile,
    GuardrailViolation,
    JudgeVerdict,
    OutreachDraft,
    ResearchDocument,
)


class ProfileExtractor(Protocol):
    """Protocol for synthesizing a CompanyProfile from retrieved documents."""

    def extract(
        self,
        company_name: str,
        domain: str,
        docs: Sequence[ResearchDocument],
    ) -> CompanyProfile: ...


class DraftSynthesizer(Protocol):
    """Protocol for generating or revising an OutreachDraft."""

    def synthesize(
        self,
        state: AgentState,
        violations: Sequence[GuardrailViolation],
        previous_verdict: JudgeVerdict | None,
    ) -> OutreachDraft: ...


class DeterministicProfileExtractor:
    """Offline rule-based extractor that builds a strictly cited CompanyProfile."""

    KNOWN_TECH: tuple[str, ...] = (
        "Snowflake",
        "Salesforce",
        "HubSpot",
        "Marketo",
        "Python",
        "dbt",
        "Kafka",
        "FastAPI",
        "PostgreSQL",
        "Rust",
        "Redis",
        "Stripe",
    )

    def extract(
        self,
        company_name: str,
        domain: str,
        docs: Sequence[ResearchDocument],
    ) -> CompanyProfile:
        if not docs:
            raise ValueError(f"Cannot build CompanyProfile for '{company_name}' with zero retrieved documents.")

        industry = "B2B SaaS"
        initiatives: list[str] = []
        tech_stack: list[str] = []
        hiring_signals: list[str] = []
        pain_points: list[str] = []

        for doc in docs:
            if "industry" in doc.metadata and isinstance(doc.metadata["industry"], str):
                industry = doc.metadata["industry"]

            combined = f"{doc.title} {doc.content}"
            for tech in self.KNOWN_TECH:
                if tech.lower() in combined.lower() and tech not in tech_stack:
                    tech_stack.append(tech)

            if doc.source_type == "job_posting":
                hiring_signals.append(doc.title)
            elif doc.source_type in ("annual_report", "news", "tech_blog"):
                initiatives.append(doc.title)

            lower_content = doc.content.lower()
            if "duplicate" in lower_content or "hygiene" in lower_content:
                pain_points.append("CRM duplicate records and data hygiene")
            if "latency" in lower_content or "24 hours" in lower_content:
                pain_points.append("Lead-routing and PQL detection latency")
            if "manual" in lower_content:
                pain_points.append("Manual SDR account research overhead")

        # Deduplicate preserving order
        pain_points = list(dict.fromkeys(pain_points))

        return CompanyProfile(
            company_name=company_name,
            domain=domain,
            industry=industry,
            key_initiatives=initiatives,
            tech_stack=tech_stack,
            hiring_signals=hiring_signals,
            pain_points=pain_points,
            cited_doc_ids=[doc.doc_id for doc in docs],
        )


class DeterministicSynthesizer:
    """Offline synthesizer supporting an optional flawed first draft to exercise self-revision."""

    def __init__(self, *, simulate_initial_flaws: bool = False) -> None:
        self.simulate_initial_flaws = simulate_initial_flaws

    def synthesize(
        self,
        state: AgentState,
        violations: Sequence[GuardrailViolation],
        previous_verdict: JudgeVerdict | None,
    ) -> OutreachDraft:
        assert state.profile is not None, "CompanyProfile must be extracted before synthesis."
        profile = state.profile
        first_name = state.recipient_name.split()[0]
        revision_num = state.attempt + 1

        if self.simulate_initial_flaws and revision_num == 1:
            return OutreachDraft(
                recipient_name=state.recipient_name,
                recipient_role=state.recipient_role,
                company_name=profile.company_name,
                subject="Revolutionary synergy to 10x your revenue!!!",
                body=(
                    "Hi {{FirstName}}, just checking in! We have a game-changer platform "
                    "with guaranteed ROI. Let's circle back ASAP!!!"
                ),
                citations=[],
                revision_number=revision_num,
            )

        tech_snippet = ", ".join(profile.tech_stack[:3]) if profile.tech_stack else "your CRM stack"
        hiring_snippet = (
            profile.hiring_signals[0]
            if profile.hiring_signals
            else f"{profile.company_name}'s revenue systems"
        )
        pain_snippet = (
            profile.pain_points[0].lower()
            if profile.pain_points
            else "outbound account research bottlenecks"
        )
        initiative_snippet = (
            profile.key_initiatives[0]
            if profile.key_initiatives
            else f"{profile.company_name}'s GTM expansion"
        )

        subject = f"{profile.company_name}: automating RevOps research across {tech_snippet}"
        if len(subject) > 75:
            subject = f"{profile.company_name}: grounded RevOps automation"

        body = (
            f"Hi {first_name},\n\n"
            f"I noticed {profile.company_name} is hiring for {hiring_snippet} while advancing "
            f"{initiative_snippet}. Teams running {tech_snippet} often hit {pain_snippet} "
            f"when scaling enterprise outbound.\n\n"
            f"We help RevOps leaders replace manual account research with citation-backed enrichment "
            f"pipelines that sync directly into existing CRM workflows without introducing duplicate records.\n\n"
            f"Open to a 15-minute walkthrough next week to compare notes on your {profile.company_name} roadmap?\n\n"
            f"Best,\nGTM Engineering Team"
        )

        return OutreachDraft(
            recipient_name=state.recipient_name,
            recipient_role=state.recipient_role,
            company_name=profile.company_name,
            subject=subject,
            body=body,
            citations=list(profile.cited_doc_ids[:2]),
            revision_number=revision_num,
        )


class AutonomousResearchWorkflow:
    """Cyclic StateGraph-style execution engine with guardrails, judge, and HITL escalation."""

    def __init__(
        self,
        *,
        retriever: HybridRetriever,
        extractor: ProfileExtractor | None = None,
        synthesizer: DraftSynthesizer | None = None,
        guardrails: DeterministicGuardrails | None = None,
        judge: LLMAsAJudge | None = None,
    ) -> None:
        self.retriever = retriever
        self.extractor = extractor or DeterministicProfileExtractor()
        self.synthesizer = synthesizer or DeterministicSynthesizer()
        self.guardrails = guardrails or DeterministicGuardrails()
        self.judge = judge or RuleAndGroundingJudge()

    def _node_research(self, state: AgentState) -> AgentState:
        state.trace.append("research")
        docs = self.retriever.retrieve(state.query, company=state.company_name, top_k=4)
        state.retrieved_docs = docs
        return state

    def _node_extract_profile(self, state: AgentState) -> AgentState:
        state.trace.append("extract_profile")
        if not state.retrieved_docs:
            state.status = "escalated_hitl"
            state.escalation_reason = f"No research documents found for company '{state.company_name}'."
            return state
        state.profile = self.extractor.extract(
            company_name=state.company_name,
            domain=state.domain,
            docs=state.retrieved_docs,
        )
        return state

    def _node_synthesize_message(self, state: AgentState) -> AgentState:
        state.trace.append("synthesize_message")
        draft = self.synthesizer.synthesize(
            state=state,
            violations=state.guardrail_violations,
            previous_verdict=state.judge_verdict,
        )
        state.attempt += 1
        state.current_draft = draft
        state.draft_history.append(draft)
        return state

    def _node_deterministic_guardrails(self, state: AgentState) -> AgentState:
        state.trace.append("deterministic_guardrails")
        assert state.current_draft is not None
        state.guardrail_violations = self.guardrails.evaluate(
            draft=state.current_draft,
            retrieved_docs=state.retrieved_docs,
        )
        return state

    def _node_llm_judge(self, state: AgentState) -> AgentState:
        state.trace.append("llm_judge")
        assert state.current_draft is not None and state.profile is not None
        state.judge_verdict = self.judge.evaluate(
            draft=state.current_draft,
            profile=state.profile,
            docs=state.retrieved_docs,
            violations=state.guardrail_violations,
        )
        return state

    def _route_after_judge(self, state: AgentState) -> str:
        has_blocking = self.guardrails.has_blocking_violations(state.guardrail_violations)
        if state.judge_verdict is not None and state.judge_verdict.approved and not has_blocking:
            return "approve"
        if state.attempt >= state.max_attempts:
            return "escalate_hitl"
        return "revise_loop"

    def run(self, initial_state: AgentState) -> AgentState:
        """Execute the cyclic state graph until approved or escalated to HITL."""
        state = initial_state.model_copy(deep=True)
        state = self._node_research(state)
        state = self._node_extract_profile(state)
        if state.status == "escalated_hitl":
            state.trace.append("escalate_hitl")
            return state

        while True:
            state = self._node_synthesize_message(state)
            state = self._node_deterministic_guardrails(state)
            state = self._node_llm_judge(state)

            decision = self._route_after_judge(state)
            if decision == "approve":
                state.status = "approved"
                state.trace.append("approve")
                return state
            if decision == "escalate_hitl":
                state.status = "escalated_hitl"
                state.trace.append("escalate_hitl")
                reasons = [v.rule_id for v in state.guardrail_violations if v.severity == "error"]
                verdict_note = state.judge_verdict.feedback if state.judge_verdict else "No verdict"
                state.escalation_reason = (
                    f"Max attempts ({state.max_attempts}) exceeded. "
                    f"Blocking rules={reasons or ['JUDGE_REJECTED']}. {verdict_note}"
                )
                return state

            state.status = "needs_revision"
            state.trace.append("revise_loop")
