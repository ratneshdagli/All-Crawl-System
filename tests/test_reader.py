from acs import reader, router
from acs.models import CrawlResult

PAGE = ("<title>t</title><body><nav><ul><li><a href=/a>Home</a></li> | <li><a href=/b>About us</a></li></ul></nav>"
        "<main><h1>Cats</h1><p>Cats sleep for <a href=/sleep>sixteen hours</a> a day, which is more than most animals.</p>"
        "<ul><li>They purr when content and sometimes when hurt.</li></ul>"
        "<table><tr><th>Breed</th><th>Weight</th></tr><tr><td>Siamese</td><td>4 kg</td></tr></table>"
        "<pre>a = 1\nb = 2</pre></main><footer>Copyright 2026 Example Ltd. All rights reserved.</footer></body>")


def _page(html, task):
    return CrawlResult(url="https://example.com/cats", task=task, success=True, layer="httpx", html=html)


def test_a_view_keeps_links_tables_and_code_and_drops_the_rest():
    page = reader.read(PAGE, "https://example.com/cats")
    chosen = [not t.startswith(("Home", "About", "Copyright", "4 kg")) for t in page["texts"]]
    got = router._to_markdown(reader.view(page, chosen), PAGE, "https://example.com/cats")
    assert "[sixteen hours](https://example.com/sleep)" in got and "a = 1\nb = 2" in got and got.startswith("# Cats")
    assert "| Siamese | 4 kg |" in got                  # its cell was not chosen: the row is still shown whole
    assert "About us" not in got and "Copyright" not in got and "|\n\n|" not in got


def test_markdown_uses_the_reader_and_drops_menus():
    got = router._postprocess_markdown(_page(PAGE, "markdown"))
    assert got.layer == "httpx+reader" and "sixteen hours" in got.html
    assert "About us" not in got.html and "Copyright" not in got.html


def test_text_has_no_heading_marks_and_keeps_every_post():
    posts = "".join(f"<div class='post'><p>Post number {i}: " + "words about the split voice " * 25 + "</p></div>"
                    for i in range(12))
    got = router._postprocess_text(_page(f"<body><nav>menu</nav><main><h2>Voices</h2>{posts}</main></body>", "text"))
    assert "Post number 11" in got.html and "## " not in got.html and "menu" not in got.html


def test_blocks_and_their_places_line_up():
    d = reader.describe(PAGE, "https://example.com/cats", keep=True)
    assert len(d["texts"]) == len(d["pieces"]) == len(d["X"]) and all(len(x) == len(d["X"][0]) for x in d["X"])


def test_nothing_to_read_leaves_the_page_to_the_older_path():
    assert router._read(_page("<html><body><script>var a=1;</script></body></html>", "text"), False) is None


def test_code_keeps_its_spaces_and_layout_tables_are_not_drawn():
    html = ("<body><table><tr><td></td><td><table><tr><td><img src=v.gif></td><td><p>A reply that says something "
            "about the subject at hand, at length.</p></td></tr></table></td></tr></table>"
            "<pre><span>pip</span><span> </span><span>install</span><span> </span><span>httpx</span></pre></body>")
    page = reader.describe(html, keep=True)
    page["words"] = [len(x.split()) for x in page["texts"]]
    got = router._to_markdown(reader.view(page, [True] * len(page["texts"])), html, "https://example.com/")
    assert "pip install httpx" in got and "|" not in got


def _shop():
    posts = "".join(f"<div class='post'><p>Customer {i} says the walking shoes fit well and last a long time.</p></div>"
                    for i in range(8))
    other = ("<aside><h3>Delivery</h3><p>Orders to Pune arrive within four working days by road courier from the "
             "Mumbai warehouse, and cost ninety rupees.</p></aside>")
    return f"<html><body><main><h1>Shoe reviews</h1>{posts}</main>{other}</body></html>"


def test_a_question_searches_the_whole_page_and_names_missing_words():
    got = router._read(_page(_shop(), "markdown"), True, question="How long does delivery to Pune take, by zeppelin?")
    assert "four working days" in got.html and any("zeppelin" in n for n in got.escalation_log)


def test_what_is_left_out_is_listed_and_can_be_opened():
    page = reader.read(PAGE.replace("Copyright 2026 Example Ltd. All rights reserved.",
                                    "Copyright 2026 Example Ltd. All rights reserved. Terms of use and privacy policy apply."),
                       "https://example.com/cats", every=True)
    page["chosen"] = [t.startswith(("Cats", "Breed")) for t in page["texts"]]
    left = reader.parts(page)
    assert left and all(not page["chosen"][i] for ids in left for i in ids)
    assert any("Copyright 2026" in reader.label(page, ids) for ids in left)


def test_a_part_that_does_not_exist_is_said_plainly():
    got = router._read(_page(_shop(), "text"), False, part=99)
    assert got is None or any("part 99" in n for n in got.escalation_log)


def test_a_title_the_extractor_left_out_is_put_back():
    body = "First paragraph of the piece.\n\n" + "More text. " * 60 + "\n\nWe call this Responsive Web Design."
    assert router._with_title(body, "<h1>Responsive Web Design</h1>", "# ").startswith("# Responsive Web Design\n")
    assert router._with_title("# Responsive Web Design\n\n" + body, "<h1>Responsive Web Design</h1>", "# ").count("# ") == 1
    assert router._with_title(body, "<title>A visit to the museum - City Museum</title>").startswith("A visit to the museum\n")
    assert router._with_title(body, "<p>no title anywhere</p>") == body


def test_one_download_serves_text_markdown_and_the_whole_page(monkeypatch):
    import asyncio
    from acs.models import CrawlRequest
    fetched = []

    async def chain(req):
        fetched.append(req.task)
        return CrawlResult(url=req.url, task=req.task, success=True, layer="curl_cffi", status_code=200,
                           html="<html><body><article><h1>Kettle</h1><p>" + "A steel kettle. " * 40 + "</p></article></body></html>")

    monkeypatch.setattr(router, "_layer_chain", chain)
    url = "http://127.0.0.1:1/one-download"
    ask = lambda **kw: asyncio.run(router.run(CrawlRequest(url=url, allow_private=True, **kw)))
    a, b, c = ask(task="markdown"), ask(task="text"), ask(task="markdown", main_content=False)
    assert fetched == ["markdown"] and (a.task, b.task) == ("markdown", "text")
    assert "steel kettle" in b.html and "steel kettle" in c.html and b.cached and not a.cached


def test_a_flush_or_a_no_cookie_request_never_gets_the_old_download():
    from acs.models import CrawlRequest
    a, b = CrawlRequest(url="https://x.test/", use_cookies=True), CrawlRequest(url="https://x.test/", use_cookies=False)
    assert router._cache_key(a) != router._cache_key(b)
    router._raw_cache["k"] = 1
    import asyncio
    from acs import server
    asyncio.run(server.clear_cache())
    assert not router._raw_cache


def test_a_title_in_a_script_is_ignored_and_punctuation_does_not_double_it():
    body = "# Ben’s guide\n\n" + "Text. " * 40
    assert router._with_title(body, "<h1>Ben's guide</h1>") == body
    assert router._title_of("<script>x='<h1>{{ name }}</h1>'</script><title>Real one</title>") == "Real one"
