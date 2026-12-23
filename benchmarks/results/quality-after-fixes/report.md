# ACS benchmark: quality suite

2026-12-23 · 100 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Coverage (≥10 %) | Coverage (≥50 %) | Recall | F1 | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|---|---|
| acs | 79.0% | 66.0% | 0.634 | 0.635 | 1.316 s | 30.119 s | 2643 MB |

**The clean markdown each tool hands an agent** (only tools that produce it):

| Engine | Recall | F1 | Pages where the nav/footer snippet leaked in | Median words |
|---|---|---|---|---|
| acs | 0.525 | 0.537 | 4.0% | 445 |

**acs routing:** pages won by layer: curl_cffi 67, playwright 9, scrapling 4, pdfplumber 1, agent_reach 1. The first layer was not enough on 25 pages; a later layer recovered 13 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
