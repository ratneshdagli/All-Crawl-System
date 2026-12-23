# WCXB, test split (511 pages) @ c039d5ee9f5a

Scored with the benchmark's own word-level functions. Produced here; nothing is copied from its paper.

| Extractor | F1 | Precision | Recall | Wanted snippets kept | Unwanted snippets kept | ms/page |
|---|---|---|---|---|---|---|
| trafilatura 2.3.1 (defaults) | 0.861 | 0.880 | 0.883 | 81.3% | 8.4% | 81 |
| ACS text | 0.858 | 0.861 | 0.904 | 84.2% | 12.0% | 60 |
| ACS markdown | 0.853 | 0.851 | 0.911 | 84.8% | 13.4% | 72 |

**F1 by page type**

| Extractor | article | forum | product | collection | listing | documentation | service |
|---|---|---|---|---|---|---|---|
| trafilatura 2.3.1 (defaults) | 0.937 | 0.791 | 0.721 | 0.633 | 0.748 | 0.933 | 0.817 |
| ACS text | 0.940 | 0.770 | 0.703 | 0.605 | 0.758 | 0.936 | 0.806 |
| ACS markdown | 0.937 | 0.745 | 0.698 | 0.627 | 0.733 | 0.923 | 0.814 |
