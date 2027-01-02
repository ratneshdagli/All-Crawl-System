"""Product facts a page states about itself (JSON-LD, microdata, meta tags), read without a model.

Only what the page declares is returned, each value with where it came from. Nothing is guessed: a missing field is
missing. The first source that states a field wins: JSON-LD, then microdata, then meta tags."""
import itertools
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
        except (ValueError, RecursionError):     # brackets nested thousands deep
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


_PRICE_MARK = re.compile(r"(^|[-_ ])price(?![a-z])|priceblock", re.I)      # class, id or itemprop of the element
_STOCK_MARK = re.compile(r"(^|[-_ ])(stock|availab)", re.I)
# words in a class or id that say: someone else's price, or not what one pays for this item
_OTHER = {"related", "recommend", "recommended", "recommendations", "carousel", "similar", "upsell", "crosssell",
          "cross", "shipping", "ship", "delivery", "unit", "per", "was", "old", "strike", "regular", "list", "rrp",
          "msrp", "saving", "savings", "save", "off", "discount", "compare", "comparison", "original", "before",
          "installment", "instalment", "monthly", "cart", "minicart", "header", "nav", "footer", "size", "sizes",
          "swatch", "variant", "variants", "option", "options", "upsells", "sells", "card", "bundle", "addon",
          "addons", "warranty", "compareat", "strikethrough", "crossed", "previous", "retail", "deposit", "from",
          "member", "none", "hidden", "hide", "invisible"}
_CODES = {"\u00a3": "GBP", "\u20ac": "EUR", "\u20b9": "INR"}                  # signs that mean one currency
_SIGN = r"(?:US\$|AU\$|CA\$|[$\u00a3\u20ac\u00a5\u20b9]|USD|EUR|GBP|INR|CHF|Rs\.?|z\u0142|kr|lei)"
_AMOUNT = r"\d{1,3}(?:[ .,\u00a0']?\d{3})*(?:[.,]\d{1,2})?"
_ONLY_PRICE = re.compile(rf"(?:{_SIGN}\s?{_AMOUNT}(?:\s?{_SIGN})?|{_AMOUNT}\s?{_SIGN})")     # one amount, nothing else
_SOLD_OUT = re.compile(r"(?:availability:? )?(?:(?:temporarily |currently )?out[- ]of[- ]stock|sold out|not in stock|"
                       r"no longer in stock|currently (?:unavailable|not available))[.!]?", re.I)
_IN_STOCK = re.compile(r"(?:availability:? )?in stock[.!]?", re.I)


_FONT_SIZE = re.compile(r"(?<![a-z])(?:a|text|font)[-_]size[-_][a-z]+", re.I)


def _marks(el) -> str:
    return " ".join(filter(None, (el.get("class"), el.get("id"), el.get("itemprop"))))


def _words(marks: str) -> set:
    """"price--compareAt relatedProducts" -> price, compare, at, related, products (and compareat)."""
    marks = _FONT_SIZE.sub(" ", marks)      # "a-size-medium" is how big the text is, not a clothing size
    plain = re.split(r"[-_ ]+", marks.lower())
    return set(plain) | set(re.split(r"[-_ ]+", re.sub(r"(?<=[a-z])(?=[A-Z])", " ", marks).lower()))


def _not_this(el) -> bool:
    """Is the element, or something around it, hidden, struck through or about another price or item?"""
    for a in (el, *el.iterancestors()):
        if a.tag in ("html", "body"):
            break
        style = (a.get("style") or "").replace(" ", "").lower()
        if (a.tag in ("del", "s", "strike", "nav", "header", "footer", "template", "script", "style")
                or a.get("hidden") is not None or "display:none" in style or "visibility:hidden" in style
                or "line-through" in style or _OTHER & _words(_marks(a))):
            return True
    return False


_NOT_PAID = re.compile(r"\b(shipping|delivery|orders over|over|from|save|deposit|per month|monthly)\b", re.I)


def _shown_price(tree, one_item: bool = False) -> tuple:
    """(amount, currency or "") when every element the page calls a price agrees on one amount; else ("", "")."""
    found, priced = {}, []
    for el in tree.xpath('//*[contains(translate(concat(@class, " ", @id, " ", @itemprop), "PRICE", "price"), "price")]'):
        if len(list(itertools.islice(el.iter(), 7))) > 6:
            continue
        # pieces joined with a space, so that "$49<sup>99</sup>" is read as no amount rather than as 4999
        text = " ".join(" ".join(el.itertext()).split())
        if len(text) > 30 or not _PRICE_MARK.search(_marks(el)) or not _ONLY_PRICE.fullmatch(text):
            continue
        if not _not_this(el) and (price := _price(text)):
            found[price] = next((code for sign, code in _CODES.items() if sign in text), "")
            priced.append((el, (price, found[price])))
    if len(found) == 1:
        return next(iter(found.items()))
    # Several amounts. Only on a page that is clearly about one thing (it has the site's item address, or one or two
    # buy buttons) is the item's own price the first one under the headline; anywhere else, say nothing.
    heads = tree.xpath("//h1")
    buys = [el for el in tree.xpath("//button | //input[@type='submit' or @type='button'] | //a")
            if _BUY.search(" ".join(filter(None, (el.get("id"), el.get("name"), el.get("class")))))]
    if not heads or len(buys) > 2 or not (buys or one_item):
        return "", ""
    after = set(heads[0].xpath("following::*"))
    for el, v in priced:
        if el in after and not _NOT_PAID.search(_said_before(el)):
            return v
    return "", ""


def _said_before(el) -> str:
    """The words written just before an element, looking out of a wrapper or two that holds nothing before it."""
    for node in itertools.islice((el, *el.iterancestors()), 4):
        prev, up = node.getprevious(), node.getparent()
        said = (prev.text_content() + (prev.tail or "")) if prev is not None else (up.text if up is not None else "")
        if said and said.strip():
            # words that already have their amount after them belong to that amount, not to this one
            return _ONLY_PRICE.split(" ".join(said.split()))[-1][-60:]
    return ""


def _shown_stock(tree) -> str:
    seen = set()
    for el in tree.xpath('//*[contains(translate(concat(@class, " ", @id), "SAOCKVIL", "saockvil"), "stock") or '
                         'contains(translate(concat(@class, " ", @id), "SAOCKVIL", "saockvil"), "availab")]'):
        if not _STOCK_MARK.search(_marks(el)) or len(list(itertools.islice(el.iter(), 9))) > 8:     # a short label
            continue
        text = " ".join(el.text_content().split())
        state = "OutOfStock" if _SOLD_OUT.fullmatch(text) else "InStock" if _IN_STOCK.fullmatch(text) else ""
        if state and not _not_this(el):
            seen.add(state)
    return seen.pop() if len(seen) == 1 else ""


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
    if stock := _shown_stock(tree):      # what the page says in words beats a button that is merely there
        out["availability"] = stock
    if item or "availability" in out:                   # a price is read only on a page that sells something
        out["price"], out["currency"] = _shown_price(tree, bool(item))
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
        values = read(tree)
        if source == "page" and values.get("currency") and found.get("currency") not in (None, values["currency"]):
            values.pop("price", None)               # the amount shown is in another currency than the one declared
        for field, value in values.items():
            if value and field not in found:
                found[field], sources[field] = value, source
    # a name alone is every page's title; a product says at least what it costs, its stock number or whether it is sold
    # a buy button or a data-sku alone does not make a product page: something must be declared, or a price known
    if not (set(found) & {"price", "sku", "availability"}) or (set(sources.values()) == {"page"} and len(found) < 2):
        return {}
    return {**found, "sources": sources}
