# Firecrawl dataset, first 1,000 rows, published harness

806 URLs counted. Other tools' rows are the harness's published runs (their cloud, their dates); only rows marked "run here" were run here. A page the server answered with 404 or 500 can still match a snippet in its menu and count as a success; the second success column leaves those out.

| Tool | URLs | Success | Success, error pages not counted | Recall | F1 | Noise-free | Errors | Median | p95 |
|---|---|---|---|---|---|---|---|---|---|
| context-dev | 806 | 92.1 % | not recorded | 82.6 % | 0.176 | 92.6 % | 25 | 2.9 s | 16.0 s |
| context-dev (main content only) | 806 | 89.7 % | not recorded | 78.9 % | 0.567 | 97.9 % | 26 | 3.4 s | 19.8 s |
| firecrawl | 806 | 89.7 % | not recorded | 79.4 % | 0.539 | 98.5 % | 28 | 3.6 s | 15.6 s |
| firecrawl (main content only) | 806 | 89.2 % | not recorded | 78.8 % | 0.537 | 98.6 % | 28 | 3.6 s | 31.3 s |
| crawl4ai | 806 | 88.0 % | not recorded | 76.1 % | 0.562 | 98.2 % | 40 | 1.4 s | 29.9 s |
| webcrawlerapi | 806 | 88.0 % | not recorded | 72.8 % | 0.623 | 99.1 % | 41 | 8.5 s | 49.3 s |
| jina | 806 | 86.8 % | not recorded | 77.2 % | 0.184 | 96.4 % | 30 | 5.5 s | 21.2 s |
| spider | 806 | 84.0 % | not recorded | 73.3 % | 0.520 | 98.8 % | 44 | 5.4 s | 97.0 s |
| ACS, whole page (run here) | 806 | 83.0 % | 82.9 % | 80.0 % | 0.201 | 93.9 % | 96 | 2.2 s | 60.4 s |
| ACS (run here) | 806 | 81.0 % | 80.9 % | 71.7 % | 0.603 | 98.7 % | 96 | 2.2 s | 60.4 s |
| crawlbase | 806 | 70.0 % | not recorded | 49.7 % | 0.493 | 99.9 % | 96 | 10.1 s | 132.7 s |

