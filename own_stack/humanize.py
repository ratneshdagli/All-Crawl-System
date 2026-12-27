"""Human mouse-motion generator + a rough offline motion smoke-scorer.

Why this exists: a probe (scratchpad) recorded pointer events in a stealth isolated world while
own_stack drove the mouse over CDP, and found Input.dispatchMouseEvent yields real, exact movementX/Y,
isTrusted:true, one dense event per dispatch. So DESIGN.md's old "CDP can't make real pointer telemetry"
is wrong for the DOM layer. What a behavioural gate (incolumitas / DataDome / Akamai) then scores is the
*trajectory*: curvature, the velocity profile, jerk, overshoot and event-timing jitter.

Model (motor-control literature, not one scraper blog):
  * minimum-jerk reach  s(tau) = 10 tau^3 - 15 tau^4 + 6 tau^5   -- the standard model of a human
    point-to-point reach (Flash & Hogan 1985); bell-shaped accelerate-then-decelerate speed.
  * Fitts's law         MT = a + b*log2(D/W + 1)                 -- reach duration vs distance/target.
  * cubic Bezier with perpendicular-offset control points        -- path bows gently off the straight line.
  * sample at a ~constant dt (jittered), position = min-jerk-warped Bezier param, so the SPATIAL step
    varies (small at the ends, large in the middle) as a real sampled trace does.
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
import random
from typing import List, Tuple

Point = Tuple[float, float]
Step = Tuple[float, float, float]   # (x, y, dt_ms to wait after this point)


def _minjerk(tau: float) -> float:
    return tau * tau * tau * (10 - 15 * tau + 6 * tau * tau)


def _bezier(p0: Point, c1: Point, c2: Point, p1: Point, t: float) -> Point:
    u = 1 - t
    a, b, c, d = u * u * u, 3 * u * u * t, 3 * u * t * t, t * t * t
    return (a * p0[0] + b * c1[0] + c * c2[0] + d * p1[0],
            a * p0[1] + b * c1[1] + c * c2[1] + d * p1[1])


def sample_params(rng: random.Random) -> dict:
    """One draw of per-move human parameters. Replace these ranges with corpus-fit distributions."""
    return {
        "curve": rng.uniform(0.07, 0.14),      # perpendicular control offset, fraction of distance
        "dt_mean": rng.uniform(11.0, 17.0),    # ms between samples (~60-90 Hz pointer stream)
        "dt_std": rng.uniform(2.5, 5.0),
        "p_overshoot": 0.6,
        "fitts_a": rng.uniform(0.06, 0.12),
        "fitts_b": rng.uniform(0.10, 0.16),
    }


def _segment(start: Point, end: Point, rng: random.Random, target_w: float, p: dict,
             curve: float, mt_cap: float | None = None) -> List[Step]:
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
    off = D * curve
    # one-sided bow (C-curve, as a simple human reach is) with a magnitude floor and independent
    # magnitudes -- never dead straight, and not an S-curve that is chord-straight despite bending
    side = rng.choice((-1, 1))
    s1 = side * rng.uniform(0.45, 1.0)
    s2 = side * rng.uniform(0.45, 1.0)
    c1 = (x0 + ux * D * 0.3 + pxn * off * s1, y0 + uy * D * 0.3 + pyn * off * s1)
    c2 = (x0 + ux * D * 0.7 + pxn * off * s2, y0 + uy * D * 0.7 + pyn * off * s2)
    out: List[Step] = []
    t = 0.0
    while True:
        tau = min(t / MT, 1.0)
        bx, by = _bezier((x0, y0), c1, c2, (x1, y1), _minjerk(tau))
        dt = max(1.0, rng.gauss(p["dt_mean"], p["dt_std"]))
        out.append((bx, by, dt))
        if tau >= 1.0:
            break
        t += dt / 1000.0
    return out


def human_path(start: Point, end: Point, *, rng: random.Random | None = None,
               target_w: float = 40.0, params: dict | None = None,
               allow_overshoot: bool = True) -> List[Step]:
    """A human (x, y, dt_ms) trajectory from start to end. target_w = clickable width (Fitts).
    Coordinates are floats; the caller rounds and clamps to the viewport at dispatch."""
    rng = rng or random
    p = params or sample_params(rng)
    x0, y0 = start
    x1, y1 = end
    D = math.hypot(x1 - x0, y1 - y0)
    if not math.isfinite(D):
        raise ValueError("non-finite distance")
    if allow_overshoot and D > 40 and rng.random() < p["p_overshoot"]:
        ux, uy = (x1 - x0) / D, (y1 - y0) / D
        over = rng.uniform(3, 14)
        aim = (x1 + ux * over, y1 + uy * over)
        path = _segment(start, aim, rng, target_w, p, p["curve"])
        # short, bowed, off-axis correction back -- not a second full Fitts reach on the chord
        path += _segment(aim, end, rng, 8.0, p, 0.18, mt_cap=0.13)
        return path
    return _segment(start, end, rng, target_w, p, p["curve"])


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
        score += 0.30
    elif straightness > 0.99:
        score += 0.12
    if straightness < 0.65:
        score += 0.25
    elif straightness < 0.80:
        score += 0.10
    if vcv < 0.15:
        score += 0.25
    elif vcv < 0.30:
        score += 0.08
    if dtcv < 0.03:
        score += 0.20
    if turns == 0:
        score += 0.15
    if not (0.2 <= peak_t <= 0.8):         # no bell: peak speed at an end, not the middle
        score += 0.15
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

    # our move over several seeds: must be human-shaped (curved, velocity bell near mid), finite, usable
    peaks = []
    straights = []
    for seed in range(30):
        rng = random.Random(seed)
        hp = human_path((100, 100), (490, 334), rng=rng, target_w=30)
        hs, hf = bot_score(hp)
        if seed == 0:
            print("human:", round(hs, 2), hf, "points=", len(hp))
        assert hs <= 0.30, (seed, hs, hf)                                        # passes the oracle
        assert 0.80 < hf["straightness"] < 0.999, (seed, hf["straightness"])     # never dead-straight
        assert 0.25 <= hf["peak_vel_t"] <= 0.75, (seed, hf["peak_vel_t"])        # velocity bell mid-move
        assert all(math.isfinite(x) and math.isfinite(y) and dt > 0 for x, y, dt in hp)
        peaks.append(hf["peak_vel_t"])
        straights.append(hf["straightness"])
    mean_straight = sum(straights) / len(straights)
    print(f"straightness over 30 seeds: mean={mean_straight:.3f}")
    assert 0.88 <= mean_straight <= 0.985, mean_straight                         # human central range

    # min-jerk signature: peak speed consistently near the middle (tight spread), unlike a bot's noise
    sd = _cv([p for p in peaks]) * (sum(peaks) / len(peaks))
    print(f"peak_vel_t over 30 seeds: mean={sum(peaks)/len(peaks):.2f} sd={sd:.3f}")
    assert sd < 0.12, sd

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
