import acs  # noqa: F401  (must come first: loads .env and the socket fix)
from acs.utils.detect import is_bot_challenge, is_refusal_page

PAGE = "<html><head><title>{}</title></head><body><p>{}</p></body></html>"


def test_refusals_sent_as_200_are_not_the_page():
    for title, text in [("403 Forbidden", "nginx"), ("Site Unavailable", "Please try again after 12 hours."),
                        ("Shop", "Unfortunately we are unable to give you access to our site at this time."),
                        ("Hotel", "Something went wrong. Reference No. 18.7d09.17")]:
        assert is_bot_challenge(PAGE.format(title, text), 200), title


def test_real_pages_that_talk_about_refusals_stay():
    long_article = "Access was denied to many people that year. " * 100
    assert not is_refusal_page(PAGE.format("Access denied: a history", long_article))
    assert not is_refusal_page(PAGE.format("How to fix a 403 Forbidden error", "Check file permissions. " * 20))
    assert not is_refusal_page(PAGE.format("Docs", "If something went wrong, open an issue."))


def test_help_pages_and_api_replies_are_not_refusals():
    for title, text in [("403 Forbidden - HTTP | MDN", "The server understood the request. " * 60),
                        ("How to fix | Access denied error in MySQL", "Grant the user rights."),
                        ("Error codes", 'Response: {"incidentId": 7}. Copy the request ID from the headers.'),
                        ("Privacy", "If we are unable to give you access to your personal data, we say why."),
                        ("Product", "We're sorry, this product page is currently unavailable in your region."),
                        ("Product", "Something went wrong loading reviews. Quote reference number 4471.")]:
        assert not is_refusal_page(PAGE.format(title, text)), (title, text)


def test_broken_title_tags_do_not_stall():
    import time
    t0 = time.monotonic()
    is_refusal_page("<title>" * 20000)
    is_refusal_page("<title " * 20000)      # unclosed tags with a space: visible_text once took minutes
    assert time.monotonic() - t0 < 5
