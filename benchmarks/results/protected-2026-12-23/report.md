# ACS benchmark: protected suite

2026-12-23 · 100 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Passed | Success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| scrapling | 38/100 | 38.0% | 7.358 s | 17.459 s | 5832 MB |
| acs | 30/100 | 30.0% | 25.01 s | 30.697 s | 2804 MB |
| curl_cffi | 29/100 | 29.0% | 0.363 s | 3.396 s | 103 MB |
| crawl4ai | 26/100 | 26.0% | 1.234 s | 7.484 s | 1622 MB |
| firecrawl | 23/100 | 23.0% | 6.117 s | 39.1 s | 105 MB |
| playwright | 18/100 | 18.0% | 2.608 s | 8.508 s | 1394 MB |

**acs routing:** pages won by layer: curl_cffi 18, playwright 14, scrapling 5, agent_reach 2, patchright 2, crawl4ai 1. The first layer was not enough on 68 pages; a later layer recovered 19 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
