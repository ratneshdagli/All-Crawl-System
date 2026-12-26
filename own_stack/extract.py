"""own_stack extraction layer: raw HTML -> clean main content, as text or markdown.

Standalone (no dependency on acs/). trafilatura (the open SOTA, ~0.96 F1 on the Scrapinghub
article board) is the primary extractor. When it drops a page entirely -- returns almost nothing
though the page clearly has body text -- a jusText pass recovers the content so one bad page does
not score as a total miss. Markdown output is trafilatura's own; text strips it to words.

    from own_stack.extract import extract
    extract(html, url="https://...", fmt="markdown")   # or fmt="text"
"""
from __future__ import annotations

import re
from typing import Optional

_WS = re.compile(r"\s+")
_TAG = re.compile(r"<[a-zA-Z!/?]")       # a real HTML tag start, not a stray "<" in prose/math


def _wordcount(s: str) -> int:
    return len(s.split()) if s else 0


def _visible_text(html: str) -> str:
    """Rough page body text, only to judge whether trafilatura under-extracted."""
    html = re.sub(r"<(script|style|noscript|template)[^>]*>.*?</\1>", " ", html, flags=re.S | re.I)
    return _WS.sub(" ", re.sub(r"<[^>]+>", " ", html)).strip()


# Ensemble ratio: prefer a fuller extraction when it is this many times longer than the precise one.
# Chosen on the WCXB dev split (1,497 pages), NOT on any reported set.
_ENS_RATIO = 1.4


def _trafilatura(html, url: Optional[str], fmt: str, fp: bool, fr: bool) -> str:
    from trafilatura import extract as _tx
    out = _tx(html, url=url,
              output_format="markdown" if fmt == "markdown" else "txt",
              favor_precision=fp, favor_recall=fr,
              include_comments=False, include_tables=True, include_images=False,
              include_links=(fmt == "markdown"), with_metadata=False, fast=False)
    return out or ""


def _pass(html, url, fmt: str, visible: str, fp: bool, fr: bool) -> str:
    """One trafilatura pass, with a jusText recovery only on a near-total miss (not to pad)."""
    out = _trafilatura(html, url, fmt, fp, fr)
    if _wordcount(out) < 25 and _wordcount(visible) >= 75:
        alt = _justext(html)
        if _wordcount(alt) > _wordcount(out):
            out = alt
    return out


def _justext(html) -> str:
    """Recovery path: plain-text main content via jusText. Text only (no markdown structure)."""
    try:
        import justext
        data = html.encode("utf-8", "replace") if isinstance(html, str) else html
        paras = justext.justext(data, justext.get_stoplist("English"), encoding="utf-8")
    except Exception:
        return ""
    return "\n\n".join(p.text for p in paras if not p.is_boilerplate)


# Short social / subscribe / related-link lines trafilatura keeps that are never article body.
_BOILER = re.compile(
    r"\b(follow us|find us on|share this|read more|related (?:article|stor|post)|sign up|subscribe|"
    r"newsletter|your inbox|advertisement|sponsored content|most (?:read|popular)|trending now|"
    r"leave a comment|follow (?:on )?(?:twitter|facebook|instagram)|tweet this|like us on)\b", re.I)
_PUNCT_ONLY = re.compile(r"[\W_]+")
_LIST_MARK = re.compile(r"^(?:[-*+>#]+\s+|\d+\.\s+)")


def _clean_text(text: str) -> str:
    """Precision cleanup for text output: drop pure-punctuation separators (---, |) and short
    social/subscribe/related boilerplate lines; strip list/quote markers but keep the item text.
    Conservative -- the boilerplate rule only fires on short lines, so real paragraphs are safe."""
    out = []
    for line in text.splitlines():
        s = _LIST_MARK.sub("", line.strip())
        if not s or _PUNCT_ONLY.fullmatch(s):
            continue
        if len(s.split()) <= 12 and _BOILER.search(s):
            continue
        out.append(s)
    return "\n".join(out)


def extract(html, url: Optional[str] = None, fmt: str = "markdown", clean: bool = True,
            ensemble: bool = True, precision: bool = False) -> str:
    """HTML -> clean main content. fmt is "markdown" or "text". Accepts str or raw bytes (bytes let
    trafilatura detect the page's real encoding, avoiding mojibake). Returns "" if nothing extractable.

    ensemble=True (default, chosen on WCXB dev): take a precision-favored pass UNLESS a fuller pass
    returns >1.4x more words, in which case precision over-pruned and the fuller pass is used. This
    generalizes across page types; a single precision pass overfits article-heavy sets.
    ensemble=False uses one pass governed by `precision`. clean=True applies the text boilerplate /
    separator cleanup (text output only).
    """
    if not html:
        return ""
    s = html.decode("utf-8", "replace") if isinstance(html, bytes) else html   # for the checks below
    if not _TAG.search(s[:4000]):            # no real tag -> plain text, pass through
        return s.strip()
    if ensemble:
        p = _pass(html, url, fmt, s, True, False)                 # precise
        full = _pass(html, url, fmt, s, False, False)             # plain
        rec = _pass(html, url, fmt, s, False, True)               # recall-favored
        if _wordcount(rec) > _wordcount(full):
            full = rec
        out = full if _wordcount(full) > _wordcount(p) * _ENS_RATIO else p
    else:
        out = _pass(html, url, fmt, s, precision, not precision)
    if fmt != "markdown" and clean:
        out = _clean_text(out)
    return out.strip()


def demo() -> None:
    page = """<html><head><title>T</title></head><body>
      <nav><a href="/">Home</a><a href="/about">About</a></nav>
      <header>Site banner junk</header>
      <article><h1>Real Headline</h1>
        <p>This is the first real paragraph of the article body with enough words to count.</p>
        <p>A second substantive paragraph so the extractor keeps the main content block.</p>
      </article>
      <footer>Copyright 2026 boilerplate footer links privacy terms</footer>
    </body></html>"""
    txt = extract(page, "https://example.com/post", fmt="text")
    md = extract(page, "https://example.com/post", fmt="markdown")
    assert "first real paragraph" in txt and "second substantive" in txt, txt
    assert "About" not in txt and "boilerplate footer" not in txt, "kept nav/footer boilerplate"
    assert "Real Headline" in md, md
    # near-empty page -> no crash, returns something or empty, never raises
    assert extract("<html><body></body></html>") == ""
    assert extract("plain text, not html") == "plain text, not html"
    # text cleanup: drop separators + short social boilerplate, keep list item text
    assert _clean_text("Real body sentence here.\nFollow us on Twitter\n---\n- a list item kept") == \
        "Real body sentence here.\na list item kept", _clean_text("x")
    assert extract(b"<html><body><article><p>Bytes input works for encoding detection here.</p>"
                   b"</article></body></html>", fmt="text").startswith("Bytes input works")
    print("ok: text", _wordcount(txt), "words; md", _wordcount(md), "words")


if __name__ == "__main__":
    demo()
