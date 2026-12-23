# ACS benchmark: protected suite

2026-12-23 · 100 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Passed | Success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| acs | 32/100 | 32.0% | 26.524 s | 32.326 s | 3352 MB |

**acs routing:** pages won by layer: curl_cffi 16, scrapling 14, playwright 9, agent_reach 2, crawl4ai 1. The first layer was not enough on 70 pages; a later layer recovered 22 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
