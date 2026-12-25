# ACS benchmark: lexbench suite

2026-12-25 · 100 URLs (seed 1) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Task success | Request success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| acs_full | 53.0% (53/100) | 90.0% | 2.996 s | 30.518 s | 2733 MB |
| acs | 39.0% (39/100) | 90.0% | 3.396 s | 30.473 s | 2568 MB |
| crawl4ai | 39.0% (39/100) | 86.0% | 2.23 s | 22.123 s | 1981 MB |

**Task success by category**

| Category | acs_full | acs | crawl4ai |
|---|---|---|---|
| Dynamic websites | 1/2 | 1/2 | 1/2 |
| article | 15/21 | 11/21 | 15/21 |
| developer_portal | 4/6 | 3/6 | 4/6 |
| document | 2/2 | 2/2 | 0/2 |
| dynamic_content | 4/9 | 3/9 | 5/9 |
| encyclopedia | 1/1 | 0/1 | 1/1 |
| framework_documentation | 4/4 | 3/4 | 3/4 |
| global_homepage | 0/17 | 0/17 | 0/17 |
| image | 0/3 | 0/3 | 0/3 |
| javascript_rendering | 1/1 | 0/1 | 1/1 |
| listing | 1/1 | 0/1 | 1/1 |
| popular_site | 1/11 | 1/11 | 1/11 |
| risk_control | 9/10 | 7/10 | 0/10 |
| table_structure | 0/1 | 0/1 | 0/1 |
| technical_documentation | 6/6 | 6/6 | 5/6 |
| vendor_documentation | 2/2 | 1/2 | 1/2 |
| video | 1/2 | 1/2 | 0/2 |
| web_standard | 1/1 | 0/1 | 1/1 |

**acs routing:** pages won by layer: curl_cffi 54, scrapling 16, playwright 13, agent_reach 4, pdf 2, crawl4ai 1. The first layer was not enough on 37 pages; a later layer recovered 28 of them.

**acs_full routing:** pages won by layer: curl_cffi 53, scrapling 17, playwright 13, agent_reach 4, pdf 2, crawl4ai 1. The first layer was not enough on 36 pages; a later layer recovered 29 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
