# Article extraction (scrapinghub/article-extraction-benchmark @ 4a3bc979f76c)

181 saved pages, its own scoring script (4-word shingles, ± = bootstrap standard deviation). Other rows are the outputs that repository publishes; only the ACS rows were produced here.

| Rank | Extractor | F1 | Precision | Recall |
|---|---|---|---|---|
| 1 | AutoExtract | 0.970 ± 0.005 | 0.984 | 0.956 |
| 2 | rs_trafilatura | 0.970 ± 0.004 | 0.951 | 0.990 |
| 3 | **ACS text, article=true** | 0.960 ± 0.005 | 0.941 | 0.979 |
| 4 | go_trafilatura | 0.960 ± 0.007 | 0.940 | 0.980 |
| 5 | trafilatura | 0.958 ± 0.006 | 0.938 | 0.978 |
| 6 | Diffbot | 0.951 ± 0.010 | 0.958 | 0.944 |
| - | **ACS text, without the headline it adds** | 0.950 ± 0.006 | 0.921 | 0.981 |
| 7 | newspaper | 0.949 ± 0.008 | 0.964 | 0.934 |
| 8 | news_please | 0.948 ± 0.008 | 0.964 | 0.933 |
| 9 | readability_js | 0.947 ± 0.005 | 0.914 | 0.982 |
| 10 | go_readability_fork | 0.947 ± 0.005 | 0.914 | 0.982 |
| 11 | **ACS text** | 0.943 ± 0.006 | 0.907 | 0.981 |
| 12 | go_readability | 0.934 ± 0.009 | 0.900 | 0.971 |
| 13 | **ACS markdown** | 0.929 ± 0.007 | 0.889 | 0.973 |
| 14 | go_domdistiller | 0.927 ± 0.007 | 0.901 | 0.956 |
| 15 | readability | 0.922 ± 0.013 | 0.913 | 0.931 |
| 16 | dragnet | 0.907 ± 0.014 | 0.925 | 0.889 |
| 17 | goose3 | 0.896 ± 0.015 | 0.940 | 0.856 |
| 18 | readable_readability | 0.884 ± 0.016 | 0.886 | 0.881 |
| 19 | readability_rs | 0.873 ± 0.016 | 0.906 | 0.843 |
| 20 | dom_smoothie | 0.865 ± 0.008 | 0.785 | 0.963 |
| 21 | boilerpipe | 0.860 ± 0.016 | 0.850 | 0.870 |
| 22 | readabilityrs | 0.832 ± 0.011 | 0.745 | 0.943 |
| 23 | llm_readability | 0.829 ± 0.019 | 0.851 | 0.809 |
| 24 | justext | 0.804 ± 0.018 | 0.858 | 0.756 |
| 25 | boilerpipe_rs | 0.739 ± 0.023 | 0.761 | 0.717 |
| 26 | inscriptis | 0.679 ± 0.015 | 0.517 | 0.992 |
| 27 | html-text | 0.665 ± 0.015 | 0.500 | 0.994 |
| 28 | beautifulsoup | 0.665 ± 0.015 | 0.499 | 0.994 |
| 29 | html2text | 0.662 ± 0.015 | 0.499 | 0.983 |
| 30 | fast_html2md | 0.515 ± 0.017 | 0.351 | 0.967 |
| 31 | august | 0.471 ± 0.018 | 0.312 | 0.955 |
| 32 | nanohtml2text | 0.469 ± 0.017 | 0.309 | 0.973 |
| 33 | html2text_rs | 0.438 ± 0.018 | 0.283 | 0.965 |
| 34 | mdka | 0.435 ± 0.019 | 0.285 | 0.914 |
| 35 | xpath-text | 0.394 ± 0.020 | 0.246 | 0.992 |
| 36 | htmd | 0.184 ± 0.013 | 0.102 | 0.970 |
| 37 | html2md_rs | 0.150 ± 0.021 | 0.142 | 0.160 |

ACS time per page: ACS text 305 ms, ACS markdown 298 ms.
