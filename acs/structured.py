"""Product facts a page states about itself (JSON-LD, microdata, meta tags), read without a model.

Only what the page declares is returned, each value with where it came from. Nothing is guessed: a missing field is
missing. The first source that states a field wins: JSON-LD, then microdata, then meta tags."""
import json
import re

import lxml.html

_STOCK = {"instock": "InStock", "onlineonly": "InStock", "limitedavailability": "InStock", "presale": "InStock",
          "preorder": "InStock", "instoreonly": "InStock", "backorder": "InStock",
          "outofstock": "OutOfStock", "soldout": "OutOfStock", "discontinued": "OutOfStock", "oos": "OutOfStock"}


def _text(value) -> str:
    if isinstance(value, dict):
        value = value.get("name") or value.get("@value") or value.get("value")
    if isinstance(value, list):
        value = value[0] if value else None
    return "" if value is None or isinstance(value, (dict, list, bool)) else str(value).strip()


def _price(value) -> str:
    """"1.299,00 €", "$1,299.00" and 1299 all become "1299.00"-style digits with a dot."""
    found = re.search(r"\d[\d.,\s\u00a0']*", _text(value))
    if not found:
        return ""
    number = re.sub(r"[\s\u00a0']", "", found[0]).rstrip(".,")
    last = max(number.rfind("."), number.rfind(","))
    if last >= 0 and len(number) - last - 1 in (1, 2):      # a decimal part; three digits after are thousands
        number = re.sub(r"[.,]", "", number[:last]) + "." + number[last + 1:]
    else:
        number = re.sub(r"[.,]", "", number)
    return number if float(number) > 0 else ""


def _stock(value) -> str:
    return _STOCK.get(re.sub(r"[^a-z]", "", _text(value).lower().rsplit("/", 1)[-1]), "")


def _walk(node):
    if isinstance(node, list):
        for item in node:
            yield from _walk(item)
    elif isinstance(node, dict):
        yield node
        for item in node.values():
            yield from _walk(item)


def _is(node: dict, *types) -> bool:
    kind = node.get("@type")
    return any(t in (kind if isinstance(kind, list) else [kind]) for t in types)


def _json_ld(tree):
    nodes = []
    for script in tree.xpath('//script[@type="application/ld+json"]'):
        try:    # strict=False: shops put raw newlines inside strings
            nodes += list(_walk(json.loads((script.text or "").strip().rstrip(";"), strict=False)))
        except ValueError:
            continue
    product = next((n for n in nodes if _is(n, "Product", "ProductGroup", "IndividualProduct")), None)
    if not product:
        return {}
    inside = list(_walk(product))
    offer = next((n for n in inside if _is(n, "Offer", "AggregateOffer") or "price" in n), {})
    spec = next((n for n in _walk(offer) if "price" in n), {})
    return {"name": _text(product.get("name")), "brand": _text(product.get("brand")),
            "sku": _text(product.get("sku")) or _text(product.get("productID")) or _text(offer.get("sku")),
            "price": _price(offer.get("price") or spec.get("price") or offer.get("lowPrice")),
            "currency": _text(offer.get("priceCurrency") or spec.get("priceCurrency")),
            "availability": _stock(offer.get("availability"))}


def _microdata(tree):
    scope = tree.xpath('//*[@itemscope and contains(@itemtype, "schema.org/") and contains(@itemtype, "Product")]')
    if not scope:
        return {}
    def prop(name):
        for el in scope[0].xpath(f'.//*[@itemprop="{name}"]'):
            value = el.get("content") or el.get("href") or el.get("value") or el.text_content()
            if value and value.strip():
                return value.strip()
        return ""
    return {"name": prop("name"), "brand": prop("brand"), "sku": prop("sku") or prop("productID"),
            "price": _price(prop("price") or prop("lowPrice")), "currency": prop("priceCurrency"),
            "availability": _stock(prop("availability"))}


def _meta(tree):
    tags = {}
    for el in tree.xpath("//meta[@content]"):
        key = (el.get("property") or el.get("name") or el.get("itemprop") or "").lower()
        if key:
            tags.setdefault(key, el.get("content").strip())
    def first(*keys):
        return next((tags[k] for k in keys if tags.get(k)), "")
    price = first("product:price:amount", "og:price:amount", "price")
    if not price and first("og:type").lower() != "product":
        return {}
    return {"name": first("og:title"), "brand": first("product:brand", "og:brand"),
            "sku": first("product:retailer_item_id", "product:sku", "og:sku", "sku"), "price": _price(price),
            "currency": first("product:price:currency", "og:price:currency", "pricecurrency"),
            "availability": _stock(first("product:availability", "og:availability", "availability"))}


_BUY = re.compile(r"add[-_ ]?to[-_ ]?(cart|basket|bag)|addtocart|addtobasket", re.I)
_ITEM_URL = re.compile(r"amazon\.[a-z.]+/(?:.*/)?(?:dp|gp/product)/([A-Z0-9]{10})|ebay\.[a-z.]+/itm/(?:[^/]+/)?(\d{9,})")


def _page(tree):
    """Weaker signs, for pages that declare nothing: the site's own item number and a working buy button."""
    out = {}
    canonical = next(iter(tree.xpath('//link[@rel="canonical"]/@href | //meta[@property="og:url"]/@content')), "")
    item = _ITEM_URL.search(canonical)
    skus = {v.strip() for v in tree.xpath("//@data-sku | //@data-product-sku") if v.strip()}
    if item:
        out["sku"] = item[1] or item[2]
    elif len(skus) == 1:      # several different ones are a listing or "you may also like"
        out["sku"] = skus.pop()
    for el in tree.xpath("//button | //input[@type='submit' or @type='button']"):
        if _BUY.search(" ".join(filter(None, (el.get("id"), el.get("name"), el.get("class"))))):
            if el.get("disabled") is None:
                out["availability"] = "InStock"
                break
    return out


def product(html: str) -> dict:
    """{"price": "87.11", "currency": "USD", ..., "sources": {"price": "json-ld", ...}}; {} when the page declares none."""
    try:
        tree = lxml.html.document_fromstring(html.encode("utf-8", "replace"),
                                             parser=lxml.html.HTMLParser(encoding="utf-8"))
    except (ValueError, lxml.etree.ParserError):
        return {}
    found, sources = {}, {}
    for source, read in (("json-ld", _json_ld), ("microdata", _microdata), ("meta", _meta), ("page", _page)):
        for field, value in read(tree).items():
            if value and field not in found:
                found[field], sources[field] = value, source
    # a name alone is every page's title; a product says at least what it costs, its stock number or whether it is sold
    # a buy button or a data-sku alone does not make a product page: something must be declared, or a price known
    if not (set(found) & {"price", "sku", "availability"}) or (set(sources.values()) == {"page"} and len(found) < 2):
        return {}
    return {**found, "sources": sources}
