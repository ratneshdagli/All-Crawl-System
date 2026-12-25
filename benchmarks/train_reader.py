"""Train the model behind acs/reader.py on WCXB's development pages (CC BY 4.0, Murrough Foley). Its test pages are
never opened here.

    python benchmarks/train_reader.py            # cross-validate (no site in both training and scoring), then write
    python benchmarks/train_reader.py --no-cv    # only fit on every page and write acs/reader_model.json.gz

Needs scikit-learn and numpy, which ACS itself does not. About 15 minutes, 2 GB of memory."""
import argparse
import gzip
import hashlib
import json
import re
import time
from collections import defaultdict
from multiprocessing import Pool
from pathlib import Path

import numpy as np

import extraction as X
import wcxb_evaluate as ev
from acs import reader

OUT = Path(reader.__file__).with_name("reader_model.json.gz")
WORD = re.compile(r"\w+")


def site(url, page_id):
    h = re.sub(r"^https?://", "", url or "").split("/")[0].split(":")[0].lower()
    if not h:
        return "none" + page_id
    p = h.split(".")
    two = len(p) > 2 and p[-2] in {"co", "com", "org", "gov", "ac", "net", "edu"} and len(p[-1]) == 2
    return ".".join(p[-3:] if two else p[-2:])


def bucket(s, k):
    return int(hashlib.md5(s.encode()).hexdigest(), 16) % k


def shingles(ws):
    return {tuple(ws[i:i + 4]) for i in range(len(ws) - 3)}


def label(W, truth):
    """1 when the block's words stand in the ground truth. A repeated or very short block counts only as often as the
    truth holds it, where the most true text surrounds it."""
    flat, sh = " " + " ".join(WORD.findall(truth.lower())) + " ", shingles(WORD.findall(truth.lower()))
    lines = {" ".join(WORD.findall(l.lower())) for l in truth.splitlines()}

    def held(w):
        if len(w) < 4:
            return f" {' '.join(w)} " in flat
        return sum(tuple(w[i:i + 4]) in sh for i in range(len(w) - 3)) >= 0.5 * (len(w) - 3)

    y = np.array([float(held(w)) for w in W])
    n = np.array([len(w) for w in W], float)
    sure, long_ = y * np.where(n >= 4, n, 0), np.where(n >= 4, n, 0)
    near = np.array([sure[max(0, i - 6):i + 7].sum() / max(long_[max(0, i - 6):i + 7].sum(), 1) for i in range(len(W))])
    groups = defaultdict(list)
    for i, w in enumerate(W):
        if y[i]:
            groups[" ".join(w)].append(i)
    for t, ids in groups.items():
        times = flat.count(f" {t} ") or 1
        if len(t.split()) < 4 and t not in lines:       # a word that merely occurs in some sentence
            for i in ids:
                y[i] = float(near[i] >= 0.5)
            ids = [i for i in ids if y[i]]
        if len(ids) > times:
            for i in sorted(ids, key=lambda i: -near[i])[times:]:
                y[i] = 0.0
    return y


def load_page(path):
    meta = json.loads(path.read_text(encoding="utf-8"))
    truth = (meta.get("ground_truth") or {}).get("main_content") or ""
    with gzip.open(path.parent.parent / "html" / f"{path.stem}.html.gz", "rt", encoding="utf-8", errors="replace") as f:
        html = f.read()
    d = reader.describe(html, meta.get("url") or "")
    W = [WORD.findall(t.lower()) for t in d["texts"]]
    d["X"] = np.array(d["X"], dtype=np.float32).reshape(len(W), -1) if W else np.zeros((0, 0), np.float32)
    d["y"] = label(W, truth).astype(np.int8)
    d["n"] = np.array([len(w) for w in W], np.float32)
    today = X.acs_extractors()["ACS text"](html, meta.get("url") or "http://example.com/")
    d.update(id=path.stem, truth=truth, type=ev.get_page_type(meta), site=site(meta.get("url"), path.stem), today=today)
    return d


class Data:
    """Every block of every page in one table, with what the three fits share."""

    def __init__(self, pages):
        from sklearn.feature_extraction import FeatureHasher
        from sklearn.preprocessing import normalize
        self.P = pages
        self.X = np.concatenate([d.pop("X") for d in pages if len(d["n"])])
        self.y = np.concatenate([d["y"] for d in pages])
        self.n = np.concatenate([d["n"] for d in pages])
        lens = np.array([len(d["n"]) for d in pages])
        self.ends = np.cumsum(lens)
        self.starts = self.ends - lens
        self.lens = lens
        self.fold = np.repeat([bucket(d["site"], 5) for d in pages], lens)
        self.sub = np.repeat([bucket(d["site"] + "x", 3) for d in pages], lens)
        self.pfold = np.array([bucket(d["site"], 5) for d in pages])
        self.psub = np.array([bucket(d["site"] + "x", 3) for d in pages])
        self.ty = np.array([d["type"] for d in pages])
        # script-only pages have no truth to learn from
        self.usable = np.repeat([bool(d["truth"].strip()) for d in pages], lens)
        # train on at most 150 blocks a page (big menus teach the same thing over and over), every page weighing the same
        r = np.random.default_rng(0)
        self.take = np.zeros(len(self.y), bool)
        w = np.sqrt(self.n)
        for s, e in zip(self.starts, self.ends):
            if e > s:
                self.take[s + (r.choice(e - s, 150, replace=False) if e - s > 150 else np.arange(e - s))] = True
                w[s:e] /= max(w[s:e][self.take[s:e]].sum(), 1e-9)
        self.w = w * (self.take.sum() / w[self.take].sum())
        self.H = FeatureHasher(2**18, input_type="string", alternate_sign=False).transform(self.tokens())
        self.H.data[:] = 1
        self.G = FeatureHasher(2**17, input_type="string", alternate_sign=False).transform(sorted(d["page"]) for d in pages)
        self.G.data[:] = 1
        self.G = normalize(self.G)

    def tokens(self):
        for d in self.P:
            for names, t in zip(d["names"], d["texts"]):
                yield reader.token_list(names, t)

    def around(self, v):
        """what the first model thought of the two blocks on each side, the 7 and 21 around, and the page"""
        out = np.zeros((len(v), 6), np.float32)
        for s, e in zip(self.starts, self.ends):
            if e > s:
                out[s:e] = [row[:6] for row in reader.around([float(x) for x in v[s:e]], [int(k) for k in self.n[s:e]])]
        return out

    def fit(self, train):
        """train: bool per page. -> (word model, page-kind model, trees, the table the trees were fitted on)"""
        from sklearn.ensemble import HistGradientBoostingClassifier
        from sklearn.linear_model import LogisticRegression, SGDClassifier
        on = np.repeat(train, self.lens) & self.usable
        pon = train

        def words(mask):
            return SGDClassifier(loss="log_loss", alpha=2e-6, max_iter=8, tol=None, random_state=0, average=True).fit(
                self.H[np.where(mask)[0]], self.y[mask], sample_weight=self.w[mask])

        def kinds(mask):
            return LogisticRegression(C=30, max_iter=300, class_weight="balanced", tol=1e-3).fit(self.G[mask], self.ty[mask])

        # the trees must see the other two models as they will behave on a new page, so those are fitted out of fold
        z = np.zeros(len(self.y), np.float32)
        K = np.zeros((len(self.P), 7), np.float32)
        for j in range(3):
            q = on & (self.sub == j)
            z[q] = words(on & (self.sub != j)).decision_function(self.H[np.where(q)[0]])
            pq = pon & (self.psub == j)
            K[pq] = kinds(pon & (self.psub != j)).predict_proba(self.G[pq])
        lin, kind = words(on), kinds(pon)
        rest = np.where(~on)[0]
        if len(rest):
            z[rest] = lin.decision_function(self.H[rest])
        if (~pon).any():
            K[~pon] = kind.predict_proba(self.G[~pon])
        table = np.concatenate([self.X, z[:, None], self.around(1 / (1 + np.exp(-z))), np.repeat(K, self.lens, 0)], 1)
        tk = on & self.take
        trees = HistGradientBoostingClassifier(
            max_iter=300, max_bins=127, learning_rate=0.06, max_leaf_nodes=31, min_samples_leaf=40,
            l2_regularization=2.0, max_features=0.3, random_state=0).fit(table[tk], self.y[tk], sample_weight=self.w[tk])
        return lin, kind, trees, table


def cross_validate(D):
    p = np.zeros(len(D.y))
    for k in range(5):
        *_, trees, table = D.fit(D.pfold != k)
        te = D.fold == k
        p[te] = trees.predict_proba(table[te])[:, 1]
        print(f"fold {k + 1}/5 done", flush=True)
    new, old = [], []
    for d, s, e in zip(D.P, D.starts, D.ends):
        chosen, _ = reader.pick([float(x) for x in p[s:e]], [int(k) for k in D.n[s:e]])
        titles = [i for i, h in enumerate(d["h1"]) if h]
        if titles and not any(chosen[i] for i in titles):
            chosen[titles[0]] = True
        new.append(ev.word_f1("\n".join(t for t, c in zip(d["texts"], chosen) if c), d["truth"])[2])
        old.append(ev.word_f1(d["today"], d["truth"])[2])
    new, old = np.array(new), np.array(old)
    for name, m in [("all", D.ty != ""), ("non-article", D.ty != "article")] + [(t, D.ty == t) for t in sorted(set(D.ty))]:
        print(f"{name:14}{m.sum():5}  today {old[m].mean():.4f}  reader {new[m].mean():.4f}")


def export(D, path):
    from sklearn.feature_extraction import FeatureHasher
    lin, kind, trees, _ = D.fit(np.ones(len(D.P), bool))

    def known(sets):
        """tokens seen on at least 3 sites: anything rarer is one site's own habit"""
        seen = defaultdict(set)
        for where, tokens in sets:
            for t in tokens:
                seen[t].add(where)
        return [t for t, s in seen.items() if len(s) >= 3]

    def columns(tokens, size):
        return FeatureHasher(size, input_type="string", alternate_sign=False).transform([[t] for t in tokens]).indices

    words = known((d["site"], reader.token_list(n, t)) for d in D.P for n, t in zip(d["names"], d["texts"]))
    pages = known((d["site"], d["page"]) for d in D.P)
    c, Q = lin.coef_[0], kind.coef_

    def tree(t):
        N = t[0].nodes
        return [[-1 if q["is_leaf"] else int(q["feature_idx"]) for q in N],
                [round(float(q["value"]), 4) if q["is_leaf"] else float(f"{q['num_threshold']:.5g}") for q in N],
                [int(q["left"]) for q in N], [int(q["right"]) for q in N]]

    model = {"lin": {t: round(float(c[i]), 2) for t, i in zip(words, columns(words, 2**18)) if abs(c[i]) >= 0.1},
             "lin_b": float(lin.intercept_[0]),
             "gbdt": [{"base": float(np.ravel(trees._baseline_prediction)[0]), "trees": [tree(t) for t in trees._predictors]}],
             "kind": {t: [round(float(x), 2) for x in Q[:, i]] for t, i in zip(pages, columns(pages, 2**17))
                      if abs(Q[:, i]).max() >= 0.1},
             "kind_b": [float(x) for x in kind.intercept_]}
    # mtime=0: the same training data gives the same file, byte for byte
    path.write_bytes(gzip.compress(json.dumps(model, separators=(",", ":"), ensure_ascii=False).encode(), mtime=0))
    print(f"wrote {path} ({path.stat().st_size // 1024} KB, {len(model['lin']):,} words)")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-cv", action="store_true")
    ap.add_argument("--workers", type=int, default=2)
    ap.add_argument("--out", type=Path, default=OUT)
    a = ap.parse_args()
    t0 = time.time()
    paths = sorted((X.fetch_wcxb() / "dev" / "ground-truth").glob("*.json"))
    with Pool(a.workers, maxtasksperchild=200) as pool:
        pages = pool.map(load_page, paths, chunksize=4)
    print(f"{len(pages)} pages cut ({time.time() - t0:.0f} s)", flush=True)
    D = Data(pages)
    if not a.no_cv:
        cross_validate(D)
    export(D, a.out)
    print(f"{time.time() - t0:.0f} s")
