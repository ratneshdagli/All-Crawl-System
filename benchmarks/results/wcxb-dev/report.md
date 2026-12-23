# WCXB, dev split (1497 pages) @ c039d5ee9f5a

Scored with the benchmark's own word-level functions. Produced here; nothing is copied from its paper.

| Extractor | F1 | Precision | Recall | Wanted snippets kept | Unwanted snippets kept | ms/page |
|---|---|---|---|---|---|---|
| ACS text | 0.825 | 0.802 | 0.920 | 80.5% | 16.1% | 92 |
| trafilatura 2.3.1 (defaults) | 0.819 | 0.851 | 0.846 | 74.0% | 7.2% | 122 |
| ACS markdown | 0.808 | 0.778 | 0.927 | 80.0% | 17.0% | 120 |

**F1 by page type**

| Extractor | article | forum | product | collection | listing | documentation | service |
|---|---|---|---|---|---|---|---|
| ACS text | 0.932 | 0.685 | 0.552 | 0.633 | 0.666 | 0.919 | 0.784 |
| trafilatura 2.3.1 (defaults) | 0.930 | 0.703 | 0.630 | 0.574 | 0.578 | 0.917 | 0.765 |
| ACS markdown | 0.928 | 0.658 | 0.516 | 0.556 | 0.630 | 0.910 | 0.769 |
