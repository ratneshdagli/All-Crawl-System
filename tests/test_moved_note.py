import acs  # noqa: F401  (must come first: loads .env and the socket fix)
from acs.router import _moved_note


def test_redirects_to_home_or_login_are_flagged():
    for asked, final in [("https://a.com/products/123", "https://a.com/"), ("https://a.com/x/y", "https://a.com/en-us/"),
                         ("https://a.com/settings", "https://a.com/login?next=/settings"),
                         ("https://a.com/me", "https://auth.a.com/signin"), ("https://a.com/p/9", "https://a.com/404")]:
        assert _moved_note(asked, final), (asked, final)


def test_ordinary_redirects_are_not():
    for asked, final in [("http://a.com/p", "https://www.a.com/p/"), ("https://a.com/", "https://a.com/en/"),
                         ("https://a.com/index.html", "https://a.com/"), ("https://a.com/en/", "https://a.com/"),
                         ("https://a.com/login", "https://a.com/signin"), ("https://a.com/a/b", "https://b.com/c/d"),
                         ("https://a.com/go/1", "https://a.com/?item=1"), ("https://a.com/p", None),
                         ("https://a.com/p/1", "https://a.com/#!/p/1"), ("https://bit.ly/3abc", "https://example.org/"),
                         ("https://a.com/pricing", "https://pricing.a.com/"), ("https://a.com/a", "https://a.com/blog/sign-in-with-apple-guide"),
                         ("https://a.com/w", "https://a.com/wiki/Sign-in"), ("https://a.com/d", "https://a.com/docs/authorize"),
                         ("https://a.com/docs/how-to-sign-in-safely", "https://a.com/docs/how-to-sign-in-safely")]:
        assert _moved_note(asked, final) is None, (asked, final)
