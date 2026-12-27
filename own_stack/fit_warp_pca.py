"""Fit the OWNED velocity-warp model whose learned numbers are pasted into humanize.py (_WARP_LOGIT_*).

Dev/provenance tool (needs numpy; NOT imported at runtime). Corpus is NOT shipped: download the Balabit
Mouse-Dynamics-Challenge training sessions (github.com/balabit/Mouse-Dynamics-Challenge) into a folder
and pass it, e.g. `python -I own_stack/fit_warp_pca.py /path/to/corpus`. Re-run to reproduce/refresh the
constants; only aggregate learned numbers go into humanize.py, never the traces.

Fit an OWNED model of real human velocity warps in a space that GUARANTEES a valid warp.
A warp S(tau) has 10 increments d_i>0 summing to 1 (strictly increasing, S(0)=0, S(1)=1). We fit PCA
in LOGIT space z=log(d); sampling draws z=mean+sum(a_k*comp_k), d=softmax(z), S=cumsum(d) -- always
strictly increasing, ends exactly at 1, no clamping, so no early-saturation/freeze artifacts. Emits
learned numbers only (not the dataset). Run with -I, corpus dir as arg."""
import csv, glob, math, os, sys
import numpy as np

CORPUS = sys.argv[1] if len(sys.argv) > 1 else "corpus"
K = 11

def reaches(path):
    last_t = None; cur = []
    with open(path, encoding="utf-8", errors="replace") as fh:
        r = csv.reader(fh); next(r, None)
        for row in r:
            if len(row) < 6: continue
            try: t = float(row[1]); x = float(row[4]); y = float(row[5])
            except ValueError: continue
            st = row[3]
            if last_t is not None and t - last_t > 0.8: cur = []
            if st == "Pressed":
                if len(cur) >= 8: yield cur
                cur = []
            elif st == "Move":
                cur.append((t, x, y))
            last_t = t

def warp_increments(mv):
    ts = [p[0] for p in mv]; xs = [p[1] for p in mv]; ys = [p[2] for p in mv]
    t0, t1 = ts[0], ts[-1]
    if t1 <= t0: return None
    cum = [0.0]
    for i in range(1, len(mv)):
        cum.append(cum[-1] + math.hypot(xs[i]-xs[i-1], ys[i]-ys[i-1]))
    total = cum[-1]
    if total < 40: return None
    S = []
    for k in range(K):
        tgt = t0 + (t1 - t0) * k / (K - 1)
        j = 0
        while j < len(ts) - 2 and ts[j + 1] < tgt: j += 1
        ta, tb = ts[j], ts[j + 1]
        f = 0.0 if tb <= ta else min(max((tgt - ta) / (tb - ta), 0.0), 1.0)
        S.append((cum[j] + f * (cum[j + 1] - cum[j])) / total)
    S[0] = 0.0; S[-1] = 1.0
    d = [S[i + 1] - S[i] for i in range(K - 1)]
    if any(di < 0 for di in d): return None
    floor = 1e-3                       # keep log finite; a real pause is small, not zero
    d = [max(di, floor) for di in d]
    s = sum(d); d = [di / s for di in d]
    return [math.log(di) for di in d]

Z = np.array([z for f in sorted(glob.glob(os.path.join(CORPUS, "*session*")))
              for z in (warp_increments(mv) for mv in reaches(f)) if z is not None])
print(f"warp curves: {len(Z)}")

mean = Z.mean(0)
C = Z - mean
U, S, Vt = np.linalg.svd(C, full_matrices=False)
nk = 3
comps = Vt[:nk]
weights = C @ comps.T
wstd = weights.std(0)
print(f"top {nk} components explain {(S[:nk]**2).sum()/(S**2).sum()*100:.1f}% of logit variance")

def softmax(z):
    e = np.exp(z - z.max()); return e / e.sum()

def fmt(a): return "(" + ", ".join(f"{v:.4f}" for v in a) + ")"
print("\n_WARP_LOGIT_MEAN =", fmt(mean))
print("_WARP_LOGIT_COMPS = (")
for c in comps: print("   ", fmt(c) + ",")
print(")")
print("_WARP_LOGIT_WSTD =", fmt(wstd))

# sanity: sampled warps strictly increasing, never saturate early; reproduce corpus S(0.1) spread
import random
rng = random.Random(0)
s01, strict, early_sat = [], 0, 0
corpusS01 = []
for z in Z:
    d = softmax(z); corpusS01.append(d[0])        # S at tau=0.1
for _ in range(5000):
    z = mean.copy()
    for c, sd in zip(comps, wstd):
        z = z + rng.gauss(0, sd) * c
    d = softmax(z); Scurve = np.concatenate([[0], np.cumsum(d)])
    s01.append(Scurve[1])
    if all(Scurve[i + 1] > Scurve[i] for i in range(K - 1)): strict += 1
    if Scurve[9] >= 1.0 - 1e-9: early_sat += 1
print(f"\nsampled: strictly-increasing {strict}/5000, early-saturated {early_sat}/5000")
print(f"S(0.1) sampled mean={np.mean(s01):.3f} std={np.std(s01):.3f}  "
      f"corpus mean={np.mean(corpusS01):.3f} std={np.std(corpusS01):.3f}")
