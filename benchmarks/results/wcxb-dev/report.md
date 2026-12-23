# WCXB, dev split (1497 pages) @ c039d5ee9f5a

Scored with the benchmark's own word-level functions. Produced here; nothing is copied from its paper.

| Extractor | F1 | Precision | Recall | Wanted snippets kept | Unwanted snippets kept | ms/page |
|---|---|---|---|---|---|---|
| ACS text | 0.825 | 0.837 | 0.874 | 76.7% | 10.6% | 84 |
| trafilatura 2.3.1 (defaults) | 0.819 | 0.851 | 0.846 | 74.0% | 7.2% | 109 |
| ACS markdown | 0.813 | 0.832 | 0.864 | 75.1% | 12.1% | 98 |

**F1 by page type**

| Extractor | article | forum | product | collection | listing | documentation | service |
|---|---|---|---|---|---|---|---|
| ACS text | 0.934 | 0.659 | 0.610 | 0.610 | 0.651 | 0.918 | 0.772 |
| trafilatura 2.3.1 (defaults) | 0.930 | 0.703 | 0.630 | 0.574 | 0.578 | 0.917 | 0.765 |
| ACS markdown | 0.929 | 0.633 | 0.605 | 0.595 | 0.607 | 0.855 | 0.782 |
