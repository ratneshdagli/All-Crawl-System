"""Extract page metrics from HTML."""
import re, json
from html import unescape
from typing import List, Optional
from bs4 import BeautifulSoup
from acs.models import PageMetrics


def _clean(text: Optional[str]) -> Optional[str]:
    """Collapse whitespace, unescape entities, drop replacement chars."""
    if not text:
        return None
    text = unescape(text)
    text = text.replace("�", "")          # drop UTF-8 replacement chars (mojibake)
    text = re.sub(r"[\r\n\t]+", " ", text)     # newlines → space
    text = re.sub(r" {2,}", " ", text).strip()
    return text or None


def extract_metrics(html: str, weight_bytes: Optional[int] = None,
                    html_bytes: Optional[int] = None,
                    scroll_width: Optional[int] = None,
                    scroll_height: Optional[int] = None,
                    dom_title: Optional[str] = None,
                    dom_meta: Optional[str] = None,
                    dom_img_big_count: Optional[int] = None,
                    dom_img_big_no_alt_count: Optional[int] = None,
                    dom_img_big_offenders: Optional[list] = None,
                    dom_viewport_width: Optional[int] = None,
                    dom_viewport_height: Optional[int] = None) -> PageMetrics:
    soup = BeautifulSoup(html, "html.parser")

    # Prefer live DOM values (no encoding issues) over HTML parsing
    title = _clean(dom_title) if dom_title else _clean(soup.title.get_text(" ") if soup.title else None)

    if dom_meta is not None:
        meta_desc = _clean(dom_meta)
    else:
        meta_desc = None
        for tag in soup.find_all("meta"):
            if tag.get("name", "").lower() == "description":
                meta_desc = _clean(tag.get("content", ""))
            elif tag.get("property", "").lower() == "og:description" and not meta_desc:
                meta_desc = _clean(tag.get("content", ""))

    h1_texts = []
    for h in soup.find_all("h1"):
        t = _clean(h.get_text(" ", strip=True))
        h1_texts.append(t if t else "[image-only]")

    all_imgs = soup.find_all("img")

    # img_big: prefer live DOM counts (naturalWidth/offsetWidth); fall back to HTML attrs
    if dom_img_big_count is not None:
        img_big_total = dom_img_big_count
        img_big_no_alt = dom_img_big_no_alt_count or 0
    else:
        seen_src: set = set()
        big_imgs = []
        for img in all_imgs:
            src = (img.get("src") or img.get("data-src") or "").strip()
            w = _px(img.get("width", "0"))
            if w == 0:
                style = img.get("style", "")
                m = re.search(r"width\s*:\s*(\d+)", style)
                if m:
                    w = int(m.group(1))
            if w > 200:
                key = src or id(img)
                if key not in seen_src:
                    seen_src.add(key)
                    big_imgs.append(img)
        img_big_total = len(big_imgs)
        img_big_no_alt = sum(1 for i in big_imgs if not (i.get("alt") or "").strip())

    ld_types: List[str] = []
    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(tag.string or "")
            if isinstance(data, dict):
                _collect_types(data, ld_types)
            elif isinstance(data, list):
                for item in data:
                    if isinstance(item, dict):
                        _collect_types(item, ld_types)
        except Exception:
            pass

    has_cart = bool(soup.find(string=re.compile(r"add[\s\-]?to[\s\-]?cart", re.I)))
    canonical_tag = soup.find("link", rel="canonical")
    og_image_tag = soup.find("meta", property="og:image")

    # html_bytes: use passed value, else estimate from the html string itself
    _html_bytes = html_bytes if html_bytes is not None else len(html.encode("utf-8", errors="replace"))
    return PageMetrics(
        weight_bytes=weight_bytes,
        html_bytes=_html_bytes,
        title=title,
        meta_description=meta_desc,
        h1_count=len(h1_texts),
        h1_texts=h1_texts[:10],
        img_count=len(all_imgs),
        img_no_alt_count=sum(1 for i in all_imgs if not (i.get("alt") or "").strip()),
        img_big_count=img_big_total,
        img_big_no_alt_count=img_big_no_alt,
        img_big_offenders=dom_img_big_offenders,
        structured_data_types=list(set(ld_types)),
        has_add_to_cart=has_cart,
        canonical=canonical_tag["href"] if canonical_tag else None,
        og_image=og_image_tag["content"] if og_image_tag else None,
        scroll_width=scroll_width,
        scroll_height=scroll_height,
        viewport_width=dom_viewport_width,
        viewport_height=dom_viewport_height,
    )


def _px(val: str) -> int:
    try:
        return int(re.sub(r"[^\d]", "", str(val)) or "0")
    except ValueError:
        return 0


def _collect_types(data: dict, out: List[str]) -> None:
    t = data.get("@type")
    if isinstance(t, str):
        out.append(t)
    elif isinstance(t, list):
        out.extend(t)
