"""Standalone CLI demo for Lab 2: Waterfall Enrichment Engine.

Run with:
    python demo.py
"""

from __future__ import annotations

import asyncio
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from src.engine import WaterfallEnrichmentEngine
from src.models import LeadInput
from src.providers import (
    Tier1DirectoryProvider,
    Tier2PatternProvider,
    Tier3DataBrokerProvider,
    Tier4PremiumProvider,
)


async def main() -> None:
    engine = WaterfallEnrichmentEngine(
        providers=[
            # Intentionally unsorted to show engine sorts by ascending unit cost
            Tier4PremiumProvider(),
            Tier2PatternProvider(),
            Tier1DirectoryProvider(),
            Tier3DataBrokerProvider(),
        ],
        confidence_threshold=0.80,
        max_budget_per_lead_usd=0.10,
    )

    leads = [
        LeadInput(
            lead_id="L-001",
            first_name="Ada",
            last_name="Lovelace",
            company_name="Acme Inc.",
            company_domain="https://www.Acme.io/about",
        ),
        LeadInput(
            lead_id="L-002",
            first_name="Grace",
            last_name="Hopper",
            company_name="NovaFin LLC",
            company_domain="novafin.com",
        ),
        LeadInput(
            lead_id="L-003",
            first_name="Alan",
            last_name="Turing",
            company_name="CloudScale",
            company_domain="https://cloudscale.dev/careers",
        ),
        LeadInput(
            lead_id="L-004",
            first_name="Linus",
            last_name="Torvalds",
            company_name="KernelCorp",
            company_domain="kernelcorp.io",
        ),
        LeadInput(
            lead_id="L-005",
            first_name="Satoshi",
            last_name="Nakamoto",
            company_name="StealthLabs",
            company_domain="stealthlabs.xyz",
        ),
        # Duplicate of L-001 to demonstrate $0 TTL cache hit
        LeadInput(
            lead_id="L-006",
            first_name="Ada",
            last_name="Lovelace",
            company_name="Acme Corporation",
            company_domain="acme.io",
        ),
    ]

    print("=== Waterfall Enrichment Batch Demo ===")
    # Process sequentially first for L-001..L-005 so L-006 reliably hits cache
    telemetry = await engine.enrich_batch(leads, max_concurrency=1)

    for res in telemetry.results:
        source = "CACHE" if res.cache_hit else (res.winning_provider or "UNMATCHED")
        print(
            f"  [{res.lead_id}] {res.full_name:<18} | domain={res.canonical_domain:<16} "
            f"| email={str(res.email):<32} | source={source:<18} "
            f"| cost=${res.total_cost_usd:.4f} | steps={len(res.trace)}"
        )

    print("\n=== Cost & Telemetry Summary ===")
    print(f"Total Leads:               {telemetry.total_leads}")
    print(f"Enriched Leads:            {telemetry.enriched_count}")
    print(f"Cache Hits:                {telemetry.cache_hits}")
    print(f"Provider Wins:             {telemetry.provider_wins}")
    print(f"Waterfall Total Cost:      ${telemetry.total_cost_usd:.4f}")
    print(f"Single-Provider Baseline:  ${telemetry.baseline_single_provider_cost_usd:.4f}")
    print(f"Net Savings:               ${telemetry.savings_usd:.4f} ({telemetry.savings_pct:.1f}%)")


if __name__ == "__main__":
    asyncio.run(main())
