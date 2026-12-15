"""LLM-as-a-Judge evaluation interface with offline deterministic and live HTTP adapters."""

from __future__ import annotations

import json
import os
from abc import ABC, abstractmethod
from typing import Sequence

import httpx

from .guardrails import STOPWORDS
from .retriever import tokenize
from .schemas import CompanyProfile, GuardrailViolation, JudgeVerdict, OutreachDraft, ResearchDocument


class LLMAsAJudge(ABC):
    """Abstract evaluator scoring an OutreachDraft against grounded evidence."""

    @abstractmethod
    def evaluate(
        self,
        draft: OutreachDraft,
        profile: CompanyProfile,
        docs: Sequence[ResearchDocument],
        violations: Sequence[GuardrailViolation],
    ) -> JudgeVerdict:
        """Return a structured JudgeVerdict with scores and revision instructions."""


class RuleAndGroundingJudge(LLMAsAJudge):
    """Deterministic offline judge scoring grounding, relevance, tone, and conciseness."""

    def __init__(
        self,
        *,
        approval_threshold: float = 0.78,
        min_grounding_score: float = 0.70,
    ) -> None:
        self.approval_threshold = approval_threshold
        self.min_grounding_score = min_grounding_score

    def evaluate(
        self,
        draft: OutreachDraft,
        profile: CompanyProfile,
        docs: Sequence[ResearchDocument],
        violations: Sequence[GuardrailViolation],
    ) -> JudgeVerdict:
        doc_map = {doc.doc_id: doc for doc in docs}
        body_tokens = {t for t in tokenize(draft.body) if len(t) >= 4 and t not in STOPWORDS}
        revision_instructions: list[str] = []

        # 1. Grounding score (0.0 - 1.0)
        valid_citations = [cid for cid in draft.citations if cid in doc_map]
        if not draft.citations:
            grounding_score = 0.0
            revision_instructions.append("Attach at least one valid doc_id citation from retrieved research.")
        else:
            citation_validity = len(valid_citations) / len(draft.citations)
            evidence_tokens: set[str] = set()
            for cid in valid_citations:
                doc = doc_map[cid]
                evidence_tokens.update(
                    t for t in tokenize(f"{doc.title} {doc.content}") if len(t) >= 4 and t not in STOPWORDS
                )
            overlap_count = len(body_tokens & evidence_tokens)
            lexical_grounding = min(1.0, overlap_count / 6.0)
            grounding_score = round((0.45 * citation_validity) + (0.55 * lexical_grounding), 3)
            if grounding_score < self.min_grounding_score:
                revision_instructions.append(
                    "Ground the message in specific facts (e.g., tech stack, hiring signal, or initiative) from cited documents."
                )

        # 2. Relevance score (0.0 - 1.0)
        full_lower = f"{draft.subject} {draft.body}".lower()
        profile_signals = (
            profile.key_initiatives
            + profile.tech_stack
            + profile.hiring_signals
            + profile.pain_points
        )
        matched_signals = 0
        for signal in profile_signals:
            sig_tokens = [t for t in tokenize(signal) if len(t) >= 4 and t not in STOPWORDS]
            if any(t in full_lower for t in sig_tokens):
                matched_signals += 1

        if profile_signals:
            relevance_score = round(min(1.0, 0.35 + (matched_signals / max(2, min(4, len(profile_signals)))) * 0.65), 3)
        else:
            relevance_score = 0.65

        if relevance_score < 0.75:
            revision_instructions.append(
                "Reference concrete account signals from CompanyProfile (tech stack, hiring, or pain points)."
            )

        # 3. Tone score (0.0 - 1.0)
        tone_score = 1.0
        exclamation_count = draft.body.count("!") + draft.subject.count("!")
        if exclamation_count > 1:
            tone_score -= min(0.35, 0.15 * (exclamation_count - 1))
            revision_instructions.append("Reduce exclamation marks to maintain an executive, consultative tone.")

        all_caps_words = [w for w in draft.body.split() if len(w) >= 4 and w.isupper() and w.isalpha()]
        if len(all_caps_words) > 2:
            tone_score -= 0.20
            revision_instructions.append("Avoid ALL-CAPS shouting words.")

        error_violations = [v for v in violations if v.severity == "error"]
        if error_violations:
            tone_score -= min(0.60, 0.25 * len(error_violations))
            for v in error_violations:
                revision_instructions.append(f"Fix guardrail violation [{v.rule_id}]: {v.message}")

        tone_score = round(max(0.0, tone_score), 3)

        # 4. Conciseness score (0.0 - 1.0)
        word_count = len(draft.body.split())
        if 45 <= word_count <= 130 and len(draft.subject.strip()) <= 75:
            conciseness_score = 1.0
        elif 25 <= word_count <= 160 and len(draft.subject.strip()) <= 85:
            conciseness_score = 0.8
        else:
            conciseness_score = 0.4
            revision_instructions.append(
                f"Keep body concise (45-130 words, currently {word_count}) and subject under 75 characters."
            )

        overall_score = round(
            (0.35 * grounding_score)
            + (0.30 * relevance_score)
            + (0.20 * tone_score)
            + (0.15 * conciseness_score),
            3,
        )

        approved = (
            len(error_violations) == 0
            and overall_score >= self.approval_threshold
            and grounding_score >= self.min_grounding_score
        )

        if approved:
            feedback = (
                f"Approved (score={overall_score:.2f}): well-grounded in {len(valid_citations)} "
                f"citation(s), tailored to {profile.company_name}, and compliant with all guardrails."
            )
            revision_instructions = []
        else:
            feedback = (
                f"Rejected (score={overall_score:.2f}, violations={len(error_violations)}): "
                f"requires revision before outreach."
            )

        return JudgeVerdict(
            approved=approved,
            grounding_score=grounding_score,
            relevance_score=relevance_score,
            tone_score=tone_score,
            conciseness_score=conciseness_score,
            overall_score=overall_score,
            feedback=feedback,
            revision_instructions=revision_instructions,
        )


class OpenAICompatibleJudge(LLMAsAJudge):
    """Production adapter calling an OpenAI/Anthropic-compatible chat completions endpoint via httpx."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str = "gpt-4o-mini",
        timeout_seconds: float = 20.0,
        client: httpx.Client | None = None,
    ) -> None:
        self.base_url = (base_url or os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")).rstrip("/")
        self.api_key = api_key or os.getenv("OPENAI_API_KEY", "")
        self.model = model
        self.timeout_seconds = timeout_seconds
        self._client = client

    def evaluate(
        self,
        draft: OutreachDraft,
        profile: CompanyProfile,
        docs: Sequence[ResearchDocument],
        violations: Sequence[GuardrailViolation],
    ) -> JudgeVerdict:
        if not self.api_key and self._client is None:
            raise RuntimeError("OPENAI_API_KEY must be set to use OpenAICompatibleJudge.")

        prompt_payload = {
            "draft": draft.model_dump(),
            "profile": profile.model_dump(),
            "retrieved_doc_ids": [d.doc_id for d in docs],
            "guardrail_violations": [v.model_dump() for v in violations],
        }
        request_body = {
            "model": self.model,
            "temperature": 0.0,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "You are a strict GTM Outreach QA Judge. Return JSON matching JudgeVerdict: "
                        "approved, grounding_score, relevance_score, tone_score, conciseness_score, "
                        "overall_score, feedback, revision_instructions."
                    ),
                },
                {"role": "user", "content": json.dumps(prompt_payload)},
            ],
        }

        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

        if self._client is not None:
            response = self._client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=request_body,
                timeout=self.timeout_seconds,
            )
        else:
            with httpx.Client(timeout=self.timeout_seconds) as client:
                response = client.post(
                    f"{self.base_url}/chat/completions",
                    headers=headers,
                    json=request_body,
                )

        response.raise_for_status()
        data = response.json()
        raw_content = data["choices"][0]["message"]["content"]
        verdict_data = json.loads(raw_content)
        return JudgeVerdict.model_validate(verdict_data)
