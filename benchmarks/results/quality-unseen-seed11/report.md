# ACS benchmark: quality suite

2026-12-23 · 100 URLs (seed 11) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Coverage (≥10 %) | Coverage (≥50 %) | Recall | F1 | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|---|---|
| acs | 77.0% | 57.0% | 0.572 | 0.567 | 2.156 s | 30.246 s | 2558 MB |
| acs_full | 77.0% | 57.0% | 0.572 | 0.567 | 2.156 s | 30.246 s | 2558 MB |
| scrapling | 73.0% | 52.0% | 0.534 | 0.528 | 9.027 s | 29.379 s | 5214 MB |

**The clean markdown each tool hands an agent** (only tools that produce it):

| Engine | Recall | F1 | Pages where the nav/footer snippet leaked in | Median words |
|---|---|---|---|---|
| acs | 0.499 | 0.503 | 5.0% | 686 |
| acs_full | 0.559 | 0.555 | 33.0% | 1931 |

**acs routing:** pages won by layer: curl_cffi 67, playwright 8, scrapling 6, patchright 2, pdfplumber 1, crawl4ai 1. The first layer was not enough on 32 pages; a later layer recovered 23 of them.

**acs_full routing:** pages won by layer: curl_cffi 67, playwright 8, scrapling 6, patchright 2, pdfplumber 1, crawl4ai 1. The first layer was not enough on 32 pages; a later layer recovered 23 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
