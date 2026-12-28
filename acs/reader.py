"""The Ledger reader. A page is cut into blocks (runs of text between block-level tags; nothing is thrown away) and a
small model says of each how likely it is to be what the page is about. What the caller sees is chosen from that list.

Plain Python: 300 small trees and a word table in reader_model.json.gz, trained on the development split of WCXB
(the Web Content Extraction Benchmark, CC BY 4.0) by benchmarks/train_reader.py."""
import functools
import gzip
import json
import math
import re
from collections import Counter
from pathlib import Path

import lxml.html

SKIP = {"script", "style", "template", "svg", "iframe", "head", "object", "canvas", "math"}
INLINE = {"a", "abbr", "b", "bdi", "bdo", "big", "cite", "code", "data", "del", "dfn", "em", "font", "i", "ins", "kbd",
          "label", "mark", "q", "s", "samp", "small", "span", "strike", "strong", "sub", "sup", "time", "tt", "u", "var",
          "wbr", "img", "br", "picture", "source", "nobr", "acronym"}
WORD = re.compile(r"\w+")
SPACE = re.compile(r"\s+")
HIDDEN = re.compile(r"display\s*:\s*none|visibility\s*:\s*hidden", re.I)
ZONES = ["nav", "header", "footer", "aside", "main", "article", "section", "form", "ul", "ol", "table", "dl", "button",
         "select", "figure", "blockquote", "details", "pre", "p", "h1", "h2", "h3", "h4", "li", "td", "th", "a", "noscript"]
ROLE = {"navigation": "nav", "banner": "header", "contentinfo": "footer", "complementary": "aside", "main": "main"}


def words(t):
    return WORD.findall(t.lower())


def parse(html):
    return lxml.html.document_fromstring(html.encode("utf-8", "replace") or b"<p></p>",
                                         parser=lxml.html.HTMLParser(encoding="utf-8", huge_tree=True))


def cut(tree, pieces=None):
    """[(element, text, link_chars, n_links)] in reading order. pieces (a list) receives, per block, the (element,
    "text" or "tail") places its words came from, so a view can be cut out of the page's own tree."""
    out, buf, st, src = [], [], {"link": 0, "n": 0}, []

    def flush(el):
        text = SPACE.sub(" ", "".join(buf)).strip()
        if text and WORD.search(text):
            out.append((el, text, min(st["link"], len(text)), st["n"]))
            if pieces is not None:
                pieces.append(list(src))
        elif pieces is not None:        # separators and bullets between blocks say nothing: never shown
            for e, a in src:
                setattr(e, a, None)
        buf.clear(); src.clear(); st["link"] = st["n"] = 0

    body = tree.find("body")
    root = body if body is not None else tree
    # iterative walk: some pages nest deeper than Python's recursion limit. Items: (el, owner, in_link, phase)
    stack = [(root, root, False, 0)]
    while stack:
        el, owner, link, phase = stack.pop()
        if phase:                                   # leaving el: its tail belongs to the parent
            if phase == 2:
                flush(el)
            t = el.tail
            if t and el is not root:
                buf.append(t); src.append((el, "tail"))
                if link: st["link"] += len(t.strip())
            continue
        tag = el.tag
        if not isinstance(tag, str) or tag in SKIP:
            if el is not root and el.tail:
                buf.append(el.tail); src.append((el, "tail"))
                if link: st["link"] += len(el.tail.strip())
            continue
        inline = tag in INLINE
        if tag == "br":
            buf.append(" ")
        if not inline:
            flush(owner)
        own = owner if inline else el
        inside = link or tag == "a"
        if tag == "a": st["n"] += 1
        stack.append((el, owner, link, 1 if inline else 2))
        if el.text:
            buf.append(el.text); src.append((el, "text"))
            if inside: st["link"] += len(el.text.strip())
        for c in reversed(el):
            stack.append((c, own, inside, 0))
    flush(root)
    return out


def declared(tree):
    """What the page says about itself: title-like words, its JSON-LD types and og:type."""
    said, kinds = [], set()
    for s in tree.xpath("//title/text() | //meta[@name='description' or @property='og:title' or @property='og:description']/@content"):
        said.append(str(s))
    def walk(n):
        if isinstance(n, list):
            for x in n: walk(x)
        elif isinstance(n, dict):
            k = n.get("@type"); kinds.update([k] if isinstance(k, str) else [x for x in k if isinstance(x, str)] if isinstance(k, list) else [])
            for key, v in n.items():
                if isinstance(v, str):
                    if key in ("name", "headline", "description"): said.append(v)
                else: walk(v)
    for s in tree.xpath('//script[@type="application/ld+json"]'):
        try: walk(json.loads((s.text or "").strip().rstrip(";"), strict=False))
        except (ValueError, RecursionError): pass
    og = "".join(tree.xpath("//meta[@property='og:type']/@content")[:1]).lower()
    return said, kinds, og


TOK = re.compile(r"[a-z]+|[A-Z][a-z]*")


def names(el, up=5):
    """class/id/role words of the element and its nearest ancestors, near ones marked apart from far ones"""
    out = set(); k = 0
    while el is not None and isinstance(el.tag, str) and el.tag not in ("html", "body") and k < 12:
        raw = " ".join(filter(None, (el.get("class"), el.get("id"), el.get("role"), el.get("itemprop"), el.get("aria-label"))))[:200]
        near = "n:" if k < 2 else "m:" if k < up else "f:"
        for t in TOK.findall(raw):
            if 2 < len(t) < 20: out.add(near + t.lower())
        out.add(near + "<" + el.tag)
        el = el.getparent(); k += 1
    return out


def describe(html, url="", keep=False):
    """-> dict(texts, X (a row of numbers per block), names (a set of words per block), page (words), h1 (bool per block))."""
    tree = parse(html)
    pieces = [] if keep else None
    raw = cut(tree, pieces)
    said, kinds, og = declared(tree)
    W = [words(t) for _, t, _, _ in raw]
    n = len(raw)
    # what each container holds
    cw, cl, cb, first, plain = Counter(), Counter(), Counter(), {}, Counter()
    chains = []
    memo = {}
    for i, (el, t, lk, _) in enumerate(raw):
        chain = memo.get(el)
        if chain is None:
            chain = []; e = el
            while e is not None and isinstance(e.tag, str) and e.tag != "html":
                chain.append(e); e = e.getparent()
            memo[el] = chain
        chains.append(chain)
        lw = len(W[i]) * lk / max(len(t), 1)
        p = len(W[i]) >= 15 and lw < 0.3 * len(W[i])
        for e in chain:
            cw[e] += len(W[i]); cl[e] += lw; cb[e] += 1; first.setdefault(e, i); plain[e] += p * len(W[i])
    total = sum(map(len, W)) or 1
    totalp = sum(len(W[i]) for i in range(n) if len(W[i]) >= 15) or 1
    dup = Counter(" ".join(w) for w in W)
    title = set(words(" ".join(said[:2]))); saidset = set(words(" ".join(said)))
    h1 = next((i for i, c in enumerate(chains) if any(e.tag == "h1" for e in c[:3])), None)
    zmemo, smemo, nmemo = {}, {}, {}
    def zones(el, chain):
        z = zmemo.get(el)
        if z is None:
            tags = set(); hid = 0
            for e in chain:
                tags.add(e.tag); r = ROLE.get((e.get("role") or "").strip().lower())
                if r: tags.add(r)
                if e.get("hidden") is not None or e.get("aria-hidden") == "true" or HIDDEN.search(e.get("style") or ""): hid = 1
            z = zmemo[el] = [float(k in tags) for k in ZONES] + [float(hid), float(len(chain))]
        return z
    def same(e):
        """how many brothers look like this element: a card in a grid, a post in a thread, a link in a menu"""
        s = smemo.get(e)
        if s is None:
            p = e.getparent()
            if p is None: s = 0
            else:
                sig = Counter((c.tag, (c.get("class") or "").split(" ")[0]) for c in p if isinstance(c.tag, str))
                for c in p:
                    if isinstance(c.tag, str): smemo[c] = sig[(c.tag, (c.get("class") or "").split(" ")[0])]
                s = smemo.get(e, 0)
        return s
    page = [math.log1p(total), math.log1p(n), sum(cl[c[-1]] for c in chains[:1]) / total, totalp / total,
            float(any("Product" in k for k in kinds)), float(any("Article" in k or "Posting" in k for k in kinds)),
            float("article" in og), float("product" in og), float(any(k in ("ItemList", "CollectionPage") for k in kinds)),
            float(any("Forum" in k or "QAPage" in k for k in kinds)), float(url.count("/")), float(len(url.split("?")[0].rstrip("/").split("/")) <= 3)]
    X, N, run = [], [], 0
    for i, (el, t, lk, nl) in enumerate(raw):
        w = W[i]; k = len(w); chain = chains[i]
        ld = lk / max(len(t), 1)
        row = [math.log1p(k), ld, float(nl), len(t) / max(k, 1), sum(c in ".,;:!?。，、" for c in t) / max(k, 1),
               sum(c.isdigit() for c in t) / len(t), sum(c.isupper() for c in t) / len(t), float(t[-1] in ".!?。"),
               i / n, run / total, math.log1p(dup[" ".join(w)]),
               (sum(x in title for x in w) / k) if k else 0, (sum(x in saidset for x in w) / k) if k else 0,
               float(i - h1) / n if h1 is not None else -2.0]
        run += k
        row += zones(el, chain)
        for up in (0, 1, 2, 4, 6):
            e = chain[min(up, len(chain) - 1)]
            row += [cw[e] / total, cl[e] / max(cw[e], 1), cw[e] / max(cb[e], 1), float(min(same(e), 50)), plain[e] / totalp]
        # widest ancestor that is still less than 60% of the page: the "section" this block lives in
        sec = chain[0]
        for e in chain:
            if cw[e] > 0.6 * total: break
            sec = e
        row += [cw[sec] / total, cl[sec] / max(cw[sec], 1), cw[sec] / max(cb[sec], 1), plain[sec] / totalp, first[sec] / n, (i - first[sec]) / max(cb[sec], 1)]
        X.append(row + page)
        nm = nmemo.get(el)
        if nm is None: nm = nmemo[el] = names(el)
        N.append(nm)
    # neighbours
    base = [(r[0], r[1]) for r in X]
    for i, r in enumerate(X):
        for d in (-2, -1, 1, 2):
            r += base[i + d] if 0 <= i + d < n else (-1.0, -1.0)
    pt = {"ld:" + k for k in kinds} | {"og:" + og} | {"gen:" + w for g in tree.xpath("//meta[@name='generator']/@content")[:2] for w in words(g)[:2]}
    pt |= {"u:" + w for w in re.findall(r"[a-z]{2,}", url.lower().split("?")[0])} | {"b:" + w for w in TOK.findall(" ".join(tree.xpath("//body/@class")[:1]).lower())}
    pt |= {x[2:] for s in {id(x): x for x in N}.values() for x in s} | {"i:" + k for k in tree.xpath("//@itemtype")[:200]}
    found = {"texts": [t for _, t, _, _ in raw], "X": X, "names": N, "page": pt,
             "h1": [any(e.tag == "h1" for e in c[:3]) for c in chains]}
    if keep:
        found.update(tree=tree, pieces=pieces)
    return found


# the page kinds the model tells apart, in the order its weights are stored
KINDS = ("article", "collection", "documentation", "forum", "listing", "product", "service")


def token_list(nm, t):
    ws = WORD.findall(t.lower())
    return [*nm, *([f"t:{x}" for x in dict.fromkeys(ws)] + ["T:" + " ".join(ws)] if len(ws) <= 6 else ["s:" + ws[0], "s:" + " ".join(ws[:2])])]
def sig(x): return 1 / (1 + math.exp(-x)) if x > -700 else 0.0
def around(v, n):
    N = len(v); out = []; cw, cp = [0], [0.0]
    for x, k in zip(v, n): cw.append(cw[-1] + k); cp.append(cp[-1] + k * x)
    for i in range(N):
        r = [v[i + d] if 0 <= i + d < N else 0.0 for d in (-1, 1, -2, 2)]
        for q in (3, 10):
            lo, hi = max(i - q, 0), min(i + q + 1, N); r.append((cp[hi] - cp[lo]) / max(cw[hi] - cw[lo], 1))
        r.append(cp[-1] / max(cw[-1], 1)); out.append(r)
    return out
class Model:
    def __init__(self, path):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            self.m = json.load(f)
        self.trees = [[list(zip(*t)) for t in g["trees"]] for g in self.m["gbdt"]]      # node = (feature or -1, threshold or value, left, right)
    def _gbdt(self, k, rows):
        base = self.m["gbdt"][k]["base"]; out = []
        for r in rows:
            s = base
            for t in self.trees[k]:
                f, th, l, h = t[0]
                while f >= 0: f, th, l, h = t[l if r[f] <= th else h]
                s += th
            out.append(sig(s))
        return out
    def kind(self, D):
        """how likely each of KINDS is, from what the page says about itself"""
        q = list(self.m["kind_b"])
        s = 1 / math.sqrt(max(len(D["page"]), 1))
        for t in D["page"]:
            for i, c in enumerate(self.m["kind"].get(t, ())):
                q[i] += c * s
        top = max(q)
        e = [math.exp(x - top) for x in q]
        return [x / sum(e) for x in e]

    def predict(self, D):
        m = self.m; lin, b = m["lin"], m["lin_b"]; memo = {}
        def nm(x):
            if id(x) not in memo: memo[id(x)] = sum(lin.get(t, 0.0) for t in x)
            return memo[id(x)]
        z = [b + nm(x) + sum(lin.get(q, 0.0) for q in token_list((), t)) for x, t in zip(D["names"], D["texts"])]
        n = [len(WORD.findall(t)) for t in D["texts"]]
        a = around([sig(x) for x in z], n)
        K = self.kind(D)
        rows = [[*map(float, r), x, *y[:6], *K] for r, x, y in zip(D["X"], z, a)]
        p = self._gbdt(0, rows)
        if len(self.trees) > 1:
            p = self._gbdt(1, [[*r, x, *y] for r, x, y in zip(rows, p, around(p, n))])
        return p, n


def pick(p, n):
    """The set of blocks with the best expected F1: 2*sum(p*n over chosen) / (words chosen + words expected to be
    content). No threshold to tune: it follows from the probabilities. -> (chosen: list of bool, expected F1)"""
    chosen, best, k = [False] * len(p), 0.0, 0
    order = sorted(range(len(p)), key=lambda i: -p[i])
    total, got, size = sum(x * y for x, y in zip(p, n)), 0.0, 0
    for j, i in enumerate(order, 1):
        got += p[i] * n[i]
        size += n[i]
        e = 2 * got / max(size + total, 1e-9)
        if e > best:
            best, k = e, j
    for i in order[:k]:
        chosen[i] = True
    return chosen, best


@functools.lru_cache(maxsize=1)
def model():
    return Model(Path(__file__).with_name("reader_model.json.gz"))


def read(html, url="", every=False):
    """-> dict(texts, p (how likely each block is content), words, chosen, confidence, tree, pieces)."""
    d = describe(html, url, keep=True)
    kind = None
    if d["texts"]:
        kind = max(zip(model().kind(d), KINDS))[1]
    if kind is None or (kind == "article" and not every):      # every: score articles too (parts, questions)
        # articles are left to the article extractor: on 181 of them (Scrapinghub) this reader kept more noise than it
        return {"kind": kind, "texts": [], "p": [], "words": [], "chosen": [], "confidence": 0.0,
                "tree": d["tree"], "pieces": []}
    p, n = model().predict(d)
    chosen, confidence = pick(p, n)
    titles = [i for i, h in enumerate(d["h1"]) if h]        # the page's own title is always shown
    if titles and not any(chosen[i] for i in titles):
        chosen[titles[0]] = True
    return {"kind": kind, "texts": d["texts"], "p": p, "words": n, "chosen": chosen, "confidence": confidence,
            "tree": d["tree"], "pieces": d["pieces"]}


NUMBER = re.compile(r"\W*\d[\W\d]*")     # no two parts can take the same digit, so a long odd cell stays quick


def _whole_rows(page, chosen, tables_too=False):
    """A table row with at least half of its cells chosen is shown complete: a blank cell reads as a missing value."""
    rows = {}
    for i, places in enumerate(page["pieces"]):
        row = next((e for e in (places[0][0], *places[0][0].iterancestors()) if e.tag == "tr"), None) if places else None
        if row is not None:
            rows.setdefault(row, []).append(i)
    chosen = list(chosen)
    tables = {}
    for row, ids in rows.items():
        if 2 * sum(chosen[i] for i in ids) >= len(ids):
            for i in ids:
                chosen[i] = True
        table = next((e for e in row.iterancestors() if e.tag == "table"), None)
        if table is not None:
            tables.setdefault(table, []).append(ids)
    # A table of results or prices is mostly numbers: a label without them says nothing. Once the reader keeps something
    # from half its rows, show all of it. Layout tables (no heading cell, or tables inside) are left to the model.
    for table, its_rows in tables.items() if tables_too else ():
        ids = [i for r in its_rows for i in r]
        if (len(its_rows) >= 3 and len(ids) <= 600 and table.get("role") != "presentation" and next(table.iterdescendants("table"), None) is None
                and next(table.iter("th"), None) is not None
                and 2 * sum(bool(NUMBER.fullmatch(page["texts"][i])) for i in ids) >= len(ids)
                and 2 * sum(any(chosen[i] for i in r) for r in its_rows) >= len(its_rows)):
            for i in ids:
                chosen[i] = True
    return chosen


def _unframe(body):
    """Tables that only lay the page out become plain blocks: as tables they read as rows of empty cells. A table holds
    data when it has no table inside and either a heading cell or a row with two cells that say something."""
    for table in reversed(list(body.iter("table"))):
        cells = [e for e in table.iter("td", "th")]
        said = Counter(c.getparent() for c in cells if "".join(c.itertext()).strip())
        if (table.get("role") != "presentation" and next(table.iterdescendants("table"), None) is None
                and (any(c.tag == "th" for c in cells) or any(n > 1 for n in said.values()))):
            continue
        for e in [table, *table.iter("thead", "tbody", "tfoot", "tr", "td", "th", "caption")]:
            e.tag = "div"


def view(page, chosen, tables_too=False):
    """HTML of the chosen blocks only, inside the page's own lists, tables, headings and links. Changes page["tree"]:
    one view per read()."""
    for places, on in zip(page["pieces"], _whole_rows(page, chosen, tables_too)):
        if not on:
            for el, attr in places:
                setattr(el, attr, None)
    body = page["tree"].find("body")
    if body is None:
        return ""
    for el in reversed(list(body.iter())):          # children before parents
        if el is body:
            continue
        if not isinstance(el.tag, str) or el.tag in SKIP or el.tag == "img":
            el.drop_tree()
            continue
        if el.tag == "noscript":
            el.tag = "div"
        if el.tag in ("br", "td", "th"):            # an empty cell keeps the other cells in their columns
            continue
        if el.tag == "tr" and not "".join(el.itertext()).strip():
            el.drop_tree()
        # a highlighted code sample keeps its spaces in elements that hold nothing else
        elif not (el.text if el.tag in INLINE else (el.text or "").strip()) and not len(el):
            el.drop_tree()
    _unframe(body)
    return lxml.html.tostring(body, encoding="unicode")


_STOP = frozenset("a an and are as at be by did do does for from had has have how in is it its of on or that the their "
                  "there this to was were what when where which who whom whose why will with you your i my me can".split())


def _terms(s):
    return [w[:-1] if len(w) > 3 and w.endswith("s") else w for w in WORD.findall(s.lower()) if w not in _STOP]


def parts(page, least=12):
    """The runs of blocks left out of a page, in page order, each as a list of block numbers. Runs of under `least`
    words (a stray link, a button) are not worth a line. part N is parts(page)[N - 1]."""
    out, run = [], []
    for i, on in enumerate([*page["chosen"], True]):
        if not on:
            run.append(i)
            continue
        if sum(page["words"][j] for j in run) >= least:
            out.append(run)
        run = []
    return out


def label(page, ids, size=10):
    """a few words of what a left-out part holds, from the start of its first blocks"""
    seen, out, n = set(), [], 0
    for i in ids:
        w = page["texts"][i].split()
        key = " ".join(w[:4]).lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(" ".join(w[:4]) + ("..." if len(w) > 4 else ""))
        n += min(len(w), 4)
        if n >= size:
            break
    return " / ".join(out)


def ask(page, question, limit=350):
    """The blocks that best answer a question, folded ones too, at most `limit` words. A block is matched on its own
    words and its neighbours' (BM25), and lifted a little when it looks like content. -> (chosen, question words that
    occur nowhere on the page)"""
    bags = [Counter(_terms(t)) for t in page["texts"]]
    wanted, total = set(_terms(question)), len(bags)
    df = {w: sum(w in b for b in bags) for w in wanted}
    idf = {w: math.log(1 + (total - d + .5) / (d + .5)) for w, d in df.items() if d}
    missing = sorted(wanted - set(idf))
    if not idf:
        return [False] * total, missing
    mean = sum(sum(b.values()) for b in bags) / total or 1

    def bm25(b):
        norm = 1.5 * (.25 + .75 * sum(b.values()) / mean)
        return sum(v * b[w] * 2.5 / (b[w] + norm) for w, v in idf.items() if w in b)

    own = [bm25(b) for b in bags]
    near = [own[i] + .4 * max(own[i - 1] if i else 0, own[i + 1] if i + 1 < total else 0) for i in range(total)]
    top = max(near) or 1
    rank = [x / top + .5 * page["p"][i] for i, x in enumerate(near)]
    chosen, used = [False] * total, 0
    for i in sorted(range(total), key=lambda i: -rank[i]):
        if used + page["words"][i] <= limit:
            chosen[i] = True
            used += page["words"][i]
    return chosen, missing
