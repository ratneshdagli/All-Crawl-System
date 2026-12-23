# ACS benchmark: lexbench suite

2026-12-23 · 100 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Task success | Request success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| firecrawl | 49.0% (49/100) | 87.0% | 4.712 s | 31.011 s | 434 MB |
| crawl4ai | 48.0% (48/100) | 84.0% | 1.961 s | 21.134 s | 1750 MB |
| scrapling | 43.0% (43/100) | 88.0% | 5.923 s | 48.757 s | 2712 MB |
| playwright | 38.0% (38/100) | 83.0% | 3.088 s | 21.147 s | 1160 MB |
| curl_cffi | 35.0% (35/100) | 84.0% | 0.59 s | 21.09 s | 387 MB |
| acs | 32.0% (32/100) | 86.0% | 3.895 s | 30.288 s | 2607 MB |

**Task success by category**

| Category | firecrawl | crawl4ai | scrapling | playwright | curl_cffi | acs |
|---|---|---|---|---|---|---|
| Dynamic websites | 6/7 | 5/7 | 3/7 | 3/7 | 1/7 | 1/7 |
| article | 10/16 | 13/16 | 7/16 | 9/16 | 9/16 | 3/16 |
| async_api | 1/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| client_catalog | 1/1 | 1/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| developer_portal | 6/7 | 6/7 | 6/7 | 6/7 | 6/7 | 5/7 |
| document | 4/4 | 0/4 | 1/4 | 1/4 | 1/4 | 3/4 |
| dynamic_content | 3/8 | 4/8 | 3/8 | 3/8 | 1/8 | 2/8 |
| embedded_state | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 1/1 |
| global_homepage | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 |
| graphql | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| image | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| lightmount_render_documentation | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 |
| popular_site | 0/8 | 0/8 | 0/8 | 0/8 | 0/8 | 0/8 |
| risk_control | 6/26 | 7/26 | 12/26 | 5/26 | 6/26 | 8/26 |
| schema_render | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| technical_documentation | 11/11 | 11/11 | 10/11 | 10/11 | 10/11 | 8/11 |
| video | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |

**acs routing:** pages won by layer: playwright 45, curl_cffi 30, agent_reach 7, pdfplumber 2, scrapling 2. The first layer was not enough on 52 pages; a later layer recovered 43 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
