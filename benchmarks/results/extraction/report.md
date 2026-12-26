# Article extraction (scrapinghub/article-extraction-benchmark @ 4a3bc979f76c)

181 saved pages, its own scoring script (4-word shingles, ± = bootstrap standard deviation). Other rows are the outputs that repository publishes; only the ACS rows were produced here.

| Rank | Extractor | F1 | Precision | Recall |
|---|---|---|---|---|
| 1 | AutoExtract | 0.970 ± 0.005 | 0.984 | 0.956 |
| 2 | rs_trafilatura | 0.970 ± 0.004 | 0.951 | 0.990 |
| 3 | go_trafilatura | 0.960 ± 0.007 | 0.940 | 0.980 |
| 4 | trafilatura | 0.958 ± 0.006 | 0.938 | 0.978 |
| 5 | Diffbot | 0.951 ± 0.010 | 0.958 | 0.944 |
| - | **ACS text, without the headline it adds** | 0.950 ± 0.006 | 0.921 | 0.981 |
| 6 | newspaper | 0.949 ± 0.008 | 0.964 | 0.934 |
| 7 | news_please | 0.948 ± 0.008 | 0.964 | 0.933 |
| 8 | readability_js | 0.947 ± 0.005 | 0.914 | 0.982 |
| 9 | go_readability_fork | 0.947 ± 0.005 | 0.914 | 0.982 |
| 10 | **ACS text** | 0.943 ± 0.006 | 0.907 | 0.981 |
| 11 | go_readability | 0.934 ± 0.009 | 0.900 | 0.971 |
| 12 | **ACS markdown** | 0.929 ± 0.007 | 0.889 | 0.973 |
| 13 | go_domdistiller | 0.927 ± 0.007 | 0.901 | 0.956 |
| 14 | readability | 0.922 ± 0.013 | 0.913 | 0.931 |
| 15 | dragnet | 0.907 ± 0.014 | 0.925 | 0.889 |
| 16 | goose3 | 0.896 ± 0.015 | 0.940 | 0.856 |
| 17 | readable_readability | 0.884 ± 0.016 | 0.886 | 0.881 |
| 18 | readability_rs | 0.873 ± 0.016 | 0.906 | 0.843 |
| 19 | dom_smoothie | 0.865 ± 0.008 | 0.785 | 0.963 |
| 20 | boilerpipe | 0.860 ± 0.016 | 0.850 | 0.870 |
| 21 | readabilityrs | 0.832 ± 0.011 | 0.745 | 0.943 |
| 22 | llm_readability | 0.829 ± 0.019 | 0.851 | 0.809 |
| 23 | justext | 0.804 ± 0.018 | 0.858 | 0.756 |
| 24 | boilerpipe_rs | 0.739 ± 0.023 | 0.761 | 0.717 |
| 25 | inscriptis | 0.679 ± 0.015 | 0.517 | 0.992 |
| 26 | html-text | 0.665 ± 0.015 | 0.500 | 0.994 |
| 27 | beautifulsoup | 0.665 ± 0.015 | 0.499 | 0.994 |
| 28 | html2text | 0.662 ± 0.015 | 0.499 | 0.983 |
| 29 | fast_html2md | 0.515 ± 0.017 | 0.351 | 0.967 |
| 30 | august | 0.471 ± 0.018 | 0.312 | 0.955 |
| 31 | nanohtml2text | 0.469 ± 0.017 | 0.309 | 0.973 |
| 32 | html2text_rs | 0.438 ± 0.018 | 0.283 | 0.965 |
| 33 | mdka | 0.435 ± 0.019 | 0.285 | 0.914 |
| 34 | xpath-text | 0.394 ± 0.020 | 0.246 | 0.992 |
| 35 | htmd | 0.184 ± 0.013 | 0.102 | 0.970 |
| 36 | html2md_rs | 0.150 ± 0.021 | 0.142 | 0.160 |

ACS time per page: ACS text 93 ms, ACS markdown 95 ms.
