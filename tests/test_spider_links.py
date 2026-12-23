from acs import spider


def test_links_resolve_against_the_folder_and_skip_assets():
    html = ('<link href="style.css"><a href="arguments/">A</a> <a class=x href="a/">B</a>'
            '<a href="/logo.png">img</a><a href="https://other.example/x">o</a><a href="arguments">same</a>')
    assert spider._extract_links(html, "https://d.example/docs/commands/", "d.example") == [
        "https://d.example/docs/commands/arguments/", "https://d.example/docs/commands/a/"]


def test_unquoted_links_are_found_and_scope_filters_apply():
    assert spider._extract_links("<a class=md href=../bug/>x</a>", "https://d.example/c/add/", "d.example") == ["https://d.example/c/bug/"]
    links = ["https://d.example/docs/a", "https://d.example/blog/b"]
    assert spider._scoped(links, ["/docs/"], None) == links[:1]
    assert spider._scoped(links, None, ["/docs/"]) == links[1:]


def test_map_drops_archive_only_html_copies():
    from acs.layers.endpoints_layer import _old_copies
    live = {"https://d.example/g/theming/", "https://d.example/g/real.html"}
    found = live | {"https://d.example/g/theming.html", "https://d.example/g/theming/index.html", "https://d.example/g/other.html"}
    assert _old_copies(found, live) == {"https://d.example/g/theming.html", "https://d.example/g/theming/index.html"}
