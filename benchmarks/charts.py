"""Draw the README's benchmark bar charts: python benchmarks/charts.py

The numbers are the ones in benchmarks/README.md, benchmarks/results/ and the published tables named there.
Change them there first, then here."""
from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "docs" / "assets" / "bench"

# file: (title, what a bar means, unit format, True if a lower number is better, rows). A name starting "ACS" is ours.
CHARTS = {
    "lexbench": ("LexBench-Web-Fetch", "tasks passed, 100 live tasks", "{:.0f}%", False, [
        ("ACS (whole page)", 56), ("Crawl4AI", 39), ("ACS (default)", 37), ("Firecrawl self-hosted", 35),
        ("Scrapling", 32), ("curl_cffi", 27)]),
    "wcxb": ("WCXB held-out test", "main-text F1, 511 pages", "{:.3f}", False, [
        ("rs-trafilatura (published)", .903), ("ACS", .895), ("trafilatura", .864)]),
    "pdf": ("opendataloader-bench", "PDF to Markdown, 200 files, overall score", "{:.3f}", False, [
        ("opendataloader hybrid", .907), ("ACS, links left out", .903), ("LiteParse + PaddleOCR (their run)", .901), ("ACS", .900), ("nutrient", .885), ("docling", .882),
        ("marker", .861), ("unstructured hi_res", .841), ("edgeparse", .837), ("opendataloader", .831),
        ("mineru", .831), ("pymupdf4llm", .732), ("unstructured", .686), ("markitdown", .589)]),
    "live-pages": ("Firecrawl scrape-content dataset", "F1 on 100 live pages, 2026-12-23", "{:.3f}", False, [
        ("Scrapling", .660), ("ACS", .617), ("Firecrawl self-hosted", .584), ("Crawl4AI", .580),
        ("Playwright", .556), ("curl_cffi", .541), ("trafilatura", .501), ("httpx", .501)]),
    "harness-f1": ("WebCrawlerAPI open harness: F1", "806 URLs; the others are paid cloud services", "{:.3f}", False, [
        ("WebCrawlerAPI", .623), ("ACS (home PC)", .603), ("Crawl4AI Cloud", .562), ("Firecrawl cloud", .539),
        ("Spider", .520), ("Crawlbase", .493), ("Jina", .184), ("Context.dev (whole page)", .176)]),
    "harness-success": ("WebCrawlerAPI open harness: success", "806 URLs; the others are paid cloud services",
                        "{:.1f}%", False, [
        ("Context.dev", 92.1), ("Firecrawl cloud", 89.7), ("Crawl4AI Cloud", 88.0), ("WebCrawlerAPI", 88.0),
        ("Jina", 86.8), ("Spider", 84.0), ("ACS (home PC)", 81.0), ("Crawlbase", 70.0)]),
    "browser-bytes": ("browser-benchmark: text the agent must read", "bytes per seven-task flow, fewer is better",
                      "{:,.0f}", True, [
        ("ACS", 5040), ("e2e", 5994), ("Selenium", 6241), ("Browser Use CLI", 7006), ("agent-browser", 7929), ("Firefox via agent-browser", 8163),
        ("dev-browser", 8528), ("Chrome DevTools MCP", 11729), ("browse (Stagehand)", 13916),
        ("Chrome DevTools CLI", 14050), ("Playwright CLI", 19293), ("Playwright MCP", 20032)]),
    "browser-speed": ("browser-benchmark: time", "seconds per seven-task flow, fewer is better", "{:.1f} s", True, [
        ("agent-browser", 2.16), ("Selenium", 2.43), ("Firefox via agent-browser", 2.77), ("dev-browser", 4.09), ("Chrome DevTools MCP", 5.00),
        ("e2e", 5.03), ("ACS fast=True (your own Chrome)", 6.7), ("Playwright MCP", 8.54), ("Chrome DevTools CLI", 9.78), ("Browser Use CLI", 11.37),
        ("browse (Stagehand)", 13.91), ("Playwright CLI", 22.89)]),
    "product-price": ("Zyte product-extraction-benchmark", "price F1, 69 product pages", "{:.3f}", False, [
        ("Zyte (paid, models)", .879), ("ACS (no model)", .832), ("Diffbot (paid, models)", .824), ("extruct", .661)]),
    "webmain": ("WebMainBench", "plain-text similarity, 545 pages", "{:.3f}", False, [
        ("mineru-html", .862), ("ACS", .794), ("htmlsift mini", .783), ("trafilatura", .783), ("magic-html", .780),
        ("resiliparse", .744)]),
    "articles": ("Scrapinghub article-extraction-benchmark", "F1 on 181 articles", "{:.3f}", False, [
        ("AutoExtract", .970), ("rs_trafilatura", .970), ("ACS article=true", .960), ("go_trafilatura", .960), ("trafilatura", .958),
        ("Diffbot", .951), ("newspaper", .949), ("news_please", .948), ("readability_js", .947),
        ("go_readability_fork", .947), ("ACS", .943), ("go_readability", .934), ("go_domdistiller", .927),
        ("readability", .922), ("dragnet", .907), ("goose3", .896), ("readable_readability", .884),
        ("readability_rs", .873), ("dom_smoothie", .865), ("boilerpipe", .860), ("readabilityrs", .832),
        ("llm_readability", .829), ("justext", .804), ("boilerpipe_rs", .739), ("inscriptis", .679), ("html-text", .665),
        ("beautifulsoup", .665), ("html2text", .662), ("fast_html2md", .515), ("august", .471), ("nanohtml2text", .469),
        ("html2text_rs", .438), ("mdka", .435), ("xpath-text", .394), ("htmd", .184), ("html2md_rs", .150)]),
    "simpleqa": ("SimpleQA (cloro web search benchmark)", "% correct; ACS: 100 questions, others: 1,000", "{:.1f}%",
                 False, [
        ("ACS ask_google (your Chrome)", 98.0), ("cloro", 96.5), ("Perplexity", 95.7), ("Keenable", 95.4), ("Parallel", 95.0), ("Exa", 95.0),
        ("Brave", 89.7), ("Tavily", 88.9), ("You.com", 88.6), ("Firecrawl", 88.6), ("ACS search (free engines)", 67.0),
        ("SerpApi", 38.9)]),
    "frames": ("FRAMES (multi-step questions)", "% correct, one search; ACS: 100 questions, others: 824", "{:.1f}%",
               False, [
        ("cloro", 79.1), ("ACS ask_google (your Chrome)", 79.0), ("Exa", 48.9), ("Perplexity", 43.7), ("Parallel", 43.6), ("Keenable", 34.1),
        ("Brave", 26.3), ("You.com", 23.1), ("Tavily", 18.1), ("Firecrawl", 16.1), ("ACS search (free engines)", 8.0),
        ("SerpApi", 7.9)]),
    "frontier-tools": ("web-data-frontier: tools on the same PC", "% of 100 bot-protected pages opened", "{:.0f}%",
                       False, [
        ("ACS", 68), ("Scrapling", 38), ("curl_cffi", 29), ("Crawl4AI", 26), ("Firecrawl self-hosted", 23),
        ("Playwright", 18)]),
    "frontier-paid": ("web-data-frontier: against paid services", "% success; their published run, 500 attempts each",
                      "{:.1f}%", False, [
        ("string", 99.8), ("scrapedo", 91.2), ("scrapfly", 89.2), ("Context.dev", 88.4), ("apify", 85.4),
        ("Firecrawl cloud", 83.0), ("scrapingbee", 76.8), ("scraperapi", 71.2), ("ACS (home PC)", 68.0),
        ("zyte", 67.4), ("decodo", 66.6), ("bright", 66.2), ("nimble", 55.6), ("oxylabs", 48.4), ("zenrows", 37.6),
        ("scrapingdog", 37.0), ("scrapingant", 32.8), ("browserbase", 22.8)]),
    "sb-scrape": ("scrapingbench: scrape", "answer was in the response, of 40", "{:.0f}", False, [
        ("ACS", 39), ("Context.dev", 38), ("Spider", 38), ("String", 38), ("Linkup", 37), ("Scrapfly", 36),
        ("Firecrawl", 36), ("TinyFish", 31), ("You.com", 31), ("Browserbase", 30), ("Jina Reader", 18)]),
    "sb-search": ("scrapingbench: search", "answer was in the response, of 27", "{:.0f}", False, [
        ("TinyFish", 25), ("ACS (free engines)", 24), ("Linkup", 23), ("Context.dev", 23), ("Firecrawl", 22),
        ("String", 19), ("You.com", 16), ("Browserbase", 11)]),
    "sb-map": ("scrapingbench: map", "answer was in the response, of 15", "{:.0f}", False, [
        ("ACS", 15), ("String", 14), ("Firecrawl", 13), ("Context.dev", 12)]),
    "sb-crawl": ("scrapingbench: crawl", "answer was in the response, of 12", "{:.0f}", False, [
        ("ACS", 12), ("Scrapfly", 12), ("Firecrawl", 12), ("Context.dev", 11)]),
}

LABEL, BAR, ROW, TOP = 190, 420, 24, 58


def svg(title: str, what: str, unit: str, lower: bool, rows: list) -> str:
    rows = sorted(rows, key=lambda r: r[1], reverse=not lower)       # best first; ties keep the order above
    longest = max(v for _, v in rows)
    width, height = LABEL + BAR + 90, TOP + ROW * len(rows) + 12
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" '
           f'font-family="-apple-system,Segoe UI,Helvetica,Arial,sans-serif" role="img" aria-label="{escape(title)}">',
           f'<rect width="{width}" height="{height}" rx="10" fill="#0d1117"/>',
           f'<text x="16" y="24" fill="#f0f6fc" font-size="15" font-weight="600">{escape(title)}</text>',
           f'<text x="16" y="43" fill="#8b949e" font-size="12">{escape(what)}</text>']
    for i, (name, value) in enumerate(rows):
        y, ours = TOP + ROW * i, name.startswith("ACS")
        length = max(3, round(BAR * value / longest))
        text, weight = ("#f0f6fc", 700) if ours else ("#c9d1d9", 400)
        out += [f'<text x="{LABEL - 8}" y="{y + 15}" fill="{text}" font-size="12" font-weight="{weight}" '
                f'text-anchor="end">{escape(name)}</text>',
                f'<rect x="{LABEL}" y="{y + 4}" width="{length}" height="15" rx="3" '
                f'fill="{"#f78166" if ours else "#3d4654"}"/>',
                f'<text x="{LABEL + length + 8}" y="{y + 16}" fill="{text}" font-size="12" font-weight="{weight}">'
                f'{unit.format(value)}</text>']
    return "\n".join(out + ["</svg>", ""])


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    for name, chart in CHARTS.items():
        (OUT / f"{name}.svg").write_text(svg(*chart), encoding="utf-8", newline="\n")
    print(f"{len(CHARTS)} charts in {OUT}")
