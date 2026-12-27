"""Dev study (needs numpy+sklearn + a populated own_stack/traces/; not imported at runtime).

Does replay get MORE human as the library grows? Fix a held-out real test set, grow the replay library
from a disjoint pool, measure discriminator AUC at each size (avg over shuffles). A downward trend proves
'record more -> more invisible' and says roughly how many reaches are worth it. Measured on the owner's
113-reach v1 capture (2026-12-27): AUC 0.88 (10) -> 0.76 (20) -> 0.64 (35) -> ~0.50 (55) -> ~0.47 (83),
i.e. saturates near chance by ~55 reaches on this discriminator. Run -I."""
import glob, json, math, os, random, sys
import numpy as np
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.model_selection import cross_val_score
sys.path.insert(0, r"D:\All in one website")
from own_stack import humanize

K = 24
TRACES = r"D:\All in one website\own_stack\traces"
raw = []
for fp in sorted(glob.glob(os.path.join(glob.escape(TRACES), "*.json"))):
    raw += json.load(open(fp, encoding="utf-8"))
reaches = [(r["x"], r["y"], r["t"]) for r in raw if len(r.get("x", [])) >= 6]
dists = [math.hypot(x[-1]-x[0], y[-1]-y[0]) for x, y, _ in reaches]

def resample_time(ts, xs, ys, k=K):
    t0, t1 = ts[0], ts[-1]
    if t1 <= t0: return None
    grid=[t0+(t1-t0)*i/(k-1) for i in range(k)]; rx,ry=[],[]; j=0
    for g in grid:
        while j<len(ts)-2 and ts[j+1]<g: j+=1
        ta,tb=ts[j],ts[j+1]; f=0.0 if tb<=ta else min(max((g-ta)/(tb-ta),0.0),1.0)
        rx.append(xs[j]+f*(xs[j+1]-xs[j])); ry.append(ys[j]+f*(ys[j+1]-ys[j]))
    return rx,ry

def shape_vec(ts, xs, ys):
    rs=resample_time(ts,xs,ys)
    if rs is None: return None
    rx,ry=rs; x0,y0=rx[0],ry[0]; ex,ey=rx[-1]-x0,ry[-1]-y0; chord=math.hypot(ex,ey)
    if chord<30: return None
    ux,uy=ex/chord,ey/chord; px,py=-uy,ux
    along=[((rx[i]-x0)*ux+(ry[i]-y0)*uy)/chord for i in range(K)]
    lat=[((rx[i]-x0)*px+(ry[i]-y0)*py)/chord for i in range(K)]
    seg=[math.hypot(along[i+1]-along[i],lat[i+1]-lat[i]) for i in range(K-1)]
    pathlen=sum(seg) or 1e-9; sp=[s/(pathlen/(K-1)) for s in seg]
    idx=[round(f*(K-2)) for f in (.1,.2,.3,.4,.5,.6,.7,.8,.9)]
    return [1.0/pathlen,max(abs(v) for v in lat),max(range(K),key=lambda i:abs(lat[i]))/(K-1),
            sp.index(max(sp))/(K-2),max(0.0,max(along)-1.0)]+[sp[i] for i in idx]

def replay_vecs(lib, n_target, rng):
    out=[]; per=max(1, n_target*3//max(len(lib),1))
    for entry in lib:
        for _ in range(per):
            D=rng.choice(dists); ang=rng.uniform(0,2*math.pi); A=(900.0,540.0)
            B=(A[0]+D*math.cos(ang),A[1]+D*math.sin(ang))
            steps=humanize.replay_path(A,B,rng=rng,library=[entry],target_w=28.0,bound=(1920,1080))
            xs=[round(s[0]) for s in steps]; ys=[round(s[1]) for s in steps]; ts=[0.0]
            for s in steps[:-1]: ts.append(ts[-1]+s[2])
            v=shape_vec(ts,xs,ys)
            if v: out.append(v)
    return out

HELD=28
sizes=[10,20,35,55,83]
print(f"reaches {len(reaches)} | held-out real test set fixed at {HELD}")
for sz in sizes:
    aucs=[]
    for seed in range(10):
        rng=random.Random(seed*7+sz)
        idx=list(range(len(reaches))); rng.shuffle(idx)
        held=[reaches[i] for i in idx[:HELD]]
        pool=idx[HELD:]
        libidx=pool[:sz]
        lib=[n for n in (humanize._normalize_trace(*reaches[i]) for i in libidx) if n]
        if len(lib)<3: continue
        H=[v for v in (shape_vec([tt-t[0] for tt in t],x,y) for x,y,t in held) if v]
        R=replay_vecs(lib,len(held),rng)
        H=np.array(H); R=np.array(R); m=min(len(H),len(R)); rr=np.random.default_rng(seed)
        if len(R)>m: R=R[rr.choice(len(R),m,replace=False)]
        if len(H)>m: H=H[rr.choice(len(H),m,replace=False)]
        Xd=np.vstack([H,R]); yd=np.array([0]*len(H)+[1]*len(R))
        aucs.append(cross_val_score(GradientBoostingClassifier(n_estimators=60,max_depth=3,random_state=0),
                                    Xd,yd,cv=5,scoring="roc_auc").mean())
    mean=sum(aucs)/len(aucs); sd=(sum((a-mean)**2 for a in aucs)/len(aucs))**.5
    print(f"library {sz:>3} reaches -> AUC {mean:.3f} (sd {sd:.3f})")
