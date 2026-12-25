from acs.research import _best_passages


def test_keeps_the_opening_and_the_passage_that_answers():
    page = "\n".join(["Ada Lovelace"] + [f"Filler line {i} about gardens." for i in range(400)]
                     + ["She was born on 10 December 1815 in London."])
    out = _best_passages(page, "When was Ada Lovelace born?", 1000)
    assert out.startswith("Ada Lovelace") and "10 December 1815" in out and "[...]" in out and len(out) <= 1000


def test_short_or_unrelated_pages_are_left_as_they_start():
    assert _best_passages("short", "anything", 1000) == "short"
    assert _best_passages("abc " * 1000, "zebra", 100) == ("abc " * 1000)[:100]
    assert _best_passages("abc " * 10, "zebra", 0) == "abc " * 10
