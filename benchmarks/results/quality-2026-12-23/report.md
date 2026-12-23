# ACS benchmark: quality suite

2026-12-23 · 100 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Coverage (≥10 %) | Coverage (≥50 %) | Recall | F1 | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|---|---|
| scrapling | 83.0% | 69.0% | 0.660 | 0.660 | 8.058 s | 31.898 s | 4807 MB |
| acs | 75.0% | 63.0% | 0.617 | 0.617 | 1.29 s | 30.727 s | 2066 MB |
| firecrawl | 72.0% | 60.0% | 0.581 | 0.584 | 6.796 s | 32.725 s | 88 MB |
| crawl4ai | 73.0% | 59.0% | 0.578 | 0.580 | 2.374 s | 7.083 s | 2050 MB |
| playwright | 68.0% | 57.0% | 0.555 | 0.556 | 3.581 s | 7.654 s | 1390 MB |
| curl_cffi | 70.0% | 55.0% | 0.540 | 0.541 | 0.783 s | 4.549 s | 82 MB |
| trafilatura | 63.0% | 51.0% | 0.500 | 0.501 | 0.591 s | 2.284 s | 97 MB |
| httpx | 63.0% | 51.0% | 0.500 | 0.501 | 0.796 s | 2.723 s | 92 MB |

**The clean markdown each tool hands an agent** (only tools that produce it):

| Engine | Recall | F1 | Pages where the nav/footer snippet leaked in | Median words |
|---|---|---|---|---|
| acs | 0.496 | 0.510 | 3.0% | 450 |
| firecrawl | 0.565 | 0.568 | 6.0% | 655 |
| crawl4ai | 0.568 | 0.567 | 35.0% | 1794 |
| trafilatura | 0.412 | 0.425 | 4.0% | 169 |

**acs routing:** pages won by layer: curl_cffi 64, playwright 12, pdfplumber 1, agent_reach 1, patchright 1. The first layer was not enough on 26 pages; a later layer recovered 13 of them.
Second pass with domain memory: p50 1.407 s, p95 30.661 s.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
