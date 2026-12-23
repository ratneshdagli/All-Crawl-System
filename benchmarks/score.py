"""Scoring. The quality metrics are the ones in scrape-evals (MIT, Firecrawl's open evaluation framework): the best
window of the page, as long as the hand-written "truth" snippet, gives recall / precision / F1. Kept identical so the
numbers can be read next to other published results; tests/test_benchmark.py checks the fast version against the
plain one. The "protected" rule is the one in web-data-frontier-benchmark (MIT): 2xx plus the expected text."""
import html as _html
import math
import re
from collections import Counter

BLOCK_NEEDLES = ("attention required", "cloudflare", "verify you are a human", "access denied", "bot detection",
                 "datadome", "akamai bot manager", "imperva", "sucuri website firewall")   # scrape-evals' list


def tokenize(text: str) -> list:
    return re.findall(r"\d+/\d+|[\w'-]+", (text or "").lower())


def html_to_text(content: str) -> str:
    """The one HTML-to-text step used for every engine, so only retrieval differs between them."""
    if not content:
        return ""
    if "<" not in content[:2000]:
        return content
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(content, "lxml")
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    return soup.get_text(" ")


def strip_markdown(md: str) -> str:
    """scrape-evals' cleanup, applied to engines' own markdown output."""
    text = re.sub(r"```[\s\S]*?```", " ", md or "")
    text = re.sub(r"`[^`]+`", " ", text)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"^[#>\-\*\+\s]+", "", text, flags=re.MULTILINE)
    text = re.sub(r"[*_]{1,3}([^*_]+)[*_]{1,3}", r"\1", text)
    return re.sub(r"\s+", " ", text.replace("|", " ")).strip()


def window_scores(content: list, wanted: list) -> tuple:
    """(recall, precision, f1) of the best window of len(wanted) tokens."""
    if not content or not wanted:
        return 0.0, 0.0, 0.0
    need = set(wanted)
    win = len(wanted)
    have: Counter = Counter(content[:win])
    hit = sum(1 for w in have if w in need)
    best_r = best_p = 0.0
    for i in range(max(len(content) - win + 1, 1)):
        if i:
            out, new = content[i - 1], content[i + win - 1]
            have[out] -= 1
            if not have[out]:
                del have[out]
                hit -= out in need
            if not have[new]:
                hit += new in need
            have[new] += 1
        r, p = hit / len(need), hit / max(len(have), 1)
        if r > best_r or (abs(r - best_r) < 1e-9 and p > best_p):
            best_r, best_p = r, p
    f1 = 2 * best_p * best_r / (best_p + best_r) if best_p + best_r else 0.0
    return best_r, best_p, f1


def quality(row: dict, status, error, content: str, text: str) -> dict:
    """One page of the quality suite. `content` is what the engine returned, `text` the words to score."""
    words = tokenize(text)
    recall, precision, f1 = window_scores(words, tokenize(row.get("truth_text", "")))
    noise = window_scores(words, tokenize(row.get("lie_text", "")))[0] >= 0.8
    fetched = bool(status and 200 <= int(status) < 400 and not error and content)
    success = fetched and not any(n in content.lower() for n in BLOCK_NEEDLES)
    return {"success": success, "fetched": fetched, "recall": recall, "precision": precision, "f1": f1,
            "noise": noise, "cov10": fetched and recall >= 0.10, "cov50": fetched and recall >= 0.50}


def normalize_fixture(s: str) -> str:
    s = _html.unescape(s or "")
    s = re.sub("[\u2018\u2019]", "'", s)
    s = re.sub("[\u201c\u201d]", '"', s)
    return re.sub(r"\s+", " ", s).lower()


def protected(expected: str, status, content: str) -> dict:
    ok = bool(status and 200 <= int(status) < 300 and content
              and (not expected or normalize_fixture(expected).strip() in normalize_fixture(content)))
    return {"passed": ok}


def percentile(values: list, q: float):
    """Nearest rank."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]
