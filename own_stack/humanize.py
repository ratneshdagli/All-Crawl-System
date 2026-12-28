"""Human mouse-motion generator + a rough offline motion smoke-scorer.

Why this exists: a probe (scratchpad) recorded pointer events in a stealth isolated world while
own_stack drove the mouse over CDP, and found Input.dispatchMouseEvent yields real, exact movementX/Y,
isTrusted:true, one dense event per dispatch. So DESIGN.md's old "CDP can't make real pointer telemetry"
is wrong for the DOM layer. What a behavioural gate (incolumitas / DataDome / Akamai) then scores is the
*trajectory*: curvature, the velocity profile, jerk, overshoot and event-timing jitter.

Model (motor-control literature + a measured human corpus, not one scraper blog):
  * velocity warp -- an OWNED PCA model (mean + 3 components) of 6443 real click-terminated human reaches
    (Balabit Mouse-Dynamics, learned numbers only): a ballistic launch then a long deceleration glide
    (replaces the symmetric minimum-jerk bell, Flash & Hogan, whose peak-at-0.5 the corpus denies), with
    each move SAMPLING its own warp so the per-move velocity spread matches humans, not one fixed curve.
  * Fitts's law         MT = a + b*log2(D/W + 1)                 -- reach duration vs distance/target.
  * cubic Bezier with perpendicular-offset control points; the warp is applied to ARC LENGTH (not the
    Bezier parameter) so the speed profile holds whatever the curvature. Curvature eases off over long
    moves and is clamped to the viewport bound so a dispatch clamp never flattens a bow to the edge.
  * overshoot the target, then a short off-axis correction back.
Parameters are redrawn per move (sample_params) so no two paths share a fixed shape.

What is NOT established: this has NOT been tested against a live commercial detector, and matching the
*distribution* of a real human corpus (the thing an ML gate actually learns) is future work -- the
literature is explicit that synthetic motion "buys time, not safety" until it does. bot_score below is a
rough DEV smoke oracle (easily fooled; documented holes), not a detector and not the acceptance test.

Pure stdlib, no browser: engine.py drives the (x, y, dt_ms) list, rounding/clamping at dispatch.
`python -m own_stack.humanize` runs the self-check.
"""
from __future__ import annotations

import math
import os
import random
from typing import List, Tuple

Point = Tuple[float, float]
Step = Tuple[float, float, float]   # (x, y, dt_ms to wait after this point)


# OWNED velocity-warp model: a PCA (in logit space) of 6443 real human click-terminated reaches (Balabit
# corpus; learned numbers only, no dataset shipped -- see own_stack/fit_warp_pca.py). A warp S(tau) maps
# normalised time -> fraction of arc distance; we model its 10 INCREMENTS via softmax of Gaussian-varied
# logits, so every sampled warp is strictly increasing with S(0)=0, S(1)=1 by construction -- no clamping,
# no flats, and it is mathematically impossible to reach the target early and then sit still. Each move
# samples its own warp, so the per-move velocity profile has the human spread, not one fixed curve a
# classifier can key on. Mean warp: a ballistic launch (~20% of the distance by 10% of the time) then a
# long deceleration glide, which no symmetric bell makes.
_WARP_LOGIT_MEAN = (-2.1974, -2.4971, -2.7350, -2.8771, -2.9259, -3.0043, -3.1341, -3.3987, -3.7827, -4.3689)
_WARP_LOGIT_COMPS = (
    (0.2692, 0.3807, 0.3539, 0.2248, 0.0231, -0.2007, -0.3616, -0.4377, -0.4068, -0.2796),
    (-0.3641, -0.2237, 0.1075, 0.4357, 0.5831, 0.4271, 0.1368, -0.1005, -0.1947, -0.1638),
    (-0.2383, 0.0658, 0.4695, 0.4441, 0.0225, -0.3111, -0.2078, 0.1746, 0.4296, 0.4071),
)
_WARP_LOGIT_WSTD = (2.4212, 1.9193, 1.5040)


def _warp_from_logits(z: list) -> tuple:
    m = max(z)
    e = [math.exp(zi - m) for zi in z]
    s = sum(e)
    w = [0.0]
    for ei in e:
        w.append(w[-1] + ei / s)         # cumulative sum of softmax increments (each > 0, sum 1)
    w[-1] = 1.0                           # exact endpoint despite float rounding
    return tuple(w)


def _sample_warp(rng: random.Random) -> tuple:
    """Draw one human velocity warp from the logit PCA model -- strictly increasing, S(0)=0, S(1)=1."""
    z = list(_WARP_LOGIT_MEAN)
    for comp, sd in zip(_WARP_LOGIT_COMPS, _WARP_LOGIT_WSTD):
        a = rng.gauss(0.0, sd)
        z = [zi + a * ci for zi, ci in zip(z, comp)]
    return _warp_from_logits(z)


_WARP_MEAN = _warp_from_logits(list(_WARP_LOGIT_MEAN))   # the no-noise average warp (default)


def _human_warp(tau: float, curve: tuple = _WARP_MEAN) -> float:
    if tau <= 0.0:
        return 0.0
    if tau >= 1.0:
        return 1.0
    n = len(curve) - 1
    i = int(tau * n)
    f = tau * n - i
    return curve[i] + f * (curve[i + 1] - curve[i])


def _bezier(p0: Point, c1: Point, c2: Point, p1: Point, t: float) -> Point:
    u = 1 - t
    a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
    return (a * p0[0] + b * c1[0] + c * c2[0] + d * p1[0],
            a * p0[1] + b * c1[1] + c * c2[1] + d * p1[1])


def sample_params(rng: random.Random) -> dict:
    """One draw of per-move human parameters. Replace these ranges with corpus-fit distributions."""
    return {
        # curvature: corpus reaches bow by ~0.26 of chord on average (max ~0.6). A cubic reaches ~0.75
        # of its control offset, so curve ~0.35 gives ~0.26; eased down for long moves in _segment.
        "curve": rng.uniform(0.10, 0.55),
        "warp": _sample_warp(rng),             # a per-move human velocity warp sampled from the PCA model
        "dt_mean": rng.uniform(11.0, 17.0),    # ms between samples (~60-90 Hz browser pointer stream)
        "dt_std": rng.uniform(2.5, 5.0),
        "p_overshoot": 0.7,
        "fitts_a": rng.uniform(0.06, 0.12),
        "fitts_b": rng.uniform(0.10, 0.16),
    }


def _fit(bx: float, by: float, dx: float, dy: float, m: float, w: float, h: float) -> float:
    """Largest magnitude <= m with (bx,by)+(dx,dy)*mag inside [0,w]x[0,h] (base assumed in box)."""
    lo = m
    if dx > 1e-9:
        lo = min(lo, (w - bx) / dx)
    elif dx < -1e-9:
        lo = min(lo, -bx / dx)
    if dy > 1e-9:
        lo = min(lo, (h - by) / dy)
    elif dy < -1e-9:
        lo = min(lo, -by / dy)
    return max(0.0, lo)


def _segment(start: Point, end: Point, rng: random.Random, target_w: float, p: dict,
             curve: float, mt_cap: float | None = None, bound: Point | None = None,
             warp: tuple | None = None) -> List[Step]:
    x0, y0 = start
    x1, y1 = end
    D = math.hypot(x1 - x0, y1 - y0)
    if not (math.isfinite(D) and all(math.isfinite(v) for v in (x0, y0, x1, y1))):
        raise ValueError("non-finite coordinate")
    if D < 1.5:
        return [(x1, y1, max(1.0, rng.gauss(p["dt_mean"], p["dt_std"])))]
    MT = (p["fitts_a"] + p["fitts_b"] * math.log2(D / max(target_w, 6.0) + 1)) * rng.uniform(0.85, 1.25)
    MT = min(max(MT, 0.10), 1.6)
    if mt_cap is not None:
        MT = min(MT, mt_cap)
    ux, uy = (x1 - x0) / D, (y1 - y0) / D
    pxn, pyn = -uy, ux
    # less relative curvature over long moves (human reaches get more direct far out); keeps big bows
    # off a typical screen before the bound clamp even applies.
    off = D * curve * min(1.0, 220.0 / D)
    # one-sided bow (C-curve, as a simple human reach is), independent magnitudes with a floor --
    # never dead straight, and not an S-curve that is chord-straight despite bending.
    side = rng.choice((-1, 1))
    s1 = side * rng.uniform(0.45, 1.0)
    s2 = side * rng.uniform(0.45, 1.0)
    bx1, by1 = x0 + ux * D * 0.3, y0 + uy * D * 0.3
    bx2, by2 = x0 + ux * D * 0.7, y0 + uy * D * 0.7
    if bound is not None:                 # shrink the bow so both control points stay in the viewport
        w, h = bound
        off = min(off, _fit(bx1, by1, pxn * s1, pyn * s1, off, w, h),
                  _fit(bx2, by2, pxn * s2, pyn * s2, off, w, h))
    c1 = (bx1 + pxn * off * s1, by1 + pyn * off * s1)
    c2 = (bx2 + pxn * off * s2, by2 + pyn * off * s2)
    # arc-length table: map warped progress to DISTANCE along the curve, so the velocity profile holds
    # regardless of curvature (the Bezier parameter itself is not proportional to arc length).
    seg_n = 40
    cx, cy = x0, y0
    cum = [0.0]
    for i in range(1, seg_n + 1):
        qx, qy = _bezier((x0, y0), c1, c2, (x1, y1), i / seg_n)
        cum.append(cum[-1] + math.hypot(qx - cx, qy - cy))
        cx, cy = qx, qy
    total = cum[-1] or 1e-9

    def _t_at(frac: float) -> float:
        tgt = frac * total
        for i in range(1, seg_n + 1):
            if cum[i] >= tgt:
                d = cum[i] - cum[i - 1] or 1e-9
                return (i - 1 + (tgt - cum[i - 1]) / d) / seg_n
        return 1.0

    warp = warp if warp is not None else p.get("warp", _WARP_MEAN)
    out: List[Step] = []
    t = 0.0
    while True:
        tau = min(t / MT, 1.0)
        bx, by = _bezier((x0, y0), c1, c2, (x1, y1), _t_at(_human_warp(tau, warp)))
        dt = max(1.0, rng.gauss(p["dt_mean"], p["dt_std"]))
        out.append((bx, by, dt))
        if tau >= 1.0:
            break
        t += dt / 1000.0
    return out


def human_path(start: Point, end: Point, *, rng: random.Random | None = None,
               target_w: float = 40.0, params: dict | None = None,
               allow_overshoot: bool = True, bound: Point | None = None,
               library: list | None = None) -> List[Step]:
    """A human (x, y, dt_ms) trajectory from start to end. target_w = clickable width (Fitts).
    bound=(w,h): keep bows (and the overshoot point) inside the viewport, so the dispatch clamp never
    straightens a path along an edge. library: if a captured real-trace library is given, REPLAY a real
    human reach (warped to this start/end) instead of the parametric model -- measured markedly closer to
    real motion than the parametric model (see own_stack/replay_validate.py, needs a corpus). Coordinates
    are floats; the caller rounds/clamps at dispatch."""
    rng = rng or random
    if library:
        return replay_path(start, end, rng=rng, library=library, target_w=target_w, bound=bound)
    p = params or sample_params(rng)
    x0, y0 = start
    x1, y1 = end
    D = math.hypot(x1 - x0, y1 - y0)
    if not math.isfinite(D):
        raise ValueError("non-finite distance")
    if allow_overshoot and D > 40 and rng.random() < p["p_overshoot"]:
        ux, uy = (x1 - x0) / D, (y1 - y0) / D
        over = min(D * rng.uniform(0.03, 0.16), 90.0)   # small: a human lands just past, not way past
        aim = (x1 + ux * over, y1 + uy * over)
        if bound is not None:
            aim = (min(max(aim[0], 0.0), bound[0]), min(max(aim[1], 0.0), bound[1]))
        path = _segment(start, aim, rng, target_w, p, p["curve"], bound=bound)
        # short, bowed, off-axis correction back with its OWN fresh warp (not the primary move's shape)
        path += _segment(aim, end, rng, 8.0, p, 0.18, mt_cap=0.22, bound=bound, warp=_sample_warp(rng))
        return path
    return _segment(start, end, rng, target_w, p, p["curve"], bound=bound)


# --------------------------- replay mode: warp a captured real human reach --------------------------
def _normalize_trace(xs: list, ys: list, ts: list):
    """A captured reach -> (pts, frac): points normalized to start=origin, chord=1 along +x, and dt
    FRACTIONS (each gap / total, summing to 1). Fractions make the absolute time units irrelevant; the
    gaps are idle-capped first so a mid-reach pause is not replayed. Returns None for a degenerate or
    malformed reach. The normalization is scale+rotation+translation invariant, so one reach replays
    to any start/end; replay_path sets the absolute duration from Fitts' law for the real distance."""
    n = len(xs)
    if n < 6 or len(ys) != n or len(ts) != n:
        return None
    if not all(math.isfinite(v) for v in xs) or not all(math.isfinite(v) for v in ys) \
            or not all(math.isfinite(v) for v in ts):
        return None
    chord = math.hypot(xs[-1] - xs[0], ys[-1] - ys[0])
    if chord < 20.0:                       # a real reach, not jitter-in-place
        return None
    ux, uy = (xs[-1] - xs[0]) / chord, (ys[-1] - ys[0]) / chord
    pts = [(((x - xs[0]) * ux + (y - ys[0]) * uy) / chord,
            (-(x - xs[0]) * uy + (y - ys[0]) * ux) / chord) for x, y in zip(xs, ys)]
    # Quality envelope: a clean goal-directed reach stays near the start->end corridor. Keep overshoot
    # (nx up to 1.4) and real bows (|ny| up to 0.6); drop a "reach" that wandered far off the chord (a
    # tiny net chord with big travel -> huge normalized coords -> flies off-screen when replayed).
    if max(p[0] for p in pts) > 1.5 or min(p[0] for p in pts) < -0.25 or max(abs(p[1]) for p in pts) > 0.65:
        return None
    raw = []
    for i in range(n - 1):
        d = ts[i + 1] - ts[i]
        if d < 0:                          # time must not run backwards
            return None
        raw.append(min(d, 120.0))          # cap idle/outlier gaps (reaction time, a pause) out of the reach
    tot = sum(raw)
    if tot <= 0:
        return None
    return pts, [d / tot for d in raw]


def load_traces(path: str) -> list:
    """Load a captured trace library from a JSON file, OR from a directory (every *.json in it merged),
    each a list of reaches {"x":[...],"y":[...],"t":[...]} as own_stack/capture/record.html saves.
    Returns normalized entries; a bad file or entry is skipped (one malformed reach or file never
    discards the rest). An empty/missing path returns [] so the caller falls back to the parametric model."""
    import json
    import glob
    if os.path.isdir(path):
        files = sorted(glob.glob(os.path.join(glob.escape(path), "*.json")))   # escape [] in the path
    elif path and os.path.exists(path):
        files = [path]
    else:
        files = []
    lib = []
    for fp in files:
        try:
            with open(fp, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            continue
        if not isinstance(data, list):
            continue
        for r in data:
            try:
                nrm = _normalize_trace(r.get("x", []), r.get("y", []), r.get("t", [])) if isinstance(r, dict) else None
            except Exception:
                nrm = None
            if nrm:
                lib.append(nrm)
    return lib


def replay_path(start: Point, end: Point, *, rng: random.Random | None = None, library: list,
                target_w: float = 24.0, bound: Point | None = None) -> List[Step]:
    """Warp a randomly chosen real captured reach to go start->end: rotate/scale to the start->end
    vector, set the absolute duration from Fitts' law for THIS distance+target (so a reach captured at
    one distance isn't replayed at an implausible speed), clamp the bow to the viewport bound, and vary
    the bow magnitude + duration per replay so a reused reach is never identical. Returns (x,y,dt_ms)."""
    rng = rng or random
    x0, y0 = start
    x1, y1 = end
    if bound is not None:                      # a cursor can't move off-screen: clamp both ends into it
        x0 = min(max(x0, 0.0), bound[0]); y0 = min(max(y0, 0.0), bound[1])
        x1 = min(max(x1, 0.0), bound[0]); y1 = min(max(y1, 0.0), bound[1])
    D = math.hypot(x1 - x0, y1 - y0)
    if not math.isfinite(D):
        raise ValueError("non-finite distance")
    if D < 1.5 or not library:
        return [(float(x1), float(y1), max(1.0, rng.gauss(13.0, 3.0)))]
    pts, frac = rng.choice(library)
    mt = (rng.uniform(0.06, 0.12) + rng.uniform(0.10, 0.16) * math.log2(D / max(target_w, 6.0) + 1))
    mt = min(max(mt, 0.10), 1.8) * 1000.0 * rng.uniform(0.9, 1.15)      # ms, per-replay duration wobble
    ang = math.atan2(y1 - y0, x1 - x0)
    ca, sa = math.cos(ang), math.sin(ang)
    lat = rng.uniform(0.82, 1.15)                                       # per-replay bow-magnitude wobble
    nx_lo, nx_hi = float("-inf"), float("inf")
    w = h = 0.0
    if bound is not None:
        w, h = bound
        # chord-axis cap: overshoot past the end / backtrack before the start piles AT the viewport edge,
        # never off-screen -- a real cursor stops at the edge, it can't leave the screen.
        nx_hi = 1.0 + _fit(x1, y1, ca, sa, 1e18, w, h) / D
        nx_lo = -_fit(x0, y0, -ca, -sa, 1e18, w, h) / D
    out: List[Step] = []
    for i, (nx, ny) in enumerate(pts):
        nxc = min(max(nx, nx_lo), nx_hi)
        bx, by = x0 + D * nxc * ca, y0 + D * nxc * sa       # base guaranteed inside the box
        off = D * ny * lat                                  # signed lateral offset along (-sa, ca)
        if bound is not None and off:                       # clamp THIS point's bow to ITS OWN room --
            sgn = 1.0 if off > 0 else -1.0                  # a shared shrink would flatten the whole curve
            off = sgn * min(abs(off), _fit(bx, by, -sa * sgn, ca * sgn, abs(off), w, h))
        wx = bx - off * sa
        wy = by + off * ca
        dt = frac[i] * mt if i < len(frac) else max(1.0, rng.gauss(13.0, 3.0))
        out.append((wx, wy, max(1.0, dt)))
    out[-1] = (float(x1), float(y1), out[-1][2])     # land exactly on target
    return out


def scroll_plan(rng: random.Random | None = None, bursts: int | None = None) -> List[Tuple[int, float]]:
    """A human reading-scroll as a list of wheel events (deltaY_px, dt_ms_to_wait_after). Real wheel
    input is a burst of small ~one-notch (~100px) deltas with a short cadence, a reading pause between
    bursts, and the occasional short scroll-up -- NOT one 300-700px jump. deltaY 0 means a pause with no
    wheel event. Positive deltaY scrolls the page down."""
    rng = rng or random
    if bursts is None:
        bursts = rng.randint(2, 4)
    out: List[Tuple[int, float]] = []
    for b in range(bursts):
        if b:                                                    # reading pause BETWEEN bursts only
            out.append((0, rng.uniform(250, 900)))               # (no trailing pause -> no dead latency)
        for _ in range(rng.randint(2, 5)):                       # notches in this burst
            dy = -rng.randint(60, 110) if rng.random() < 0.06 else rng.randint(90, 130)
            out.append((dy, rng.uniform(16, 70)))                # inter-notch cadence
    return out


def key_delays(text: str, rng: random.Random | None = None) -> List[Tuple[float, float]]:
    """Per-character (dwell_ms, flight_ms): human keystroke dynamics. dwell = key hold (~75ms); flight =
    gap before this key is pressed (~110ms), longer when restarting after a space or punctuation, with an
    occasional think-pause. No typos/backspaces -- those would corrupt a real form field."""
    rng = rng or random
    out: List[Tuple[float, float]] = []
    for i, ch in enumerate(text):
        dwell = rng.uniform(55, 110)
        flight = 0.0 if i == 0 else rng.gauss(110, 35)
        if i:
            prev = text[i - 1]
            if prev in " \t":
                flight += rng.uniform(40, 160)          # restart after a word
            elif prev in ".,!?;:":
                flight += rng.uniform(60, 220)          # longer after punctuation
            if rng.random() < 0.04:
                flight += rng.uniform(250, 700)         # occasional think-pause
        out.append((max(20.0, dwell), max(0.0, flight)))
    return out


# US-QWERTY key map for realistic KeyboardEvent key/code/keyCode + shift. A real keyboard reports the
# physical code ("KeyA", "Digit2") and holds Shift for uppercase and shifted symbols; a synthetic typer
# that sends only the character leaves code/key empty and types "@" with no Shift -- exactly what
# behavioural detectors (deviceandbrowserinfo/Castle: numSuspiciousKeyEvents, typeAtWithModifier) flag.
_SHIFT_SYMBOLS = {'!': ('Digit1', 49), '@': ('Digit2', 50), '#': ('Digit3', 51), '$': ('Digit4', 52),
                  '%': ('Digit5', 53), '^': ('Digit6', 54), '&': ('Digit7', 55), '*': ('Digit8', 56),
                  '(': ('Digit9', 57), ')': ('Digit0', 48), '_': ('Minus', 189), '+': ('Equal', 187),
                  '{': ('BracketLeft', 219), '}': ('BracketRight', 221), '|': ('Backslash', 220),
                  ':': ('Semicolon', 186), '"': ('Quote', 222), '<': ('Comma', 188), '>': ('Period', 190),
                  '?': ('Slash', 191), '~': ('Backquote', 192)}
_UNSHIFT_PUNCT = {'-': ('Minus', 189), '=': ('Equal', 187), '[': ('BracketLeft', 219),
                  ']': ('BracketRight', 221), '\\': ('Backslash', 220), ';': ('Semicolon', 186),
                  "'": ('Quote', 222), ',': ('Comma', 188), '.': ('Period', 190), '/': ('Slash', 191),
                  '`': ('Backquote', 192), ' ': ('Space', 32)}


def key_event(ch: str) -> Tuple[str, int, bool]:
    """(code, windowsVirtualKeyCode, shift) for one character on a US-QWERTY layout, so a CDP key event
    carries a real physical code and holds Shift for uppercase / shifted symbols. Unknown characters ->
    ('', 0, ch.isupper()): still safe, because the dispatched `key` is the character itself, so the event
    is never the empty-key+empty-code synthetic tell -- only code is unknown."""
    if ch.isascii() and ch.isalpha():
        return 'Key' + ch.upper(), ord(ch.upper()), ch.isupper()
    if ch in "0123456789":                       # ASCII digits only (ch.isdigit() accepts '²','٣' etc.)
        return 'Digit' + ch, ord(ch), False
    if ch in _SHIFT_SYMBOLS:
        code, vk = _SHIFT_SYMBOLS[ch]
        return code, vk, True
    if ch in _UNSHIFT_PUNCT:
        code, vk = _UNSHIFT_PUNCT[ch]
        return code, vk, False
    return '', 0, ch.isupper()


# --------------------------------------------------------------------------------------------------
def bot_score(trace: List[Step]) -> Tuple[float, dict]:
    """ROUGH dev smoke oracle in [0 human .. 1 bot] from motion features. Easily fooled (a noisy
    straight line or random teleports can score low); it is NOT a detector and NOT the acceptance
    test -- feature-distribution comparison against a real corpus / a live gate is. Used only to keep
    the self-check honest and to sanity-watch the generator."""
    n = len(trace)
    if n < 4:
        return 0.0, {"n": n, "reason": "too short to judge"}   # a legit tiny move is not a bot
    xs = [s[0] for s in trace]
    ys = [s[1] for s in trace]
    dts = [s[2] for s in trace]
    seg = [math.hypot(xs[i + 1] - xs[i], ys[i + 1] - ys[i]) for i in range(n - 1)]
    pathlen = sum(seg) or 1e-9
    chord = math.hypot(xs[-1] - xs[0], ys[-1] - ys[0])
    straightness = chord / pathlen
    vel = [seg[i] / (dts[i] / 1000.0) for i in range(n - 1) if dts[i] > 0]
    vcv = _cv(vel)
    dtcv = _cv(dts)
    turns = _direction_changes(xs, ys)
    peak_t = (vel.index(max(vel)) / (len(vel) - 1)) if len(vel) > 1 else 0.5
    scv = _cv(seg)

    score = 0.0
    if straightness > 0.999:
        score += 0.30                      # dead straight = scripted
    elif straightness > 0.99:
        score += 0.12
    if straightness < 0.15:
        score += 0.20                      # degenerate loop (corpus reaches reach ~0.27, so 0.3+ is human)
    if vcv < 0.15:
        score += 0.25
    elif vcv < 0.30:
        score += 0.08
    if dtcv < 0.03:
        score += 0.20
    if turns == 0:
        score += 0.15
    if peak_t > 0.85:                      # peak speed at the very end (humans peak early ~0.1-0.4)
        score += 0.15
    if seg and max(seg) / pathlen > 0.5:   # one giant jump then a crawl = a teleport, not a reach
        score += 0.20
    if scv < 0.10:                         # near-uniform steps (constant-speed interpolation)
        score += 0.10
    score = min(1.0, score)
    return score, {"n": n, "straightness": round(straightness, 4), "vel_cv": round(vcv, 3),
                   "dt_cv": round(dtcv, 3), "dir_changes": turns, "peak_vel_t": round(peak_t, 3),
                   "step_cv": round(scv, 3)}


def _cv(v: List[float]) -> float:
    if len(v) < 2:
        return 0.0
    m = sum(v) / len(v)
    if m == 0:
        return 0.0
    var = sum((x - m) ** 2 for x in v) / len(v)
    return math.sqrt(var) / abs(m)


def _direction_changes(xs: List[float], ys: List[float]) -> int:
    angs = []
    for i in range(len(xs) - 1):
        dx, dy = xs[i + 1] - xs[i], ys[i + 1] - ys[i]
        if dx or dy:
            angs.append(math.atan2(dy, dx))
    c = 0
    for i in range(len(angs) - 1):
        d = abs(angs[i + 1] - angs[i])
        d = min(d, 2 * math.pi - d)
        if d > 0.12:
            c += 1
    return c


def _demo() -> None:
    # straight, constant speed, constant dt -> must read bot-like
    bot = [(100 + 10 * i, 100 + 6 * i, 20.0) for i in range(40)]
    bs, bf = bot_score(bot)
    print("bot  :", round(bs, 2), bf)
    assert bs >= 0.70, bs

    # sampled warps are valid AND non-degenerate: start 0, end 1, STRICTLY increasing (no flat/dead-stop),
    # and never reach 1 before the end (no arrive-early-then-sit tell). Guaranteed by softmax increments.
    for seed in range(500):
        w = _sample_warp(random.Random(seed))
        assert w[0] == 0.0 and abs(w[-1] - 1.0) < 1e-9, (seed, w[0], w[-1])
        assert all(w[i + 1] > w[i] for i in range(len(w) - 1)), (seed, w)      # strictly increasing
        assert w[-2] < 1.0 - 1e-6, (seed, w)                                   # not saturated before the end

    # replay mode: starts exactly at start (no jump), lands exactly on target, finite, positive dt;
    # idle gaps and malformed reaches are rejected; a warped bow stays inside the viewport bound.
    lib = [_normalize_trace([0, 10, 25, 45, 70, 100], [0, 8, 12, 12, 7, 0], [0, 18, 40, 62, 82, 100])]
    assert lib[0] is not None
    assert abs(sum(lib[0][1]) - 1.0) < 1e-9                                   # dt fractions sum to 1
    rp = replay_path((200, 200), (500, 340), rng=random.Random(3), library=lib, target_w=30, bound=(1280, 720))
    assert rp[0][0] == 200.0 and rp[0][1] == 200.0, rp[0]                     # no start teleport
    assert rp[-1][0] == 500.0 and rp[-1][1] == 340.0, rp[-1]                  # lands on target
    assert all(math.isfinite(x) and math.isfinite(y) and 0 < dt <= 300 for x, y, dt in rp)
    # a long edge move stays on-screen (bow clamped to bound), not slid along the edge
    edge = replay_path((40, 8), (1240, 8), rng=random.Random(1), library=lib, target_w=30, bound=(1280, 720))
    assert all(0 <= x <= 1280 and 0 <= y <= 720 for x, y, _ in edge), "replay bow left the viewport"
    # chord cap: a reach that overshoots the end AND backtracks before the start, replayed toward a corner,
    # stays on-screen yet keeps a bow (the per-point clamp must not flatten it to a dead-straight line)
    ov = [_normalize_trace([-30, 40, 120, 210, 300, 330, 300], [0, 40, 55, 50, 20, 6, 0],
                           [0, 20, 45, 70, 95, 110, 130])]
    assert ov[0] is not None
    for sd in range(60):
        cp = replay_path((1270, 712), (20, 12), rng=random.Random(sd), library=ov, target_w=24, bound=(1280, 720))
        assert all(-0.5 <= x <= 1280.5 and -0.5 <= y <= 720.5 for x, y, _ in cp), (sd, "chord-cap leak")
    # not collinear: for an interior-friendly move the replayed bow has real lateral spread
    mid = replay_path((300, 360), (980, 360), rng=random.Random(2), library=lib, target_w=30, bound=(1280, 720))
    assert max(abs(y - 360) for _, y, _ in mid) > 3.0, "replay bow was flattened to a straight line"
    assert _normalize_trace([0, 1, 2], [0, 1, 2], [0, 1, 2]) is None          # too few points rejected
    assert _normalize_trace([0, 5], [0], [0, 5]) is None                      # length mismatch rejected
    assert _normalize_trace([0, 1, 2, 3, 4, 5], [0]*6, [0, 1, 2, 3, 4, 5]) is None  # chord too small
    # load_traces: merges every *.json in a directory; empty/missing path -> [] (parametric fallback)
    import tempfile, json as _json
    reach = [{"x": [0, 10, 25, 45, 70, 100], "y": [0, 8, 12, 12, 7, 0], "t": [0, 18, 40, 62, 82, 100]}]
    with tempfile.TemporaryDirectory() as _d:
        for nm in ("a.json", "b.json"):
            with open(os.path.join(_d, nm), "w", encoding="utf-8") as fh:
                _json.dump(reach, fh)
        with open(os.path.join(_d, "bad.json"), "w", encoding="utf-8") as fh:
            fh.write("{not json")                       # a broken file must not sink the rest
        assert len(load_traces(_d)) == 2, "dir merge"
    assert load_traces("") == [] and load_traces(os.path.join(_d, "gone")) == []
    # scroll plan: human notch-sized wheel events with reading pauses; net-downward is a DISTRIBUTION
    # property (a human may scroll up sometimes), so check it over many seeds, not one lucky seed.
    pl = scroll_plan(random.Random(0))
    assert len(pl) >= 4
    assert all(abs(dy) <= 140 for dy, _ in pl), "wheel delta too big (not a human notch)"
    assert any(dy == 0 for dy, _ in pl) and all(dt > 0 for _, dt in pl), "needs reading pauses, positive dt"
    nets = [sum(dy for dy, _ in scroll_plan(random.Random(s))) for s in range(400)]
    assert sum(n > 0 for n in nets) >= 396, "almost every reading-scroll should net downward"
    assert sum(nets) / len(nets) > 300, "mean reading-scroll clearly downward"
    # keystroke dynamics: one (dwell, flight) per char, first flight 0, all finite and human-sized
    kd = key_delays("Hi there. Go now", random.Random(0))
    assert len(kd) == len("Hi there. Go now")
    assert kd[0][1] == 0.0 and all(d >= 20 and f >= 0 and math.isfinite(d) and math.isfinite(f) for d, f in kd)
    md = sum(d for d, _ in kd) / len(kd); mf = sum(f for _, f in kd[1:]) / (len(kd) - 1)
    assert 40 < md < 140 and 60 < mf < 450, (md, mf)      # dwell/flight in plausible human ranges

    # key_event: real physical code + Shift for uppercase & shifted symbols -- the exact things a
    # behavioural detector checks (empty key/code, and '@' typed without Shift).
    assert key_event('a') == ('KeyA', 65, False)
    assert key_event('T') == ('KeyT', 84, True)           # uppercase holds Shift
    assert key_event('5') == ('Digit5', 53, False)
    assert key_event('@') == ('Digit2', 50, True)         # '@' = Shift+2 on US layout
    assert key_event('!') == ('Digit1', 49, True)
    assert key_event('.') == ('Period', 190, False)
    assert key_event(' ') == ('Space', 32, False)
    _c, _v, _s = key_event('\u20ac')                      # unknown char: empty code, but `key` (the char)
    assert _c == '' and _v == 0                            # is still dispatched -> not the empty-key tell
    assert key_event('\u00b2') == ('', 0, False)          # '²' is .isdigit() but NOT an ASCII digit key
    assert key_event('\u0663') == ('', 0, False)          # Arabic-Indic '٣' likewise -> no bogus 'Digit' code

    # our move over several seeds: human-shaped (curved, early velocity peak), finite, usable.
    # Measured Balabit corpus (fit_warp_pca.py / the scratchpad parsers): straightness median ~0.83 over
    # all movements, mean ~0.68 over click-terminated reaches; velocity peaks EARLY (ballistic launch),
    # not at the symmetric 0.5. (peak_vel_t here is a raw-argmax on a dense noisy trace, so it reads very
    # early ~0.03-0.2; the smoothed/resampled human median is ~0.29 -- same shape, different estimator.)
    peaks = []
    straights = []
    for seed in range(40):
        rng = random.Random(seed)
        hp = human_path((100, 100), (490, 334), rng=rng, target_w=30)
        hs, hf = bot_score(hp)
        if seed == 0:
            print("human:", round(hs, 2), hf, "points=", len(hp))
        assert hs <= 0.35, (seed, hs, hf)                                        # passes the rough oracle
        assert 0.20 < hf["straightness"] < 0.999, (seed, hf["straightness"])     # curved, never dead-straight
        assert 0.0 <= hf["peak_vel_t"] <= 0.85, (seed, hf["peak_vel_t"])         # early/ballistic launch
        assert all(math.isfinite(x) and math.isfinite(y) and dt > 0 for x, y, dt in hp)
        peaks.append(hf["peak_vel_t"])
        straights.append(hf["straightness"])
    mean_straight = sum(straights) / len(straights)
    mean_peak = sum(peaks) / len(peaks)
    print(f"over 40 seeds: straightness mean={mean_straight:.3f}  peak_vel_t mean={mean_peak:.3f}")
    assert 0.50 <= mean_straight <= 0.95, mean_straight                          # human spread (corpus ~0.68)
    assert 0.02 <= mean_peak <= 0.40, mean_peak                                  # early-peaked like a human

    # finite-guard: non-finite input raises, never loops forever
    for bad in (float("nan"), float("inf")):
        try:
            human_path((0, 0), (bad, 10))
            raise AssertionError("expected ValueError on non-finite input")
        except ValueError:
            pass
    print("OK")


if __name__ == "__main__":
    _demo()
