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


_CONVERT = ("import sys; from edgeparse import convert; "       # raster_table_ocr: 13x slower, same benchmark score
            "sys.stdout.buffer.write(convert(sys.argv[1], format='markdown', raster_table_ocr=False).encode())")


def _edgeparse(data: bytes) -> Optional[str]:
    """PDF to Markdown with headings and tables (edgeparse, Apache-2.0). None when it is missing or fails.
    It runs in its own process: it holds Python's lock for seconds, which in a thread still stalls every other
    request, and a file that crashes or hangs it must not take the server along."""
    try:
        with tempfile.TemporaryDirectory() as d:        # it reads a path, not bytes
            f = Path(d) / "in.pdf"
            f.write_bytes(data)
            done = subprocess.run([sys.executable, "-c", _CONVERT, str(f)], cwd=d, capture_output=True, timeout=120,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return done.stdout.decode("utf-8", "replace").strip() or None if done.returncode == 0 else None
    except Exception:
        return None


def pdf_to_text(data: bytes) -> Optional[str]:
    """Markdown when edgeparse can read the file; otherwise pdfplumber's plain text."""
    md = _edgeparse(data)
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
            return CrawlResult(layer=f"{layer}+pdfplumber", html=text, **base)
        return CrawlResult(layer=layer, html=None,
                           error="PDF: no text extracted (pdfplumber missing or scanned PDF)", **base)
    return CrawlResult(layer=layer, html=None,
                       error=f"binary content ({ct}, {len(body)} bytes) not returned", **base)
