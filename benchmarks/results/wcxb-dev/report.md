# WCXB, dev split (1497 pages) @ c039d5ee9f5a

Scored with the benchmark's own word-level functions. Produced here; nothing is copied from its paper.

| Extractor | F1 | Precision | Recall | Wanted snippets kept | Unwanted snippets kept | ms/page |
|---|---|---|---|---|---|---|
| ACS text | 0.833 | 0.836 | 0.890 | 77.6% | 10.5% | 95 |
| ACS markdown | 0.825 | 0.819 | 0.903 | 78.1% | 12.1% | 111 |
| trafilatura 2.4.0 (defaults) | 0.822 | 0.851 | 0.851 | 74.4% | 7.1% | 105 |

**F1 by page type**

| Extractor | article | forum | product | collection | listing | documentation | service |
|---|---|---|---|---|---|---|---|
| ACS text | 0.936 | 0.702 | 0.615 | 0.644 | 0.629 | 0.924 | 0.791 |
| ACS markdown | 0.935 | 0.697 | 0.597 | 0.582 | 0.637 | 0.913 | 0.788 |
| trafilatura 2.4.0 (defaults) | 0.935 | 0.710 | 0.626 | 0.577 | 0.575 | 0.919 | 0.769 |
