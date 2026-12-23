# WCXB, test split (511 pages) @ c039d5ee9f5a

Scored with the benchmark's own word-level functions. Produced here; nothing is copied from its paper.

| Extractor | F1 | Precision | Recall | Wanted snippets kept | Unwanted snippets kept | ms/page |
|---|---|---|---|---|---|---|
| ACS text | 0.866 | 0.862 | 0.913 | 84.5% | 10.7% | 73 |
| trafilatura 2.4.0 (defaults) | 0.864 | 0.882 | 0.886 | 81.6% | 8.2% | 84 |
| ACS markdown | 0.859 | 0.849 | 0.925 | 85.6% | 12.1% | 83 |

**F1 by page type**

| Extractor | article | forum | product | collection | listing | documentation | service |
|---|---|---|---|---|---|---|---|
| ACS text | 0.941 | 0.817 | 0.745 | 0.642 | 0.745 | 0.939 | 0.797 |
| trafilatura 2.4.0 (defaults) | 0.941 | 0.800 | 0.720 | 0.637 | 0.748 | 0.937 | 0.812 |
| ACS markdown | 0.940 | 0.810 | 0.737 | 0.605 | 0.731 | 0.921 | 0.801 |
