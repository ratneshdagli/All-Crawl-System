"""Dev/provenance tool (NOT imported at runtime; needs numpy+sklearn and a corpus, neither shipped).

Validate the REPLAY architecture: warp real human reaches to arbitrary A->B through the pipeline the
engine uses (normalize -> scale/rotate -> resample to browser cadence -> int-round), then check a
gradient-boosted discriminator on scale/rotation-invariant SHAPE features can separate replayed-real
from held-out-real reaches. Measured on the Balabit Mouse-Dynamics-Challenge corpus (6540 reaches):
replay AUC ~0.70 vs the parametric owned model's 0.96 -- replaying real shapes is markedly closer to
real motion than any parametric generator, which is why own_stack ships the replay path (humanize.py
replay_path / load_traces) with the parametric PCA model as the always-works default. The 0.70 (not
0.50) is the cadence artifact of resampling sparse ~100ms-logged Balabit reaches up to dense browser
cadence; our own browser-cadence captures (own_stack/capture/record.html) need no resample and go lower.

Corpus: github.com/balabit/Mouse-Dynamics-Challenge (research-shared, cite Fulop et al. 2016; no
redistribution license -> not shipped here, used locally for evaluation only). Run: python -I
own_stack/replay_validate.py <corpus_dir>  (dir of training_files/user*/session_* CSVs)."""
import csv, glob, math, os, random, sys
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import cross_val_score

CORPUS = sys.argv[1] if len(sys.argv) > 1 else "corpus"
K = 24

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

def resample_time(ts, xs, ys, k=K):
    t0, t1 = ts[0], ts[-1]
    if t1 <= t0: return None
    grid = [t0 + (t1 - t0) * i / (k - 1) for i in range(k)]
    rx, ry = [], []; j = 0
    for g in grid:
        while j < len(ts) - 2 and ts[j + 1] < g: j += 1
        ta, tb = ts[j], ts[j + 1]
        f = 0.0 if tb <= ta else min(max((g - ta) / (tb - ta), 0.0), 1.0)
        rx.append(xs[j] + f * (xs[j + 1] - xs[j])); ry.append(ys[j] + f * (ys[j + 1] - ys[j]))
    return rx, ry

def shape_vec(ts, xs, ys):
    rs = resample_time(ts, xs, ys)
    if rs is None: return None
    rx, ry = rs; x0, y0 = rx[0], ry[0]
    ex, ey = rx[-1] - x0, ry[-1] - y0; chord = math.hypot(ex, ey)
    if chord < 30: return None
    ux, uy = ex / chord, ey / chord; px, py = -uy, ux
    along, lat = [], []
    for i in range(K):
        dx, dy = rx[i] - x0, ry[i] - y0
        along.append((dx * ux + dy * uy) / chord); lat.append((dx * px + dy * py) / chord)
    seg = [math.hypot(along[i+1]-along[i], lat[i+1]-lat[i]) for i in range(K-1)]
    pathlen = sum(seg) or 1e-9
    sp = [s / (pathlen/(K-1)) for s in seg]
    idx = [round(f*(K-2)) for f in (.1,.2,.3,.4,.5,.6,.7,.8,.9)]
    return [1.0/pathlen, max(abs(v) for v in lat), max(range(K), key=lambda i: abs(lat[i]))/(K-1),
            sp.index(max(sp))/(K-2), max(0.0, max(along)-1.0)] + [sp[i] for i in idx]

# collect real reaches as raw (t,x,y)
raw = []
for f in sorted(glob.glob(os.path.join(CORPUS, "*session*"))):
    for mv in reaches(f):
        raw.append(mv)
random.Random(0).shuffle(raw)
half = len(raw) // 2
held_out, library = raw[:half], raw[half:]   # held-out real vs the "replay library"
print(f"reaches: {len(raw)} (held-out {len(held_out)}, library {len(library)})")

def replay(mv, A, B, rng):
    """Warp a real trace mv to go A->B at browser cadence, int-rounded -- the engine's replay pipeline."""
    ts = [p[0] for p in mv]; xs = [p[1] for p in mv]; ys = [p[2] for p in mv]
    sx, sy = xs[0], ys[0]; ex, ey = xs[-1], ys[-1]
    schord = math.hypot(ex - sx, ey - sy)
    if schord < 1: return None
    # normalize to origin + unit chord along +x
    ux, uy = (ex - sx) / schord, (ey - sy) / schord
    nx, ny = [], []
    for x, y in zip(xs, ys):
        dx, dy = x - sx, y - sy
        nx.append((dx * ux + dy * uy) / schord); ny.append((-dx * uy + dy * ux) / schord)
    # target frame
    D = math.hypot(B[0]-A[0], B[1]-A[1]); ang = math.atan2(B[1]-A[1], B[0]-A[0])
    ca, sa = math.cos(ang), math.sin(ang)
    dur = ts[-1] - ts[0]
    # resample to ~14ms browser cadence
    n = max(6, int(dur / 0.014))
    out_t, out_x, out_y = [], [], []
    for i in range(n + 1):
        tgt = ts[0] + dur * i / n; j = 0
        while j < len(ts) - 2 and ts[j+1] < tgt: j += 1
        ta, tb = ts[j], ts[j+1]; f = 0.0 if tb <= ta else min(max((tgt-ta)/(tb-ta),0.0),1.0)
        px = nx[j] + f*(nx[j+1]-nx[j]); py = ny[j] + f*(ny[j+1]-ny[j])
        wx = A[0] + D*(px*ca - py*sa); wy = A[1] + D*(px*sa + py*ca)
        out_t.append(tgt - ts[0]); out_x.append(round(wx)); out_y.append(round(wy))
    return out_t, out_x, out_y

# feature sets
H = []
for mv in held_out:
    v = shape_vec([p[0] for p in mv], [p[1] for p in mv], [p[2] for p in mv])
    if v: H.append(v)
rng = random.Random(1)
R = []
for mv in library:
    D = math.hypot(math.hypot(mv[-1][1]-mv[0][1], mv[-1][2]-mv[0][2]), 0) or 300
    ang = rng.uniform(0, 2*math.pi); A = (800, 500)
    B = (A[0] + D*math.cos(ang), A[1] + D*math.sin(ang))
    rp = replay(mv, A, B, rng)
    if rp:
        v = shape_vec(*rp)
        if v: R.append(v)
print(f"shape vectors: held-out-real {len(H)}, replayed-real {len(R)}")
H = np.array(H); R = np.array(R)
m = min(len(H), len(R)); H, R = H[:m], R[:m]
X = np.vstack([H, R]); y = np.array([0]*len(H) + [1]*len(R))
auc = cross_val_score(GradientBoostingClassifier(n_estimators=60, max_depth=3, random_state=0),
                      X, y, cv=5, scoring="roc_auc")
print(f"\nreplay vs held-out-real AUC: {auc.mean():.3f} (+/-{auc.std():.3f})   [parametric was 0.963]")
