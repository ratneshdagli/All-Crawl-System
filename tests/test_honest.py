import acs  # noqa: F401  (loads .env and the socket fix first)
from acs import router
from acs.utils.detect import is_bot_challenge


def test_block_pages_are_recognised():
    anubis = ('<title>Making sure you&#39;re not a bot!</title><link href="/.within.website/x/xess/xess.css">'
              '<img src="data:image/gif;base64,' + "A" * 90_000 + '"><p>Click the Circle</p>')
    assert is_bot_challenge(anubis)
    assert is_bot_challenge("<h1>IP Address Blocked</h1>")
    assert not is_bot_challenge("<p>How two-step security verification works.</p><p>" + "word " * 700 + "</p>")


def test_markdown_links_are_absolute_and_inline_images_dropped():
    html = ('<base href="/docs/"><a href="a.html">A</a> <a href="/b">B</a> <a href="#c">C</a> '
            '<a href="mailto:x@y.z">M</a> <img alt="p" src="data:image/png;base64,AAAA">')
    md = router._to_markdown(html, html, "https://example.com/x/y")
    assert "(https://example.com/docs/a.html)" in md and "(https://example.com/b)" in md
    assert "(#c)" in md and "(mailto:x@y.z)" in md and "data:" not in md


def test_a_malformed_link_does_not_fail_the_page():
    assert "x" in router._to_markdown('<a href="//[">x</a>', "", "https://example.com/")


def test_a_cookie_banner_is_removed_before_extraction_but_the_page_is_not():
    page = ('<body class="has-cookie-banner"><div id="cookie-notice"><p>We use cookies.</p></div>'
            '<div class="consent-wrapper"><article><p>' + "The article itself. " * 40 + "</p></article></div></body>")
    cleaned = router._without_consent(page)
    assert "We use cookies" not in cleaned and "The article itself" in cleaned
