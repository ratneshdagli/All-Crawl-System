# ACS benchmark: lexbench suite

2026-12-23 · 100 URLs (seed 11) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Task success | Request success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| crawl4ai | 45.0% (45/100) | 88.0% | 1.849 s | 24.141 s | 1427 MB |
| scrapling | 39.0% (39/100) | 89.0% | 7.302 s | 59.996 s | 4974 MB |
| firecrawl | 39.0% (39/100) | 92.0% | 5.623 s | 32.825 s | 304 MB |
| curl_cffi | 28.0% (28/100) | 90.0% | 0.637 s | 21.084 s | 332 MB |
| acs | 24.0% (24/100) | 95.0% | 1.046 s | 21.7 s | 2788 MB |

**Task success by category**

| Category | crawl4ai | scrapling | firecrawl | curl_cffi | acs |
|---|---|---|---|---|---|
| Dynamic websites | 4/6 | 3/6 | 4/6 | 2/6 | 3/6 |
| article | 16/16 | 10/16 | 13/16 | 9/16 | 9/16 |
| developer_portal | 5/5 | 5/5 | 5/5 | 5/5 | 3/5 |
| dynamic_content | 5/14 | 4/14 | 4/14 | 0/14 | 0/14 |
| ecommerce_category | 1/1 | 1/1 | 1/1 | 1/1 | 0/1 |
| encyclopedia | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| global_homepage | 0/10 | 0/10 | 0/10 | 0/10 | 0/10 |
| image | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 |
| lightmount_render_documentation | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| popular_site | 0/7 | 0/7 | 0/7 | 0/7 | 0/7 |
| public_institution | 1/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| risk_control | 7/28 | 11/28 | 6/28 | 6/28 | 5/28 |
| technical_documentation | 2/4 | 1/4 | 2/4 | 1/4 | 0/4 |
| video | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 |

**acs routing:** pages won by layer: curl_cffi 71, playwright 9, scrapling 7, agent_reach 5, patchright 3. The first layer was not enough on 22 pages; a later layer recovered 19 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
