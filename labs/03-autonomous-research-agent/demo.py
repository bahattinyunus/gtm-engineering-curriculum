"""Standalone CLI demo for Lab 03: Autonomous Research Agent with Guardrails & Judge."""

from __future__ import annotations

from src.graph import (
    AutonomousResearchWorkflow,
    DeterministicSynthesizer,
)
from src.retriever import HybridRetriever, SAMPLE_CORPUS
from src.schemas import AgentState, OutreachDraft


class AlwaysFlawedSynthesizer:
    """Deliberately broken synthesizer to demonstrate max-retry HITL escalation."""

    def synthesize(self, state, violations, previous_verdict) -> OutreachDraft:
        return OutreachDraft(
            recipient_name=state.recipient_name,
            recipient_role=state.recipient_role,
            company_name=state.company_name,
            subject="Act now for revolutionary synergy!",
            body="Hi {{FirstName}}, guaranteed ROI awaits. Just checking in!",
            citations=[],
            revision_number=state.attempt + 1,
        )


def main() -> None:
    retriever = HybridRetriever(SAMPLE_CORPUS)

    print("=== Scenario 1: Self-Correcting Research -> Guardrails -> Judge -> Approved ===")
    workflow = AutonomousResearchWorkflow(
        retriever=retriever,
        synthesizer=DeterministicSynthesizer(simulate_initial_flaws=True),
    )
    initial_state = AgentState(
        company_name="Acme Cloud",
        domain="acmecloud.example",
        recipient_name="Selin Kaya",
        recipient_role="VP of Revenue Operations",
        query="Snowflake Salesforce RevOps automation hiring PQL",
        max_attempts=3,
    )
    result = workflow.run(initial_state)

    print(f"Final Status   : {result.status}")
    print(f"Attempts       : {result.attempt}")
    print(f"Execution Trace: {' -> '.join(result.trace)}")
    print(f"Citations Used : {result.current_draft.citations if result.current_draft else []}")
    if result.judge_verdict:
        v = result.judge_verdict
        print(
            f"Judge Scores   : overall={v.overall_score:.2f} "
            f"(grounding={v.grounding_score:.2f}, relevance={v.relevance_score:.2f}, "
            f"tone={v.tone_score:.2f}, conciseness={v.conciseness_score:.2f})"
        )
    if result.current_draft:
        print("\n--- Approved Subject ---")
        print(result.current_draft.subject)
        print("\n--- Approved Body ---")
        print(result.current_draft.body)

    print("\n=== Scenario 2: Max Retries Exceeded -> Human-in-the-Loop (HITL) Escalation ===")
    hitl_workflow = AutonomousResearchWorkflow(
        retriever=retriever,
        synthesizer=AlwaysFlawedSynthesizer(),
    )
    hitl_result = hitl_workflow.run(initial_state.model_copy(update={"max_attempts": 2}))
    print(f"Final Status     : {hitl_result.status}")
    print(f"Attempts         : {hitl_result.attempt}")
    print(f"Execution Trace  : {' -> '.join(hitl_result.trace)}")
    print(f"Escalation Reason: {hitl_result.escalation_reason}")


if __name__ == "__main__":
    main()
