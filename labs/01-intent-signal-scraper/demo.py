"""Standalone CLI demo for Lab 1: Intent Signal Scraper & CDC Pipeline.

Run with:
    python demo.py
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.cdc import ContentHashStore
from src.extractor import IntentExtractor, StaticHtmlFetcher
from src.models import TargetCompany
from src.pipeline import IntentSignalPipeline
from src.publisher import InMemoryStreamPublisher

SAMPLE_PAGES: dict[str, str] = {
    "https://careers.acmecloud.io": """
    <html>
      <head>
        <title>AcmeCloud Careers</title>
        <script src="https://cdn.segment.com/analytics.js/v1/acme/analytics.min.js"></script>
      </head>
      <body>
        <h1>Join AcmeCloud</h1>
        <div class="job-card">
          <h3 class="job-title">Senior RevOps & GTM Engineer</h3>
          <span class="department">Revenue Operations</span>
          <span class="location">Remote (EU/US)</span>
          <p>Lead our Salesforce to HubSpot migration and build automated enrichment pipelines.</p>
          <a href="/jobs/revops-gtm">Apply</a>
        </div>
        <div class="job-card">
          <h3 class="job-title">Staff Data Engineer</h3>
          <span class="department">Data Platform</span>
          <span class="location">Berlin</span>
          <p>Own Snowflake warehouse architecture and SOC2 compliance data governance.</p>
          <a href="/jobs/staff-data-eng">Apply</a>
        </div>
      </body>
    </html>
    """,
    "https://careers.novafin.com": """
    <html>
      <head>
        <title>NovaFin Careers</title>
        <script src="https://js.hs-scripts.com/123456.js"></script>
      </head>
      <body>
        <h1>NovaFin Open Roles</h1>
        <article class="role">
          <h2>Platform Engineer (Kubernetes)</h2>
          <p>Scale our Kubernetes clusters for enterprise security and ISO27001 readiness.</p>
          <a href="/roles/k8s-platform">Details</a>
        </article>
      </body>
    </html>
    """,
    "https://careers.localbakery.example": """
    <html>
      <body>
        <h1>Local Bakery Careers</h1>
        <div class="job-card">
          <h3>Head Barista</h3>
          <p>Craft espresso drinks and manage morning pastry inventory.</p>
        </div>
      </body>
    </html>
    """,
}

UPDATED_NOVAFIN_PAGE = """
<html>
  <head>
    <title>NovaFin Careers</title>
    <script src="https://js.hs-scripts.com/123456.js"></script>
  </head>
  <body>
    <h1>NovaFin Open Roles</h1>
    <article class="role">
      <h2>Platform Engineer (Kubernetes)</h2>
      <p>Scale our Kubernetes clusters for enterprise security and ISO27001 readiness.</p>
      <a href="/roles/k8s-platform">Details</a>
    </article>
    <article class="role">
      <h2>Head of Revenue Operations (RevOps)</h2>
      <p>Architect Salesforce CRM workflows and lead SOC2 audit automation.</p>
      <a href="/roles/head-revops">Details</a>
    </article>
  </body>
</html>
"""


async def main() -> None:
    targets = [
        TargetCompany(
            company_id="comp_acme",
            name="AcmeCloud",
            domain="acmecloud.io",
            careers_url="https://careers.acmecloud.io",
            industry="B2B SaaS",
        ),
        TargetCompany(
            company_id="comp_novafin",
            name="NovaFin",
            domain="novafin.com",
            careers_url="https://careers.novafin.com",
            industry="Fintech",
        ),
        TargetCompany(
            company_id="comp_bakery",
            name="Local Bakery",
            domain="localbakery.example",
            careers_url="https://careers.localbakery.example",
            industry="Food & Beverage",
        ),
    ]

    fetcher = StaticHtmlFetcher(SAMPLE_PAGES)
    hash_store = ContentHashStore()
    extractor = IntentExtractor(min_score_threshold=15.0)
    publisher = InMemoryStreamPublisher()
    pipeline = IntentSignalPipeline(
        fetcher=fetcher,
        hash_store=hash_store,
        extractor=extractor,
        publisher=publisher,
        max_concurrency=3,
    )

    print("=== RUN 1: Initial Crawl (Cold CDC Store) ===")
    t1 = await pipeline.run(targets)
    print(
        f"Targets={t1.total_targets} | Fetched={t1.fetched} | Emitted={t1.events_emitted} | "
        f"Unchanged={t1.unchanged_skipped} | BelowThreshold={t1.below_threshold_skipped} | "
        f"Duration={t1.duration_ms}ms"
    )
    for ev in t1.emitted_events:
        print(
            f"  [SIGNAL] {ev.company_name} ({ev.domain}) | score={ev.decayed_score} "
            f"| severity={ev.severity.value.upper()} | keywords={ev.matched_keywords} "
            f"| idempotency={ev.idempotency_key[:12]}..."
        )

    print("\n=== RUN 2: Re-Crawl Without Changes (CDC Deduplication) ===")
    t2 = await pipeline.run(targets)
    print(
        f"Targets={t2.total_targets} | Fetched={t2.fetched} | Emitted={t2.events_emitted} | "
        f"Unchanged={t2.unchanged_skipped} | Duration={t2.duration_ms}ms"
    )

    print("\n=== RUN 3: NovaFin Publishes New RevOps + SOC2 Role (CDC Delta) ===")
    fetcher.set_page("https://careers.novafin.com", UPDATED_NOVAFIN_PAGE)
    t3 = await pipeline.run(targets)
    print(
        f"Targets={t3.total_targets} | Fetched={t3.fetched} | Emitted={t3.events_emitted} | "
        f"Unchanged={t3.unchanged_skipped} | Duration={t3.duration_ms}ms"
    )
    for ev in t3.emitted_events:
        print(
            f"  [DELTA SIGNAL] {ev.company_name} | score={ev.decayed_score} "
            f"| severity={ev.severity.value.upper()} | jobs={len(ev.job_postings)} "
            f"| keywords={ev.matched_keywords}"
        )


if __name__ == "__main__":
    asyncio.run(main())
