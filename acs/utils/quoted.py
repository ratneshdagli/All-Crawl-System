"""Is each value a model returned actually written on the page? A search by code, no model: it catches a price or a
name the model made up, and also flags values it merely rewrote (a date reformatted, a summary).
It does not check that a value belongs to the item it was given for: another product's price passes."""
import re
from html import unescape

from acs.utils.detect import visible_text

_NUMBER = re.compile(r"(?:(?<![\w.,])[-−])?\d(?:[\d.,\u00a0\u202f\u2009']*\d)?")     # "-5", not the range "10-20"


def _readings(token: str, page: bool) -> set:
    """What a written number can mean: 1,299.50 and 1.299,50 are one, 4.5 is not 4500. A lone separator before three
    digits is thousands; on the page it may also be the decimal point."""
    sign, token = (-1, token[1:]) if token[0] in "-−" else (1, token)
    token = re.sub(r"[\u00a0\u202f\u2009' ]", "", token)
    marks = re.findall(r"[.,]", token)
    plain = lambda point: float("".join(c for c in token.replace(point or "?", ";") if c.isdigit() or c == ";")
                                .replace(";", "."))
    if not marks:
        out = {plain(None)}
    elif len(set(marks)) == 2:                      # both kinds: the last one is the decimal point
        out = {plain(marks[-1])}
    elif len(marks) > 1:                            # 1,234,567
        out = {plain(None)}
    elif len(token.split(marks[0])[1]) == 3:
        out = {plain(None), plain(marks[0])} if page else {plain(None)}
    else:
        out = {plain(marks[0])}
    return {sign * n for n in out}


def _numbers(text: str, page: bool = True) -> set:
    out = set()
    for token in _NUMBER.findall(text):
        try:
            out |= _readings(token, page)
        except ValueError:          # "1.2.3,4": not a number
            pass
    return out


def _squash(text: str) -> str:
    return re.sub(r"[\W_]+", "", text.lower())


_UNSPACED = re.compile("[\u0e00-\u0e7f\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")     # written without spaces


def _words(text: str) -> str:
    words = " ".join(re.findall(r"[^\W_]+", text.lower()))
    return f" {words} "


def unquoted(result, html: str) -> list:
    """Paths of the values in result (e.g. "items[2].price") that are not on the page. Long prose is not checked."""
    shown = visible_text(html)
    words, joined, source = _words(shown), _squash(shown), _squash(unescape(html))
    numbers = _numbers(shown)
    numbers |= {-n for n in numbers if n < 0}      # "-20%" off is a discount of 20; "up 20" is never -20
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
            if _words(value) in words or (_UNSPACED.search(value) and key in joined):
                return                                          # whole words: "art" is not in "Start"
            if re.match(r"(https?://|/)", value):              # addresses are in the markup, not in the text
                if key in source:
                    return
            elif re.fullmatch(r"\D{0,4}\d[\d.,  ']*\D{0,4}", value) and _numbers(value, False) & numbers:
                return                                          # a price written with another currency mark
            missing.append(path or "result")

    walk(result, "")
    return missing
