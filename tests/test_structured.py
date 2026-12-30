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


def test_price_and_stock_read_from_the_page_text():
    from acs import structured
    page = ('<html><head><link rel="canonical" href="https://www.ebay.ie/itm/114532738197"></head><body>'
            '<div class="related"><span class="price">€1.00</span></div>'
            '<del class="price">€99.00</del><p class="price">€49.00</p>'
            '<div id="availability">Currently unavailable.</div></body></html>')
    out = product(page)
    assert out["price"] == "49.00" and out["availability"] == "OutOfStock" and out["sources"]["price"] == "page"
    # an article that mentions a price is not a product
    assert product('<html><body><p class="price">€49.00</p></body></html>') == {}


def test_several_prices_give_one_only_on_a_page_about_one_item():
    one = '<h1>Mug</h1><p>Free shipping over <b class="price">$50.00</b></p><span class="price">$12.00</span><button id="add-to-cart">Add</button><span class="price">$7.00</span>'
    assert product(one)["price"] == "12.00"
    tile = '<div><span class="price">$%s.00</span><button class="add-to-cart">Add</button></div>'
    assert "price" not in product("<h1>Laptops</h1>" + tile % 999 + tile % 499 + tile % 299)
    sized = '<h1>Mug</h1><span class="a-size-medium price">$5.00</span><button id="add-to-cart">Add</button>'
    assert product(sized)["price"] == "5.00"
    assert "price" not in product('<div class="size-xl"><span class="price">$5.00</span></div><button id="add-to-cart">Add</button>')
    link = '<div><span class="price">$%s.00</span><a class="add_to_cart_button">Add</a><span class="stock">In stock</span></div>'
    assert "price" not in product("<h1>Laptops</h1>" + link % 999 + link % 499 + link % 299)
    ship = '<h1>Mug</h1><div><span>Free shipping on orders over</span> <strong><b class="price">$50.00</b></strong></div><span class="price">$12.00</span><button id="add-to-cart">Add</button>'
    assert product(ship)["price"] == "12.00"
