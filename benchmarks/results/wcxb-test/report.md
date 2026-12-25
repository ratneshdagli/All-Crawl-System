# WCXB, test split (511 pages) @ c039d5ee9f5a

Scored with the benchmark's own word-level functions. Produced here; nothing is copied from its paper.

| Extractor | F1 | Precision | Recall | Wanted snippets kept | Unwanted snippets kept | ms/page |
|---|---|---|---|---|---|---|
| ACS text | 0.895 | 0.873 | 0.951 | 86.9% | 8.7% | 130 |
| ACS markdown | 0.893 | 0.868 | 0.953 | 88.6% | 9.5% | 134 |
| ACS text, article=true | 0.865 | 0.871 | 0.897 | 82.5% | 9.2% | 71 |
| trafilatura 2.4.0 (defaults) | 0.864 | 0.882 | 0.886 | 81.6% | 8.2% | 70 |
| ACS markdown, article=true | 0.864 | 0.864 | 0.908 | 84.0% | 10.9% | 76 |

**F1 by page type**

| Extractor | article | forum | product | collection | listing | documentation | service |
|---|---|---|---|---|---|---|---|
| ACS text | 0.942 | 0.885 | 0.871 | 0.801 | 0.744 | 0.951 | 0.830 |
| ACS markdown | 0.941 | 0.884 | 0.870 | 0.790 | 0.745 | 0.944 | 0.826 |
| ACS text, article=true | 0.941 | 0.824 | 0.749 | 0.602 | 0.747 | 0.939 | 0.804 |
| trafilatura 2.4.0 (defaults) | 0.941 | 0.800 | 0.720 | 0.637 | 0.748 | 0.937 | 0.812 |
| ACS markdown, article=true | 0.940 | 0.818 | 0.738 | 0.642 | 0.716 | 0.926 | 0.818 |
