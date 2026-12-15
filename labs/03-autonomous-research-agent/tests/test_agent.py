"""Comprehensive offline pytest suite for Lab 03: Autonomous Research Agent."""

from __future__ import annotations

import json

import httpx
import pytest
from pydantic import ValidationError

from src.graph import AutonomousResearchWorkflow, DeterministicSynthesizer
from src.guardrails import DeterministicGuardrails
from src.judge import OpenAICompatibleJudge, RuleAndGroundingJudge
from src.retriever import HybridRetriever, SAMPLE_CORPUS
from src.schemas import (
    AgentState,
    CompanyProfile,
    OutreachDraft,
    ResearchDocument,
)


class UnfixableSynthesizer:
    """Always produces a spammy, ungrounded draft to test HITL escalation."""

    def synthesize(self, state, violations, previous_verdict) -> OutreachDraft:
        return OutreachDraft(
            recipient_name=state.recipient_name,
            recipient_role=state.recipient_role,
            company_name=state.company_name,
            subject="Revolutionary synergy guaranteed ROI!",
            body="Hi {{FirstName}}, just checking in for a game-changer demo.",
            citations=["DOC-NON-EXISTENT"],
            revision_number=state.attempt + 1,
        )


def test_hybrid_retriever_filters_and_ranks_with_citations() -> None:
    retriever = HybridRetriever(SAMPLE_CORPUS)

    results = retriever.search(
        "Snowflake Salesforce RevOps hiring",
        company="Acme Cloud",
        source_types=["job_posting", "annual_report"],
        required_keywords=["snowflake"],
        top_k=3,
    )
    assert len(results) == 2
    top_doc, top_score = results[0]
    assert top_doc.company == "Acme Cloud"
    assert top_doc.doc_id in {"DOC-ACME-JOB-REVOPS", "DOC-ACME-AR-2025"}
    assert top_score > 0.0

    # Ensure FinPulse docs are excluded when filtering for Acme Cloud
    assert all(doc.company == "Acme Cloud" for doc, _ in results)


def test_strict_pydantic_schemas_reject_invalid_inputs() -> None:
    with pytest.raises(ValidationError):
        CompanyProfile(
            company_name="Acme Cloud",
            domain="not_a_valid_domain",
            industry="Cloud",
            cited_doc_ids=["DOC-ACME-AR-2025"],
        )

    with pytest.raises(ValidationError):
        CompanyProfile(
            company_name="Acme Cloud",
            domain="acme.io",
            industry="Cloud",
            cited_doc_ids=[],  # min_length=1 required
        )

    with pytest.raises(ValidationError):
        ResearchDocument(
            doc_id="DOC-1",
            company="Acme",
            source_type="invalid_source",  # type: ignore[arg-type]
            title="Title",
            content="Long enough content here.",
            published_at="2026-01-01",
            unexpected_extra_field="boom",  # type: ignore[call-arg]
        )


def test_guardrails_catch_spam_placeholders_length_and_bad_citations() -> None:
    guardrails = DeterministicGuardrails(max_subject_chars=50, min_body_words=20, max_body_words=100)
    docs = [d for d in SAMPLE_CORPUS if d.company == "Acme Cloud"]

    bad_draft = OutreachDraft(
        recipient_name="Selin Kaya",
        recipient_role="VP RevOps",
        company_name="Acme Cloud",
        subject="Revolutionary synergy and game-changer platform with guaranteed ROI for everyone today",
        body="Hi {{FirstName}}, just checking in! Act now for [INSERT OFFER].",
        citations=["DOC-FAKE-999"],
    )

    violations = guardrails.evaluate(bad_draft, docs)
    rule_ids = {v.rule_id for v in violations}

    assert "BANNED_BUZZWORD" in rule_ids
    assert "TEMPLATE_PLACEHOLDER" in rule_ids
    assert "SUBJECT_TOO_LONG" in rule_ids
    assert "BODY_TOO_SHORT" in rule_ids
    assert "MISSING_RECIPIENT_PERSONALIZATION" in rule_ids
    assert "MISSING_COMPANY_PERSONALIZATION" in rule_ids
    assert "HALLUCINATED_CITATION" in rule_ids
    assert guardrails.has_blocking_violations(violations) is True


def test_rule_and_grounding_judge_distinguishes_good_vs_bad_draft() -> None:
    docs = [d for d in SAMPLE_CORPUS if d.company == "Acme Cloud"]
    profile = CompanyProfile(
        company_name="Acme Cloud",
        domain="acmecloud.example",
        industry="Cloud Infrastructure",
        key_initiatives=["Consolidate regional CRM instances into Snowflake and Salesforce"],
        tech_stack=["Snowflake", "Salesforce", "HubSpot", "Python"],
        hiring_signals=["Senior GTM Systems Engineer (RevOps & Data Pipelines)"],
        pain_points=["CRM duplicate records and data hygiene"],
        cited_doc_ids=[d.doc_id for d in docs],
    )
    guardrails = DeterministicGuardrails()
    judge = RuleAndGroundingJudge()

    good_draft = OutreachDraft(
        recipient_name="Selin Kaya",
        recipient_role="VP of Revenue Operations",
        company_name="Acme Cloud",
        subject="Acme Cloud: automating Snowflake and Salesforce RevOps research",
        body=(
            "Hi Selin,\n\n"
            "I saw Acme Cloud is hiring a Senior GTM Systems Engineer to automate account enrichment "
            "across Snowflake, Salesforce, and HubSpot while eliminating duplicate CRM records for your EMEA pods.\n\n"
            "Our research pipeline replaces manual SDR spreadsheet work with citation-backed account briefs "
            "that sync cleanly into Salesforce.\n\n"
            "Would a quick 15-minute review next Tuesday be useful?\n\nBest,\nGTM Team"
        ),
        citations=["DOC-ACME-AR-2025", "DOC-ACME-JOB-REVOPS"],
    )

    violations = guardrails.evaluate(good_draft, docs)
    assert violations == []

    verdict = judge.evaluate(good_draft, profile, docs, violations)
    assert verdict.approved is True
    assert verdict.grounding_score >= 0.70
    assert verdict.overall_score >= 0.78
    assert verdict.revision_instructions == []


def test_workflow_revises_initial_flawed_draft_and_approves() -> None:
    retriever = HybridRetriever(SAMPLE_CORPUS)
    workflow = AutonomousResearchWorkflow(
        retriever=retriever,
        synthesizer=DeterministicSynthesizer(simulate_initial_flaws=True),
    )

    state = AgentState(
        company_name="Acme Cloud",
        domain="acmecloud.example",
        recipient_name="Selin Kaya",
        recipient_role="VP of Revenue Operations",
        query="Snowflake Salesforce RevOps automation",
        max_attempts=3,
    )
    final_state = workflow.run(state)

    assert final_state.status == "approved"
    assert final_state.attempt == 2
    assert len(final_state.draft_history) == 2
    assert "revise_loop" in final_state.trace
    assert final_state.trace[-1] == "approve"
    assert final_state.guardrail_violations == []
    assert final_state.judge_verdict is not None
    assert final_state.judge_verdict.approved is True
    assert final_state.current_draft is not None
    assert len(final_state.current_draft.citations) >= 1


def test_workflow_escalates_to_hitl_when_max_attempts_exceeded() -> None:
    retriever = HybridRetriever(SAMPLE_CORPUS)
    workflow = AutonomousResearchWorkflow(
        retriever=retriever,
        synthesizer=UnfixableSynthesizer(),
    )

    state = AgentState(
        company_name="Acme Cloud",
        domain="acmecloud.example",
        recipient_name="Selin Kaya",
        recipient_role="VP of Revenue Operations",
        query="Snowflake Salesforce RevOps automation",
        max_attempts=2,
    )
    final_state = workflow.run(state)

    assert final_state.status == "escalated_hitl"
    assert final_state.attempt == 2
    assert final_state.trace[-1] == "escalate_hitl"
    assert final_state.escalation_reason is not None
    assert "Max attempts (2) exceeded" in final_state.escalation_reason


def test_openai_compatible_judge_adapter_with_mock_transport() -> None:
    expected_verdict = {
        "approved": True,
        "grounding_score": 0.92,
        "relevance_score": 0.88,
        "tone_score": 0.95,
        "conciseness_score": 0.90,
        "overall_score": 0.91,
        "feedback": "Strong evidence grounding and executive tone.",
        "revision_instructions": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/chat/completions")
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps(expected_verdict)}}]},
        )

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        judge = OpenAICompatibleJudge(
            base_url="https://mock.llm.local/v1",
            api_key="test-key",
            client=client,
        )
        docs = [SAMPLE_CORPUS[0]]
        profile = CompanyProfile(
            company_name="Acme Cloud",
            domain="acmecloud.example",
            industry="Cloud",
            cited_doc_ids=[docs[0].doc_id],
        )
        draft = OutreachDraft(
            recipient_name="Selin Kaya",
            recipient_role="VP RevOps",
            company_name="Acme Cloud",
            subject="Acme Cloud CRM consolidation",
            body="Hi Selin, regarding Acme Cloud's Snowflake and Salesforce consolidation in EMEA...",
            citations=[docs[0].doc_id],
        )
        verdict = judge.evaluate(draft, profile, docs, [])
        assert verdict.approved is True
        assert verdict.overall_score == pytest.approx(0.91)
