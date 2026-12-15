"""Hybrid BM25 + keyword/metadata retriever over company intelligence documents."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Iterable, Sequence

from .schemas import ResearchDocument, SourceType


TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9\-\+\.#]*")


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokenizer preserving technical terms like 'ci-cd' or 'c++'."""
    return TOKEN_RE.findall(text.lower())


class HybridRetriever:
    """Combines Okapi BM25 lexical scoring with metadata and keyword filtering."""

    def __init__(
        self,
        documents: Sequence[ResearchDocument],
        k1: float = 1.5,
        b: float = 0.75,
    ) -> None:
        self._documents: list[ResearchDocument] = list(documents)
        self._k1 = k1
        self._b = b
        self._doc_tokens: list[list[str]] = [
            tokenize(f"{doc.title} {doc.content} {' '.join(str(v) for v in doc.metadata.values())}")
            for doc in self._documents
        ]
        self._doc_term_freqs: list[Counter[str]] = [Counter(tokens) for tokens in self._doc_tokens]
        self._doc_lengths: list[int] = [len(tokens) for tokens in self._doc_tokens]
        self._avg_doc_length: float = (
            sum(self._doc_lengths) / len(self._doc_lengths) if self._doc_lengths else 1.0
        )
        self._doc_freq: Counter[str] = Counter()
        for tf in self._doc_term_freqs:
            for term in tf:
                self._doc_freq[term] += 1

    @property
    def documents(self) -> list[ResearchDocument]:
        return list(self._documents)

    def _bm25_score(self, query_terms: list[str], doc_index: int) -> float:
        n_docs = len(self._documents)
        if n_docs == 0 or not query_terms:
            return 0.0

        tf_map = self._doc_term_freqs[doc_index]
        doc_len = self._doc_lengths[doc_index]
        score = 0.0
        for term in query_terms:
            tf = tf_map.get(term, 0)
            if tf == 0:
                continue
            df = self._doc_freq.get(term, 0)
            idf = math.log(1.0 + (n_docs - df + 0.5) / (df + 0.5))
            denom = tf + self._k1 * (1.0 - self._b + self._b * (doc_len / self._avg_doc_length))
            score += idf * ((tf * (self._k1 + 1.0)) / denom)
        return score

    def search(
        self,
        query: str,
        *,
        company: str | None = None,
        source_types: Iterable[SourceType] | None = None,
        required_keywords: Iterable[str] | None = None,
        top_k: int = 5,
    ) -> list[tuple[ResearchDocument, float]]:
        """Retrieve ranked (document, score) pairs matching metadata and lexical criteria."""
        query_terms = tokenize(query)
        allowed_sources = set(source_types) if source_types is not None else None
        req_kw = [kw.lower().strip() for kw in (required_keywords or []) if kw.strip()]
        company_norm = company.strip().lower() if company else None

        scored: list[tuple[ResearchDocument, float]] = []
        for idx, doc in enumerate(self._documents):
            if company_norm and doc.company.strip().lower() != company_norm:
                continue
            if allowed_sources is not None and doc.source_type not in allowed_sources:
                continue

            haystack = f"{doc.title} {doc.content}".lower()
            if req_kw and not all(kw in haystack for kw in req_kw):
                continue

            bm25 = self._bm25_score(query_terms, idx)
            # Small metadata/title boost for exact keyword hits in title
            title_terms = set(tokenize(doc.title))
            title_hits = sum(1 for t in query_terms if t in title_terms)
            hybrid_score = bm25 + (0.25 * title_hits)
            scored.append((doc, round(hybrid_score, 4)))

        scored.sort(key=lambda item: (-item[1], item[0].doc_id))
        return scored[:top_k]

    def retrieve(
        self,
        query: str,
        *,
        company: str | None = None,
        source_types: Iterable[SourceType] | None = None,
        required_keywords: Iterable[str] | None = None,
        top_k: int = 5,
    ) -> list[ResearchDocument]:
        """Convenience wrapper returning only the ranked ResearchDocument objects."""
        return [
            doc
            for doc, _ in self.search(
                query,
                company=company,
                source_types=source_types,
                required_keywords=required_keywords,
                top_k=top_k,
            )
        ]


SAMPLE_CORPUS: list[ResearchDocument] = [
    ResearchDocument(
        doc_id="DOC-ACME-AR-2025",
        company="Acme Cloud",
        source_type="annual_report",
        title="Acme Cloud FY2025 Annual Report - Enterprise Expansion",
        content=(
            "Acme Cloud expanded enterprise ARR by 42% YoY while committing to consolidate "
            "three regional CRM instances into a unified Snowflake and Salesforce data spine. "
            "Management highlighted slow lead-routing latency and duplicate account records as "
            "primary operational bottlenecks for the EMEA outbound sales team."
        ),
        published_at="2025-11-15",
        url="https://acmecloud.example/investors/fy2025",
        metadata={"industry": "Cloud Infrastructure", "region": "EMEA"},
    ),
    ResearchDocument(
        doc_id="DOC-ACME-JOB-REVOPS",
        company="Acme Cloud",
        source_type="job_posting",
        title="Senior GTM Systems Engineer (RevOps & Data Pipelines)",
        content=(
            "We are hiring a Senior GTM Systems Engineer to automate account enrichment using "
            "Python, dbt, Snowflake, and HubSpot webhooks. You will replace manual spreadsheet "
            "research for 35 SDRs and enforce strict CRM data hygiene across Salesforce and Marketo."
        ),
        published_at="2026-01-20",
        url="https://acmecloud.example/careers/gtm-systems-engineer",
        metadata={"department": "RevOps", "tech_stack": "Python, dbt, Snowflake, Salesforce, HubSpot"},
    ),
    ResearchDocument(
        doc_id="DOC-ACME-BLOG-EVENT",
        company="Acme Cloud",
        source_type="tech_blog",
        title="Migrating Telemetry Pipelines to Event-Driven Microservices",
        content=(
            "Our platform engineering team migrated batch nightly ETL jobs to Kafka and FastAPI "
            "event consumers, reducing product-qualified lead (PQL) detection time from 24 hours "
            "to under 90 seconds."
        ),
        published_at="2026-02-04",
        url="https://acmecloud.example/blog/event-driven-pql",
        metadata={"tech_stack": "Kafka, FastAPI, Python"},
    ),
    ResearchDocument(
        doc_id="DOC-ACME-NEWS-SERIESC",
        company="Acme Cloud",
        source_type="news",
        title="Acme Cloud Raises $65M Series C to Scale European Enterprise GTM",
        content=(
            "Acme Cloud announced a $65M Series C round to double its London and Berlin enterprise "
            "sales pods and invest in automated outbound research infrastructure."
        ),
        published_at="2026-02-18",
        url="https://technews.example/acme-cloud-series-c",
        metadata={"funding_stage": "Series C"},
    ),
    ResearchDocument(
        doc_id="DOC-FINP-BLOG-KYC",
        company="FinPulse",
        source_type="tech_blog",
        title="Scaling Real-Time Fraud Scoring on Postgres and Rust",
        content=(
            "FinPulse processes 18,000 payment events per second using Rust services backed by "
            "PostgreSQL and Redis, cutting false-positive KYC holds by 31%."
        ),
        published_at="2026-01-12",
        url="https://finpulse.example/blog/fraud-scoring",
        metadata={"industry": "FinTech", "tech_stack": "Rust, PostgreSQL, Redis"},
    ),
    ResearchDocument(
        doc_id="DOC-FINP-JOB-SDR",
        company="FinPulse",
        source_type="job_posting",
        title="Head of Revenue Operations",
        content=(
            "FinPulse is seeking a Head of Revenue Operations to unify HubSpot, Stripe billing "
            "events, and outbound sequencing for mid-market financial institutions."
        ),
        published_at="2026-02-10",
        url="https://finpulse.example/careers/head-of-revops",
        metadata={"department": "RevOps", "tech_stack": "HubSpot, Stripe"},
    ),
]
