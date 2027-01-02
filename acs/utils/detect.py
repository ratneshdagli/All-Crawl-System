"""Detect bot challenges and low-quality stubs. Removes <noscript> blocks before checking."""
import re
from html import unescape
from typing import Optional

# Unconditional: ONLY appear on actual challenge pages, never on real content.
# _cf_chl_opt is CF challenge JS variable; "<title>just a moment" is CF challenge title.
_UNCONDITIONAL = [
    "_cf_chl_opt",
    "<title>just a moment",
    "captcha-delivery.com",
    "px-captcha",
    "_incapsula_resource",
    "ddos-guard.net",
    "gokuprops",     # AWS WAF challenge page
]

# M7: aws-waf-token and datadome.co can appear in real page scripts/analytics;
# only treat them as bot walls when visible text is thin (< 5000 chars)
_CONDITIONAL = [
    "/cdn-cgi/challenge-platform",
    "cf-turnstile",
    "challenges.cloudflare.com",
    "sec-if-cpt",
    "aws-waf-token",   # M7: moved from UNCONDITIONAL — appears in legit pages too
    "datadome.co",     # M7: moved from UNCONDITIONAL — appears in legit pages too
    # names that real pages of protected sites carry in their scripts too (a bank's home page was refused for one)
    "awswafcookiedomainlist",   # AWS WAF
    "_abck",                    # Akamai cookie
    "rbzid",                    # Imperva
]


# Weak signals: only when visible text < 3000 chars (page is mostly empty)
_WEAK = [
    "access denied", "attention required", "verify you are human",
    "ray id", "just a moment",
    "blocked by network security", "you've been blocked", "you have been blocked",
    "request blocked", "unusual traffic", "are you a robot",
]

# Too ordinary to judge a longer page by: a wall only when the page says next to nothing else
_WALL_ONLY = ["making sure you're not a bot", "security verification", "ip address blocked",
              "ip address has been blocked",
              "checking if you're a real user"]

_JS_INDICATORS = [
    "__next", "__nuxt", "react-root", "vue-app", "app-root", "data-reactroot",
]
# framework names that are also parts of words ("member", "December", "rectangular"): only at the start of one
_JS_NAMES = re.compile(r"(?<![a-z])(?:angular|ember(?![a-z])|emberjs|emberenv|emberapp)")


# An error or refusal page sent with status 200: the site's own words for "this is not the page". Judged only on a
# page that says very little, so an article, help page or product page that quotes one of these stays what it is.
_REFUSAL_CHARS = 1200
# the title, or a part of it between separators, is the refusal ("403 Forbidden", "Shop - page unavailable")
_REFUSAL_TITLE = re.compile(
    r"(?:^\s*|[|\-\u2013:]\s+)(?:(?:403|502|503) (?:error|forbidden)|access denied|(?:page|site) unavailable|"
    r"site is (?:temporarily |currently )?unavailable|pardon our interruption)\s*(?:$|[|\-\u2013:])|\bpage reference code\b")
_REFUSAL_TEXT = re.compile(
    r"unable to (?:give|grant) you access to (?:our|this) (?:site|website)|"
    r"\b(?:site|website) is (?:currently|temporarily) unavailable\. (?:our team|please try again)|"
    r"something went wrong\b.{0,200}\breference (?:no|number|error)\b\.? ?[0-9a-f]{1,4}\.[0-9a-f]")
# no backtracking: a page of unclosed "<title" tags must not stall the event loop
# Web pages are untrusted and can be built to stall a regex: "<x>.*?</x>" and "<[^>]+>" rescan to the end of the page
# once for every opener that is never closed (160 KB of "<script>" took 50 s and froze the server). These are linear.
class Blocks:
    """<name ...>body</name> for the given tags, like a lazy regex, but a tag with no closer is looked for only once."""

    def __init__(self, names: str, skip: str = None):
        self.skip = skip          # an opening tag containing this is not one of ours
        self.open = re.compile(rf"<({names})\b[^>]*>", re.I)
        self.close = {n: re.compile(rf"</{n}(?=[\s/>])[^<>]*>", re.I) for n in names.split("|")}

    def find(self, text: str):
        """(start, body_start, body_end, end) of each block, left to right."""
        end, pos, unclosed = text.rfind(">") + 1, 0, set()
        while m := self.open.search(text, pos, end):
            name, pos = m.group(1).lower(), m.end()
            if self.skip and self.skip in m.group(0).lower():
                continue
            inner = text.rfind("<", m.start() + 1, m.end())   # an opener written inside an unclosed one still counts
            if name in unclosed:
                pos = inner if inner > 0 else pos
                continue
            c = self.close[name].search(text, m.end())
            if c is None:
                unclosed.add(name)
                pos = inner if inner > 0 else pos
                continue
            yield m.start(), m.end(), c.start(), c.end()
            pos = c.end()

    def sub(self, repl, text: str) -> str:
        """repl: a string, or a function of the whole block."""
        out, last = [], 0
        for start, _, _, stop in self.find(text):
            out += (text[last:start], repl(text[start:stop]) if callable(repl) else repl)
            last = stop
        return "".join(out) + text[last:]

    def bodies(self, text: str) -> list:
        return [text[a:b] for _, a, b, _ in self.find(text)]


def sub_tags(pattern, repl: str, text: str) -> str:
    """pattern.sub for a pattern that ends in ">": nothing can match after the last one, so do not look there."""
    end = text.rfind(">") + 1
    return pattern.sub(repl, text[:end]) + text[end:]


_TAG = re.compile(r"<[^>]+>")
_NOSCRIPT = Blocks("noscript")


def no_tags(text: str, repl: str = " ") -> str:
    return sub_tags(_TAG, repl, text)


def no_comments(text: str, repl: str = " ") -> str:
    out, pos = [], 0
    while (a := text.find("<!--", pos)) >= 0 and (b := text.find("-->", a + 4)) >= 0:
        out += (text[pos:a], repl)
        pos = b + 3
    return "".join(out) + text[pos:]

_TITLE = re.compile(r"<title\b[^<>]{0,200}>([^<]{0,300})</title", re.I)


def is_refusal_page(html: str) -> bool:
    if len(html) > 300_000:      # ponytail: refusal pages are small; a big page is not worth the text pass
        return False
    title = _TITLE.search(html)
    seen = visible_text(html).lower()
    if len(seen) >= _REFUSAL_CHARS:
        return False
    return bool((title and _REFUSAL_TITLE.search(unescape(title.group(1)).strip().lower())) or _REFUSAL_TEXT.search(seen))


def _strip_noscript(html: str) -> str:
    return _NOSCRIPT.sub('', html)


def is_bot_challenge(html: str, status: Optional[int] = None) -> bool:
    if status in (403, 429, 503) or is_refusal_page(html):
        return True
    cleaned = _strip_noscript(html).lower()[:40000]
    if any(s in cleaned for s in _UNCONDITIONAL):
        return True
    # Anubis proof-of-work check (a real browser passes it by itself). Its page is mostly inline style and JSON,
    # so it is judged on the text a reader sees: an article about Anubis has plenty of that.
    # Its "click the circle" page carries inline images that push the script path past what is read here.
    if ".within.website/x/" in cleaned and len(visible_text(cleaned)) < 3000:
        return True
    shown = no_tags(cleaned, '').strip()
    if len(shown) < 5000:
        if any(s in cleaned for s in _CONDITIONAL):
            return True
        if any(w in cleaned for w in _WEAK):
            return True
    # A wall that carries its code inline is long as HTML minus tags, yet shows a reader only a few lines.
    seen = visible_text(html).lower()
    if len(seen) < 600 and any(w in unescape(seen).replace("\u2019", "'") for w in _WALL_ONLY):
        return True
    return len(seen) < 3000 and any(w in seen for w in _WEAK)


def needs_js(html: str) -> bool:
    """True when page is a JS shell with no real rendered content."""
    low = html.lower()
    has_indicator = any(p in low for p in _JS_INDICATORS) or bool(_JS_NAMES.search(low))
    visible = no_tags(_strip_noscript(html), '').strip()
    return has_indicator and len(visible) < 500


_STUB_EXACT = {"200-ok", "200 ok", "ok", "200", ""}
_STUB_PHRASES = [
    "robot check", "enter the characters you see",
    "502 bad gateway", "503 service unavailable",
    "site temporarily unavailable", "this site can't be reached",
    "err_connection_refused", "err_too_many_redirects",
    "- iframe",  # camoufox/webcmd stub returned for blocked iframes
    # C6: browser "Server Not Found" / "can't connect" error pages
    "server not found",
    "can't connect to the server",
    "unable to connect",
    "dns address could not be found",
    "err_name_not_resolved",
    "err_internet_disconnected",
]


def is_low_quality(html: str) -> bool:
    """True when page is a stub or empty shell with no real content."""
    stripped = html.strip()
    if stripped.lower() in _STUB_EXACT:
        return True
    visible = visible_text(stripped)     # script and style source is not text a reader sees
    low = visible.lower()
    # H8: short-but-real pages (API responses, one-liners) are fine; empty or stub pages are not.
    # Exact match only: substring "ok" would reject every page mentioning "book" or "cookie".
    if not visible or visible.lower() in _STUB_EXACT:
        return True
    if len(visible) < 1500:
        if any(p in low for p in _STUB_PHRASES):
            return True
    return False


_MOVING = re.compile(r"\bredirecting\b|\bpage (?:has )?moved\b", re.I)


def looks_unrendered(html: str) -> bool:
    """True when a fetched page is probably a frame that JavaScript still has to fill: it loads a script file (or an
    inline script fetches something) but has little text, or shows raw template tags. Not proof, so the caller keeps
    this copy unless rendering finds more."""
    seen = visible_text(html)
    if len(seen) < 300 and _MOVING.search(seen):     # "Redirecting to ...": a browser follows it, a plain fetch cannot
        return True
    tags = re.findall(r'<script\b[^>]*>', html[:html.rfind('>') + 1], re.I)   # whole tags only: linear
    if not (any(re.search(r'\bsrc=', t, re.I) for t in tags)
            or any(re.search(r'\bfetch\(|XMLHttpRequest', body) for body in _SCRIPT.bodies(html))):
        return False
    text = seen
    return len(text.replace(" ", "")) < 1500 or bool(re.search(r'\{\{\s*\w[\w.]*\s*\}\}|\{template=', text))


def classify_stealth(html: str, status: Optional[int] = None) -> str:
    if is_bot_challenge(html, status):
        return "high"
    if needs_js(html):
        return "low"
    return "none"


_INVISIBLE = Blocks("script|style|noscript|template|svg")
_SCRIPT = Blocks("script", skip="application/ld+json")
_LOGIN = re.compile(r'\b(log ?in|sign ?in|sign ?up|create (?:an )?account|forgot (?:your )?password)\b', re.I)


# A tag with its attributes. A ">" inside a quoted value does not end it (Wikipedia's data-mw='{..<code>..}').
_TAG_NAME = re.compile(r"<(/?[A-Za-z][\w:-]*)(?=[\s/])")
_TAG_BODY = re.compile(r"""(?:=\s*"[^"]*"|=\s*'[^']*'|[^<>=]|=(?!\s*["']))*""")


def bare_tags(text: str) -> str:
    """<tag with="attributes"> becomes <tag>. Not one regex: a tag that never closes would be rescanned from every
    tag start inside it, so the next one is looked for where this one stopped."""
    out, last, pos = [], 0, 0
    while m := _TAG_NAME.search(text, pos):
        end = _TAG_BODY.match(text, m.end()).end()
        if text.startswith(">", end):
            out += (text[last:m.start()], "<", m[1], ">")
            last = pos = end + 1
        else:
            pos = max(end, m.end())
    return "".join(out) + text[last:]


def visible_text(html: str) -> str:
    t = no_comments(_INVISIBLE.sub(' ', html))
    t = no_tags(bare_tags(t))
    return re.sub(r'\s+', ' ', unescape(t)).strip()


_BLOCK = re.compile(r'<(?:/?(?:p|div|section|article|header|footer|li|ul|ol|h[1-6]|tr|table|main|aside|nav|'
                    r'blockquote|pre|dt|dd|figcaption)\b[^>]*|br\s*/?)>', re.I)


_CHROME = Blocks("nav|header|footer|aside|noscript")


def llm_text(html: str) -> str:
    """Page text for an LLM: visible lines without menus, headers, footers and sidebars, so the model's
    limited window is spent on the page's own content (product specs, article), not on navigation.
    Falls back to all visible text when stripping leaves almost nothing."""
    body = visible_lines(_CHROME.sub(' ', html))
    return body if len(body) >= 500 else visible_lines(html)


_SVG = Blocks("svg")
_SVG_LABEL = Blocks("text")
_HIDDEN = Blocks("script|style|noscript|template")


def _svg_labels(svg: str) -> str:
    """Diagrams (roadmaps, charts) keep their words in <text>; icons have none and are dropped."""
    labels = [no_tags(x) for x in _SVG_LABEL.bodies(svg)]
    return '\n' + '\n'.join(labels) + '\n' if labels else ' '


def visible_lines(html: str) -> str:
    """All visible text in DOM order, one block per line, repeated lines dropped (no main-content guessing)."""
    t = _HIDDEN.sub(' ', html)
    t = _SVG.sub(_svg_labels, t)      # after scripts are gone, so SVG strings inside JavaScript do not leak in
    t = _INVISIBLE.sub(' ', t)
    t = bare_tags(no_comments(t))
    t = unescape(no_tags(sub_tags(_BLOCK, '\n', t)))
    seen, out = set(), []
    for line in t.split('\n'):
        line = re.sub(r'\s+', ' ', line).strip()
        if line and line not in seen:
            seen.add(line)
            out.append(line)
    return '\n'.join(out)


def content_confidence(html: str) -> str:
    """high | low | login_wall | js_required (see CrawlResult.content_confidence)."""
    # ponytail: phrase heuristics; tiny pages with log-in + sign-up links read as login_wall.
    text = visible_text(html)
    n = len(text.replace(" ", ""))
    has_pw = bool(re.search(r'type=["\']?password', html, re.I))
    if (has_pw and n < 1500) or (len(_LOGIN.findall(text)) >= 2 and n < 400):
        return "login_wall"
    script_chars = sum(len(s) for s in _SCRIPT.bodies(html))
    if needs_js(html) or (n < 1000 and script_chars > 10 * max(n, 1)):
        return "js_required"
    if n < 500 and len(html) > 100_000:
        return "low"     # big page, almost no text: player/boilerplate shell
    return "high"
