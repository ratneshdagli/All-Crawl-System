# ACS benchmark: protected suite

2026-12-26 · 100 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Passed | Success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| acs | 68/100 | 68.0% | 19.167 s | 90.71 s | 4009 MB |

**acs routing:** pages won by layer: own_engine 27, scrapling 26, curl_cffi 14, camoufox 3, crawl4ai 3, playwright 2, agent_reach 2. The first layer was not enough on 71 pages; a later layer recovered 60 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.

