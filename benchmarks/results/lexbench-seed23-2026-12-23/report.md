# ACS benchmark: lexbench suite

2026-12-23 · 100 URLs (seed 23) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Task success | Request success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| acs_full | 56.0% (56/100) | 89.0% | 3.867 s | 30.107 s | 3019 MB |
| crawl4ai | 39.0% (39/100) | 82.0% | 1.821 s | 21.172 s | 1886 MB |
| acs | 37.0% (37/100) | 89.0% | 3.867 s | 30.107 s | 3019 MB |
| firecrawl | 35.0% (35/100) | 85.0% | 8.493 s | 35.607 s | 450 MB |
| scrapling | 32.0% (32/100) | 85.0% | 6.071 s | 69.321 s | 4347 MB |
| curl_cffi | 27.0% (27/100) | 88.0% | 0.628 s | 21.044 s | 238 MB |

**Task success by category**

| Category | acs_full | crawl4ai | acs | firecrawl | scrapling | curl_cffi |
|---|---|---|---|---|---|---|
| Dynamic websites | 1/6 | 1/6 | 1/6 | 1/6 | 2/6 | 0/6 |
| article | 17/19 | 16/19 | 13/19 | 13/19 | 4/19 | 5/19 |
| async_api | 1/1 | 0/1 | 1/1 | 0/1 | 1/1 | 0/1 |
| developer_portal | 4/5 | 4/5 | 3/5 | 4/5 | 4/5 | 4/5 |
| document | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| dynamic_content | 5/9 | 1/9 | 2/9 | 1/9 | 1/9 | 0/9 |
| ecommerce_static | 1/1 | 1/1 | 0/1 | 1/1 | 1/1 | 1/1 |
| embedded_state | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| global_homepage | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 | 0/5 |
| graphql | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| image | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 |
| lightmount_render_documentation | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 | 1/1 |
| listing | 1/1 | 1/1 | 0/1 | 1/1 | 1/1 | 1/1 |
| long_article | 1/1 | 1/1 | 0/1 | 1/1 | 1/1 | 1/1 |
| popular_site | 1/11 | 1/11 | 0/11 | 0/11 | 0/11 | 0/11 |
| risk_control | 13/23 | 5/23 | 7/23 | 4/23 | 10/23 | 5/23 |
| server_rendered_primary_content | 2/2 | 2/2 | 2/2 | 2/2 | 1/2 | 1/2 |
| technical_documentation | 8/8 | 5/8 | 7/8 | 6/8 | 5/8 | 8/8 |
| video | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 | 0/2 |

**acs routing:** pages won by layer: curl_cffi 49, playwright 21, scrapling 12, agent_reach 5, pdfplumber 1, patchright 1. The first layer was not enough on 43 pages; a later layer recovered 35 of them.

**acs_full routing:** pages won by layer: curl_cffi 49, playwright 21, scrapling 12, agent_reach 5, pdfplumber 1, patchright 1. The first layer was not enough on 43 pages; a later layer recovered 35 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
