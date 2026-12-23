# ACS benchmark: lexbench suite

2026-12-23 · 100 URLs (seed 7) · Windows-11-10.0.26300-SP0 · 16 threads, 15.7 GB RAM · concurrency 2, 90 s limit per URL

| Engine | Task success | Request success | p50 | p95 | Peak RAM |
|---|---|---|---|---|---|
| acs | 36.0% (36/100) | 87.0% | 1.179 s | 30.112 s | 2021 MB |

**Task success by category**

| Category | acs |
|---|---|
| Dynamic websites | 1/7 |
| article | 10/16 |
| async_api | 0/1 |
| client_catalog | 0/1 |
| developer_portal | 5/7 |
| document | 3/4 |
| dynamic_content | 1/8 |
| embedded_state | 0/1 |
| global_homepage | 0/5 |
| graphql | 0/1 |
| image | 0/1 |
| lightmount_render_documentation | 1/1 |
| popular_site | 0/8 |
| risk_control | 6/26 |
| schema_render | 0/1 |
| technical_documentation | 9/11 |
| video | 0/1 |

**acs routing:** pages won by layer: curl_cffi 63, playwright 12, agent_reach 7, scrapling 2, pdfplumber 2, crawl4ai 1. The first layer was not enough on 24 pages; a later layer recovered 15 of them.

Latency counts every request, failed ones too. Peak RAM is the engine's own process tree: services that run separately (Firecrawl in Docker, a Camoufox server) are not counted.
