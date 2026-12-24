# WCXB, dev split (1497 pages) @ c039d5ee9f5a

Scored with the benchmark's own word-level functions. Produced here; nothing is copied from its paper.

| Extractor | F1 | Precision | Recall | Wanted snippets kept | Unwanted snippets kept | ms/page |
|---|---|---|---|---|---|---|
| ACS text | 0.833 | 0.836 | 0.890 | 77.6% | 10.5% | 141 |
| ACS markdown | 0.826 | 0.819 | 0.903 | 78.0% | 12.0% | 166 |
| trafilatura 2.4.0 (defaults) | 0.822 | 0.851 | 0.851 | 74.4% | 7.1% | 157 |
| ACS markdown, article=true | 0.822 | 0.840 | 0.867 | 75.3% | 9.7% | 133 |
| ACS text, article=true | 0.822 | 0.846 | 0.858 | 74.5% | 8.4% | 125 |

**F1 by page type**

| Extractor | article | forum | product | collection | listing | documentation | service |
|---|---|---|---|---|---|---|---|
| ACS text | 0.936 | 0.702 | 0.615 | 0.644 | 0.629 | 0.924 | 0.791 |
| ACS markdown | 0.935 | 0.698 | 0.597 | 0.582 | 0.637 | 0.913 | 0.788 |
| trafilatura 2.4.0 (defaults) | 0.935 | 0.710 | 0.626 | 0.577 | 0.575 | 0.919 | 0.769 |
| ACS markdown, article=true | 0.932 | 0.699 | 0.630 | 0.572 | 0.593 | 0.909 | 0.783 |
| ACS text, article=true | 0.934 | 0.702 | 0.632 | 0.560 | 0.593 | 0.919 | 0.772 |
