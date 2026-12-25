"""Is each value a model returned actually written on the page? A search by code, no model: it catches a price or a
name the model made up, and also flags values it merely rewrote (a date reformatted, a summary)."""
import re
from html import unescape

from acs.utils.detect import visible_text

_NUMBER = re.compile(r"\d[\d.,  ']*\d|\d")


def _numbers(text: str) -> set:
    """Every number in the text, read both ways where the separators allow it (1,299.50 and 1.299,50)."""
    out = set()
    for n in _NUMBER.findall(text):
        n = re.sub(r"[  ']", "", n)
        for thousands, point in ((",", "."), (".", ",")):
            try:
                out.add(float(n.replace(thousands, "").replace(point, ".")))
            except ValueError:
                pass
    return out


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


def unquoted(result, html: str) -> list:
    """Paths of the values in result (e.g. "items[2].price") that are not on the page. Long prose is not checked."""
    shown = visible_text(html)
    words, numbers, source = _squash(shown), _numbers(shown), _squash(unescape(html))
    missing = []

    def walk(value, path):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, f"{path}.{k}" if path else str(k))
        elif isinstance(value, list):
            for i, v in enumerate(value):
                walk(v, f"{path}[{i}]")
        elif isinstance(value, bool) or value is None:
            return
        elif isinstance(value, (int, float)):
            if float(value) not in numbers:
                missing.append(path or "result")
        elif isinstance(value, str) and len(value) <= 300 and (key := _squash(value)):
            if key in words:
                return
            if re.match(r"(https?://|/)", value):              # addresses are in the markup, not in the text
                if key in source:
                    return
            elif re.fullmatch(r"\D{0,4}\d[\d.,  ']*\D{0,4}", value) and _numbers(value) <= numbers:
                return                                          # a price written with another currency mark
            missing.append(path or "result")

    walk(result, "")
    return missing
