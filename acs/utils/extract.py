"""trafilatura.extract without one of its losses: it deletes any element whose whole text is "Facebook", "Google",
"Email", "PDF", "Print" and the like, to strip share buttons. In a table cell or a list of companies that is the data:
a row of numbers came back with no name."""
import re

import lxml.etree
import lxml.html
import trafilatura
from trafilatura.utils import RE_FILTER

_KEEP = "\u2063"      # invisible separator: the word no longer matches, and it is taken out again afterwards
# what share bars carry besides the names, and how they are marked
_SHARE_WORD = re.compile(r"\W*(share( (this|on).*)?|tweet|follow( us)?|copy( link)?|more)\W*$", re.I)
_SHARE_MARK = re.compile(r"shar|social|follow", re.I)


# most pages have none of the words alone in a tag: skip the second parse for them
_PAD = r"(?:&#?\w+;|&|[^<>\w&])*"      # indentation, punctuation, &nbsp;
_ALONE = re.compile(">" + _PAD + r"(?:Drucken|E-?Mail|Facebook|Flipboard|Google|Instagram|Linkedin|Mail|PDF|Pinterest|Pocket"
                    r"|Print|QQ|Reddit|Twitter|WeChat|WeiBo|Whatsapp|Xing)" + _PAD + "<", re.I)


def _share_bar(group) -> bool:
    return any(_SHARE_MARK.search(f"{el.get('class', '')} {el.get('id', '')}")
               for el in (group, *list(group.iterancestors())[:2]))


def _keep_names(html: str) -> str:
    if not _ALONE.search(html):
        return html
    try:
        tree = lxml.html.document_fromstring(html.encode("utf-8", "replace"),
                                             parser=lxml.html.HTMLParser(encoding="utf-8"))
    except (ValueError, lxml.etree.ParserError):
        return html
    named = lambda el: bool(RE_FILTER.match(" ".join(el.text_content().split())))
    cells = list(tree.iter("td", "th"))
    # a list of nothing but these words is a share bar; next to other entries they are entries
    for group in tree.iter("ul", "ol", "dl"):
        items = [c for c in group if c.tag in ("li", "dt", "dd")]
        others = [t for c in items if (t := " ".join(c.text_content().split())) and not RE_FILTER.match(t)]
        if others and not any(map(_SHARE_WORD.match, others)) and not _share_bar(group):
            cells += items
    found = False
    for cell in filter(named, cells):
        for el in cell.iter(lxml.etree.Element):
            if el.text and el.text.strip() and RE_FILTER.match(el.text.strip()):
                el.text, found = el.text.strip() + _KEEP, True
    return lxml.html.tostring(tree, encoding="unicode") if found else html


def extract(html: str, **options):
    out = trafilatura.extract(_keep_names(html), **options)
    return out and out.replace(_KEEP, "")
