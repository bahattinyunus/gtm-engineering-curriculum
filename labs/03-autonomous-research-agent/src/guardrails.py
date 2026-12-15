"""Deterministic guardrail engine for outbound GTM message safety and grounding."""

from __future__ import annotations

import re
from typing import Sequence

from .retriever import tokenize
from .schemas import GuardrailViolation, OutreachDraft, ResearchDocument


DEFAULT_BANNED_PHRASES: tuple[str, ...] = (
    "synergy",
    "revolutionary",
    "game-changer",
    "game changer",
    "guaranteed roi",
    "10x your revenue",
    "act now",
    "disruptive",
    "just checking in",
    "circle back",
    "free money",
    "no-brainer",
)

PLACEHOLDER_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\{\{[^}]+\}\}"),
    re.compile(r"\[INSERT[^\]]*\]", re.IGNORECASE),
    re.compile(r"<[A-Z][A-Z0-9_]{2,}>"),
    re.compile(r"\{(?:first_name|last_name|company|company_name|role)\}", re.IGNORECASE),
)

STOPWORDS: frozenset[str] = frozenset(
    {
        "the",
        "and",
        "for",
        "that",
        "with",
        "your",
        "from",
        "this",
        "have",
        "will",
        "are",
        "was",
        "were",
        "into",
        "our",
        "about",
        "team",
        "company",
        "hello",
        "best",
        "regards",
        "thanks",
    }
)


class DeterministicGuardrails:
    """Fast, zero-LLM policy checker run before any LLM-as-a-Judge call."""

    def __init__(
        self,
        *,
        banned_phrases: Sequence[str] = DEFAULT_BANNED_PHRASES,
        max_subject_chars: int = 85,
        min_body_words: int = 25,
        max_body_words: int = 160,
        require_citations: bool = True,
    ) -> None:
        self.banned_phrases = tuple(p.lower() for p in banned_phrases)
        self.max_subject_chars = max_subject_chars
        self.min_body_words = min_body_words
        self.max_body_words = max_body_words
        self.require_citations = require_citations

    def evaluate(
        self,
        draft: OutreachDraft,
        retrieved_docs: Sequence[ResearchDocument],
    ) -> list[GuardrailViolation]:
        violations: list[GuardrailViolation] = []
        full_text = f"{draft.subject}\n{draft.body}"
        full_lower = full_text.lower()

        # 1. Banned spam / buzzword triggers
        for phrase in self.banned_phrases:
            if phrase in full_lower:
                violations.append(
                    GuardrailViolation(
                        rule_id="BANNED_BUZZWORD",
                        severity="error",
                        message=f"Draft contains banned spam/buzzword phrase: '{phrase}'.",
                        matched_text=phrase,
                    )
                )

        # 2. Forbidden template placeholders
        for pattern in PLACEHOLDER_PATTERNS:
            for match in pattern.finditer(full_text):
                violations.append(
                    GuardrailViolation(
                        rule_id="TEMPLATE_PLACEHOLDER",
                        severity="error",
                        message=f"Unresolved template placeholder leaked into draft: '{match.group(0)}'.",
                        matched_text=match.group(0),
                    )
                )

        # 3. Subject character limit
        if len(draft.subject.strip()) > self.max_subject_chars:
            violations.append(
                GuardrailViolation(
                    rule_id="SUBJECT_TOO_LONG",
                    severity="error",
                    message=(
                        f"Subject length ({len(draft.subject.strip())} chars) exceeds "
                        f"limit of {self.max_subject_chars} chars."
                    ),
                    matched_text=draft.subject[:40],
                )
            )

        # 4. Body word count limits
        body_words = draft.body.split()
        if len(body_words) < self.min_body_words:
            violations.append(
                GuardrailViolation(
                    rule_id="BODY_TOO_SHORT",
                    severity="error",
                    message=(
                        f"Body word count ({len(body_words)}) is below minimum "
                        f"of {self.min_body_words} words."
                    ),
                )
            )
        elif len(body_words) > self.max_body_words:
            violations.append(
                GuardrailViolation(
                    rule_id="BODY_TOO_LONG",
                    severity="error",
                    message=(
                        f"Body word count ({len(body_words)}) exceeds maximum "
                        f"of {self.max_body_words} words."
                    ),
                )
            )

        # 5. Personalization specificity (recipient + company)
        first_name = draft.recipient_name.strip().split()[0].lower()
        if first_name not in draft.body.lower():
            violations.append(
                GuardrailViolation(
                    rule_id="MISSING_RECIPIENT_PERSONALIZATION",
                    severity="error",
                    message=f"Body does not address recipient '{draft.recipient_name}'.",
                )
            )
        if draft.company_name.strip().lower() not in full_lower:
            violations.append(
                GuardrailViolation(
                    rule_id="MISSING_COMPANY_PERSONALIZATION",
                    severity="error",
                    message=f"Draft does not reference target company '{draft.company_name}'.",
                )
            )

        # 6. Citation grounding
        valid_doc_map = {doc.doc_id: doc for doc in retrieved_docs}
        if self.require_citations:
            if not draft.citations:
                violations.append(
                    GuardrailViolation(
                        rule_id="MISSING_CITATIONS",
                        severity="error",
                        message="Draft must cite at least one retrieved ResearchDocument doc_id.",
                    )
                )
            else:
                invalid_ids = [cid for cid in draft.citations if cid not in valid_doc_map]
                if invalid_ids:
                    violations.append(
                        GuardrailViolation(
                            rule_id="HALLUCINATED_CITATION",
                            severity="error",
                            message=f"Draft cites unknown doc_id(s): {', '.join(invalid_ids)}.",
                            matched_text=", ".join(invalid_ids),
                        )
                    )
                else:
                    # Verify lexical evidence overlap with cited documents
                    cited_tokens: set[str] = set()
                    for cid in draft.citations:
                        doc = valid_doc_map[cid]
                        cited_tokens.update(
                            t
                            for t in tokenize(f"{doc.title} {doc.content}")
                            if len(t) >= 4 and t not in STOPWORDS
                        )
                    body_tokens = {
                        t for t in tokenize(draft.body) if len(t) >= 4 and t not in STOPWORDS
                    }
                    overlap = body_tokens & cited_tokens
                    if len(overlap) < 2:
                        violations.append(
                            GuardrailViolation(
                                rule_id="UNGROUNDED_CLAIMS",
                                severity="error",
                                message=(
                                    "Draft body lacks concrete factual overlap with cited "
                                    "research documents."
                                ),
                            )
                        )

        return violations

    @staticmethod
    def has_blocking_violations(violations: Sequence[GuardrailViolation]) -> bool:
        return any(v.severity == "error" for v in violations)
