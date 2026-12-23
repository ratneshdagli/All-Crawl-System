# ACS benchmark: protected suite

2026-12-23 · 100 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Passed | Success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| acs | 26/100 | 26.0% | 30.161 s | 35.401 s | 3181 MB |

**acs routing:** pages won by layer: curl_cffi 17, scrapling 7, playwright 6, agent_reach 2, crawl4ai 1, patchright 1. The first layer was not enough on 69 pages; a later layer recovered 14 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
