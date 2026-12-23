import random
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "benchmarks"))
import score  # noqa: E402


def plain_window_scores(content, wanted):
    """The straightforward version of score.window_scores: score every window from scratch."""
    if not content or not wanted:
        return 0.0, 0.0, 0.0
    need, win, best = set(wanted), len(wanted), (0.0, 0.0)
    for i in range(max(len(content) - win + 1, 1)):
        have = set(Counter(content[i:i + win]))
        hit = len(need & have)
        r, p = hit / len(need), hit / max(len(have), 1)
        if r > best[0] or (abs(r - best[0]) < 1e-9 and p > best[1]):
            best = (r, p)
    r, p = best
    return r, p, 2 * p * r / (p + r) if p + r else 0.0


def test_fast_window_scores_match_the_plain_ones():
    rng = random.Random(1)
    for _ in range(300):
        content = [rng.choice("abcdefgh") for _ in range(rng.randrange(0, 40))]
        wanted = [rng.choice("abcdefghij") for _ in range(rng.randrange(0, 12))]
        assert score.window_scores(content, wanted) == plain_window_scores(content, wanted)


def test_a_page_counts_only_when_it_was_really_fetched():
    row = {"truth_text": "fresh pasta made daily", "lie_text": "home shop cart login"}
    good = score.quality(row, 200, None, "<p>fresh pasta made daily</p>", "fresh pasta made daily")
    assert good["success"] and good["cov50"] and not good["noise"]
    assert not score.quality(row, 403, None, "fresh pasta made daily", "fresh pasta made daily")["cov50"]
    assert not score.quality(row, 200, None, "access denied", "access denied")["success"]


def test_protected_needs_a_2xx_and_the_expected_text():
    assert score.protected("Scotch Plains", 200, "<h1>Scotch   plains</h1>")["passed"]
    assert not score.protected("Scotch Plains", 403, "Scotch Plains")["passed"]
    assert not score.protected("Scotch Plains", 200, "Just a moment")["passed"]


def test_percentile_is_nearest_rank():
    assert score.percentile([1, 2, 3, 4], .5) == 2
    assert score.percentile([1, 2, 3, 4], .95) == 4
    assert score.percentile([], .5) is None
