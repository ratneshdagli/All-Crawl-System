# ACS benchmark: quality suite

2026-12-23 · 100 URLs (seed 11) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Coverage (≥10 %) | Coverage (≥50 %) | Recall | F1 | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|---|---|
| acs | 71.0% | 51.0% | 0.523 | 0.517 | 1.61 s | 30.479 s | 2547 MB |
| scrapling | 72.0% | 51.0% | 0.525 | 0.522 | 7.696 s | 35.616 s | 5119 MB |

**The clean markdown each tool hands an agent** (only tools that produce it):

| Engine | Recall | F1 | Pages where the nav/footer snippet leaked in | Median words |
|---|---|---|---|---|
| acs | 0.443 | 0.448 | 4.0% | 426 |

**acs routing:** pages won by layer: curl_cffi 65, playwright 6, scrapling 6, pdfplumber 1, patchright 1, crawl4ai 1. The first layer was not enough on 25 pages; a later layer recovered 14 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
