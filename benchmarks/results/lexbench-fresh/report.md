# ACS benchmark: lexbench suite

2026-12-25 · 100 URLs (seed 0) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Task success | Request success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| acs_full | 48.0% (48/100) | 88.0% | 4.73 s | 30.682 s | 2609 MB |
| crawl4ai | 41.0% (41/100) | 88.0% | 2.505 s | 22.112 s | 1492 MB |
| acs | 33.0% (33/100) | 88.0% | 4.73 s | 30.682 s | 2609 MB |

**Task success by category**

| Category | acs_full | crawl4ai | acs |
|---|---|---|---|
| Dynamic websites | 1/3 | 1/3 | 0/3 |
| article | 13/17 | 11/17 | 11/17 |
| client_router | 1/1 | 0/1 | 1/1 |
| developer_portal | 2/4 | 3/4 | 2/4 |
| document | 0/2 | 0/2 | 0/2 |
| dynamic_content | 8/18 | 8/18 | 5/18 |
| encyclopedia | 1/1 | 1/1 | 0/1 |
| framework_documentation | 1/1 | 0/1 | 1/1 |
| global_homepage | 0/8 | 1/8 | 0/8 |
| image | 0/2 | 0/2 | 0/2 |
| popular_site | 0/12 | 0/12 | 0/12 |
| redirect | 1/1 | 1/1 | 1/1 |
| risk_control | 8/12 | 1/12 | 5/12 |
| server_rendered_primary_content | 2/4 | 4/4 | 1/4 |
| technical_documentation | 9/9 | 9/9 | 6/9 |
| vendor_documentation | 1/1 | 1/1 | 0/1 |
| video | 0/4 | 0/4 | 0/4 |

**acs routing:** pages won by layer: curl_cffi 50, playwright 22, scrapling 11, agent_reach 4, patchright 1, crawl4ai 1. The first layer was not enough on 47 pages; a later layer recovered 36 of them.

**acs_full routing:** pages won by layer: curl_cffi 50, playwright 22, scrapling 11, agent_reach 4, patchright 1, crawl4ai 1. The first layer was not enough on 47 pages; a later layer recovered 36 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
