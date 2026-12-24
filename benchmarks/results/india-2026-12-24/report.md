# ACS benchmark: india suite

2026-12-24 · 48 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Passed | Success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| acs | 44/48 | 91.7% | 1.41 s | 20.702 s | 2123 MB |
| scrapling | 44/48 | 91.7% | 8.476 s | 13.863 s | 4299 MB |
| curl_cffi | 39/48 | 81.2% | 0.198 s | 1.169 s | 63 MB |
| crawl4ai | 38/48 | 79.2% | 2.443 s | 8.778 s | 2107 MB |
| playwright | 26/48 | 54.2% | 2.737 s | 4.438 s | 948 MB |

**acs routing:** pages won by layer: curl_cffi 40, scrapling 6, playwright 1. The first layer was not enough on 12 pages; a later layer recovered 11 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
