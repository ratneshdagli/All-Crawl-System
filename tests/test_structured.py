import acs  # noqa: F401
from acs.structured import product


def test_json_ld_offer_is_read_with_its_source():
    html = ('<script type="application/ld+json">{"@graph":[{"@type":"Product","name":"Lamp","sku":"L-1","offers":'
            '{"@type":"Offer","price":"1.299,50","priceCurrency":"EUR","availability":"https://schema.org/OutOfStock"}}]}'
            '</script>')
    got = product(html)
    assert (got["price"], got["currency"], got["sku"], got["availability"]) == ("1299.50", "EUR", "L-1", "OutOfStock")
    assert got["sources"]["price"] == "json-ld"


def test_meta_tags_thousands_and_plain_pages():
    assert product('<meta property="product:price:amount" content="$1,299">')["price"] == "1299"
    assert product('<meta property="og:title" content="About us"><p>Hello</p>') == {}
    assert product('<button class="add-to-cart">Buy</button>') == {}      # a button alone is not a product page


def test_item_number_and_buy_button_when_nothing_is_declared():
    got = product('<link rel="canonical" href="https://www.amazon.de/Name/dp/B00CYG4J5U">'
                  '<input type="submit" id="add-to-cart-button">')
    assert got["sku"] == "B00CYG4J5U" and got["availability"] == "InStock" and got["sources"]["sku"] == "page"
