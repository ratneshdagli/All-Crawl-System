"""Non-HTML responses: a 200 with text/plain, JSON, PDF or binary is the real answer, never a bot wall."""
import io
import os
import tempfile
from pathlib import Path
import re
import subprocess
import sys
from typing import Optional

from acs.models import CrawlResult

_TEXTUAL = ("text/", "application/json", "application/xml", "application/javascript",
            "application/ld+json", "application/rss+xml", "application/atom+xml")


# A page or document larger than this is not read into memory (the download tool saves big files to disk).
MAX_PAGE_BYTES = int(os.environ.get("ACS_MAX_PAGE_MB", "50")) * 1024 * 1024
TOO_LARGE = (f"file too large: over {MAX_PAGE_BYTES // 2**20} MB, so it was not read. "
             f"Use download(url) to save it to disk instead.")


def is_html_type(ct: Optional[str]) -> bool:
    """Empty/unknown Content-Type counts as HTML (old behaviour)."""
    ct = (ct or "").lower()
    return not ct or "html" in ct


# Run as `python -c _CONVERT file.pdf ocr|text`. OCR only where a page needs it, and not on a scan that already carries
# a hidden text layer (reading it again is worse). Always Tesseract: liteparse's optional own OCR weights may not be used
# this way under their licence.
_CONVERT = """import os, sys
from liteparse import LiteParse
f, mode = sys.argv[1], sys.argv[2]
ocr = False
if mode == "ocr":
    pages = LiteParse(quiet=True).is_complex(f)
    ocr = any(set(p.reasons) - {"invisible-text-layer"} for p in (pages if isinstance(pages, list) else [pages]))
if mode == "ocr" and not ocr:
    mode = "text"
kw = dict(ocr_enabled=True, ocr_backend="tesseract", num_workers=2) if ocr else dict(ocr_enabled=False)
def read(**how):
    return LiteParse(output_format="markdown", image_mode="off", extract_links=os.environ.get("ACS_PDF_LINKS") != "0", quiet=True, **how).parse(f).text
out = read(**kw)
if ocr and any(c.isalnum() for c in out) and not any(c.isalnum() for c in read(ocr_enabled=False)):
    out += "\\n\\n[Read by OCR, which knows English only: text in another language or script may be wrong]"
sys.stdout.buffer.write(out.encode("utf-8", "replace"))"""
_UNSAFE_LINK = re.compile(r"\]\(\s*<?\s*(?:j\s*a\s*v\s*a\s*s\s*c\s*r\s*i\s*p\s*t|vbscript|file|data)\s*:"    # by the address
                          r"(?:[^()\n]|\([^()\n]*(?:\([^()\n]*\))?[^()\n]*\))*\)", re.I)                  # alone: labels nest
_NO_OCR = "[OCR did not finish on this file: text inside pictures or scanned pages is missing]"


def _liteparse(data: bytes) -> Optional[str]:
    """PDF to Markdown with headings and tables (liteparse, Apache-2.0). None when it is missing or fails.
    It runs in its own process: it holds Python's lock for seconds, which in a thread still stalls every other
    request, and a file that crashes or hangs it must not take the server along."""
    try:
        with tempfile.TemporaryDirectory() as d:        # it reads a path, not bytes
            f = Path(d) / "in.pdf"
            f.write_bytes(data)
            for mode, limit in (("ocr", 100), ("text", 60)):     # a long scan, or no OCR data: the text alone
                try:
                    done = subprocess.run([sys.executable, "-c", _CONVERT, str(f), mode], cwd=d, capture_output=True,
                                          timeout=limit, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                except subprocess.TimeoutExpired:
                    continue
                if done.returncode == 0:
                    md = done.stdout.decode("utf-8", "replace").strip()
                    if not any(c.isalnum() for c in md):        # page breaks alone: a scan nothing could read
                        return None
                    md = _UNSAFE_LINK.sub("]", md)          # the words stay, the address goes
                    return (md if mode == "ocr" else f"{md}\n\n{_NO_OCR}") if md else None
    except Exception:
        return None
    return None


def pdf_to_text(data: bytes) -> Optional[str]:
    """Markdown when liteparse can read the file; otherwise pdfplumber's plain text."""
    md = _liteparse(data)
    if md:
        return md
    try:
        import pdfplumber
    except ImportError:
        return None
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            return "\n\n".join(t for p in pdf.pages if (t := p.extract_text(x_tolerance=1))).strip() or None   # default tolerance glues words together
    except Exception:
        return None


def non_html_result(req, layer: str, status: int, ct: str, body: bytes, latency_ms: int) -> CrawlResult:
    base = dict(url=req.url, task=req.task, status_code=status, content_type=ct,
                latency_ms=latency_ms, content_confidence="high", success=True)
    low = ct.lower()
    if any(low.startswith(t) for t in _TEXTUAL):
        m = re.search(r"charset=([\w-]+)", low)
        return CrawlResult(layer=layer, html=body.decode(m.group(1) if m else "utf-8", errors="replace"), **base)
    if "pdf" in low:
        text = pdf_to_text(body)
        if text:
            return CrawlResult(layer=f"{layer}+pdf", html=text, **base)
        return CrawlResult(layer=layer, html=None,
                           error="PDF: no text could be extracted (damaged file, or a scan OCR could not read). "
                                 "Use download(url) to save the file.", **base)
    return CrawlResult(layer=layer, html=None,
                       error=f"binary content ({ct}, {len(body)} bytes) not returned", **base)
