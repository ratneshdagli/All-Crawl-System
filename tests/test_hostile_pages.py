"""A page is untrusted: none of these may stall the text code, and normal pages must read as before."""
import re
import time

from acs.utils import content, detect


def _fast(fn, *args):
    start = time.perf_counter()
    out = fn(*args)
    assert time.perf_counter() - start < 3, "stalled on a hostile page"
    return out


def test_unclosed_tags_and_comments_do_not_stall():
    for unit in ("<", "<!--", "<script>", "<script ", "<svg>", "<nav>"):
        _fast(detect.content_confidence, unit * 40_000 + "application/ld+json>")
        _fast(detect.visible_lines, unit * 40_000)
        _fast(detect.llm_text, unit * 40_000)
        _fast(detect.content_confidence, unit * 40_000)


def test_crafted_link_does_not_stall():
    _fast(content._UNSAFE_LINK.sub, "", "](data:" + "(aaaaaaaa)" * 5_000)
    assert content._UNSAFE_LINK.sub("", "[x](javascript:f(a(b)c)) y") == "[x y"


def test_blocks_match_what_the_regex_matched():
    page = "<p>a</p><SCRIPT x='1'>no()</script ><!-- c --><svg><text>t</text></svg><style>never closed <b>kept</b>"
    old = re.sub(r"<(script|style|svg)\b[^>]*>.*?</\1\s*>", " ", page, flags=re.S | re.I)
    assert detect.Blocks("script|style|svg").sub(" ", page) == old
    assert detect.visible_lines(page) == "a\nt\nnever closed kept"


def test_opener_inside_a_broken_opener_is_still_removed():
    assert detect.visible_text("<style <script>secret()</script><p>ok</p>") == "ok"


def test_closing_tag_with_junk_still_ends_the_script():
    assert detect.visible_text("<script>bad()</script foo><p>ok</p>") == "ok"
    assert detect.visible_text("<script>a = '</script-x>'; b()</script><p>ok</p>") == "ok"
