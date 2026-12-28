"""Download anything: a file, a video/audio from ~1800 sites (yt-dlp), or a video's transcript.

Saves under data/downloads/. Never available on the public endpoint (it writes to this PC's disk).
"""
import asyncio
import threading
import os
import re
import shutil
import tempfile
import time
import urllib.parse
from html import unescape
from pathlib import Path

from acs.utils.netguard import private_host_reason
from acs.utils import egress
from acs import HOME

OUT = HOME / "data" / "downloads"
MAX_BYTES = int(os.environ.get("ACS_DOWNLOAD_MAX_MB", "2048")) * 1024 * 1024
_MEDIA = re.compile(r"(youtube\.com|youtu\.be|vimeo\.com|tiktok\.com|instagram\.com|twitter\.com|x\.com|"
                    r"facebook\.com|fb\.watch|reddit\.com|twitch\.tv|dailymotion\.com|soundcloud\.com|"
                    r"bilibili\.com|rumble\.com|streamable\.com|bandcamp\.com|linkedin\.com|threads\.net)", re.I)


def _safe(name: str) -> str:
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name).strip(" .") or "download"
    return name[:150]


def _unique(p: Path) -> Path:
    i, out = 1, p
    while out.exists():
        out = p.with_name(f"{p.stem} ({i}){p.suffix}")
        i += 1
    return out


def _vtt_to_text(vtt: str) -> str:
    lines, last = [], None
    for line in vtt.splitlines():
        line = re.sub(r"<[^>]+>", "", line).strip()
        if not line or "-->" in line or line.startswith(("WEBVTT", "Kind:", "Language:", "NOTE")) or line.isdigit():
            continue
        if line != last:                      # auto-captions repeat each line as it scrolls
            lines.append(line)
        last = line
    return " ".join(lines)


def _ytdlp(url: str, kind: str, lang: str, cookies_from_browser: str | None, cookiefile: str | None = None) -> dict:
    import yt_dlp
    OUT.mkdir(parents=True, exist_ok=True)
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "noplaylist": True, "outtmpl": str(OUT / "%(title).120B [%(id)s].%(ext)s"),
            "restrictfilenames": False, "windowsfilenames": True, "max_filesize": MAX_BYTES}
    if cookiefile:
        opts["cookiefile"] = cookiefile
    elif cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    if shutil.which("node"):
        opts["js_runtimes"] = {"node": {}}   # without a JS runtime YouTube treats yt-dlp as a bot sooner
    has_ffmpeg = shutil.which("ffmpeg") is not None
    if kind == "transcript":
        return _transcript(url, lang, opts)
    if kind == "audio":
        opts["format"] = "bestaudio/best"
        if has_ffmpeg:
            opts["postprocessors"] = [{"key": "FFmpegExtractAudio", "preferredcodec": "mp3"}]
    else:
        opts["format"] = "bv*+ba/b" if has_ffmpeg else "b"     # merging needs ffmpeg; else best single file
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        base = Path(ydl.prepare_filename(info))
    meta = {"title": info.get("title"), "uploader": info.get("uploader"), "duration_s": info.get("duration"),
            "webpage_url": info.get("webpage_url") or url}
    files = sorted(OUT.glob(f"{glob_escape(base.stem)}.*"), key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        return {"success": False, "error": "yt-dlp finished but no file was written", **meta}
    f = files[0]
    return {"success": True, "kind": kind, "path": str(f), "bytes": f.stat().st_size, **meta}


class RateLimited(RuntimeError):
    """YouTube answered 429 even after backing off. `meta` = title, channel, length, auto-caption flag."""
    meta: dict = {}


THROTTLE_COOLDOWN_S = 1800      # how long after a 429 the transcript panel is tried first
_throttled_until = 0.0          # ponytail: per process, forgotten on restart
CAPTION_GAP_S = 4.0             # a run of transcripts (18 in a row got 429) must not hit YouTube back to back
_caption_lock = threading.Lock()
_last_caption = 0.0


def pick_track(subs: dict, auto: dict, lang: str):
    """ONE caption track (asking for several at once is what makes YouTube answer 429).
    Manual subtitles beat auto-captions; the asked language beats English; '-orig' auto = spoken language."""
    base = lang.split("-")[0]
    for pool, is_auto in ((subs, False), (auto, True)):
        keys = list(pool or {})
        for want in (lang, f"{lang}-orig", base, f"{base}-orig", "en", "en-orig"):
            if want in keys:
                return want, is_auto
        if not is_auto:
            for k in keys:                       # any regional variant: en-IN, en-GB...
                if k.split("-")[0] in (base, "en") and "-" in k:
                    return k, False
    return None, None


def _video_meta(url: str, lang: str) -> dict:
    """Title, channel, length and auto-caption flag without touching the caption endpoint ({} if YouTube refuses)."""
    import yt_dlp
    try:
        with yt_dlp.YoutubeDL({"quiet": True, "no_warnings": True, "skip_download": True}) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:
        return {}
    track, is_auto = pick_track(info.get("subtitles"), info.get("automatic_captions"), lang)
    return {"title": info.get("title"), "uploader": info.get("uploader"), "duration_s": info.get("duration"),
            "webpage_url": info.get("webpage_url") or url, "auto_generated": is_auto if track else None}


def _transcript(url: str, lang: str, opts: dict) -> dict:
    global _last_caption
    import yt_dlp
    from yt_dlp.networking.exceptions import HTTPError
    with yt_dlp.YoutubeDL({**opts, "skip_download": True}) as ydl:
        info = ydl.extract_info(url, download=False)
        meta = {"title": info.get("title"), "uploader": info.get("uploader"), "duration_s": info.get("duration"),
                "webpage_url": info.get("webpage_url") or url}
        track, is_auto = pick_track(info.get("subtitles"), info.get("automatic_captions"), lang)
        if not track:
            return {"success": False, "error": ("this video has no captions or auto-captions, so there is no transcript to fetch (ACS cannot transcribe audio). "
                                      "Try another upload of the same song or talk (lyric and cover videos often have captions), "
                                      "or ask the owner to run download(url, kind='audio') on the local ACS to get the audio file"), **meta}
        meta["auto_generated"] = is_auto
        fmts = (info["automatic_captions"] if is_auto else info["subtitles"])[track]
        fmt = next((f for f in fmts if f.get("ext") == "vtt"), fmts[0])
        for wait in (0, 2, 6):                   # back off on 429 instead of failing at once
            time.sleep(wait)
            try:
                with _caption_lock:              # one caption request at a time, a few seconds apart
                    time.sleep(max(0.0, _last_caption + CAPTION_GAP_S - time.monotonic()))
                    try:
                        raw = ydl.urlopen(fmt["url"]).read().decode("utf-8", errors="replace")
                    finally:
                        _last_caption = time.monotonic()
                break
            except HTTPError as e:
                if e.status != 429:
                    raise
        else:
            err = RateLimited(f"YouTube rate-limited the caption request (HTTP 429) for track {track}. Wait a few minutes and try this video once more, "
                              f"do not loop; ACS falls back to reading the transcript panel in a browser when it can")
            err.meta = meta
            raise err
    text = _vtt_to_text(raw) if fmt.get("ext") == "vtt" or raw.startswith("WEBVTT") else re.sub(r"<[^>]+>", " ", raw)
    return {"success": True, "kind": "transcript", "language": track, "auto_generated": is_auto,
            "transcript": text, "chars": len(text), **meta}


def glob_escape(s: str) -> str:
    return re.sub(r"([\[\]*?])", r"[\1]", s)


async def _file(url: str) -> dict:
    from curl_cffi import CurlOpt
    from curl_cffi.requests import AsyncSession
    OUT.mkdir(parents=True, exist_ok=True)
    via = await egress.proxy_url()
    async with AsyncSession(impersonate="chrome", timeout=600,
                            proxies={"http": via, "https": via} if via else None,
                            curl_options={CurlOpt.NOPROXY: ""} if via else None) as s:     # NO_PROXY cannot skip the guard
        r = await s.get(url, stream=True, allow_redirects=False)
        hops = 0
        while r.status_code in (301, 302, 303, 307, 308) and hops < 10:   # check every hop for SSRF
            url = urllib.parse.urljoin(url, r.headers.get("location", ""))
            if reason := await private_host_reason(url):
                return {"success": False, "error": reason}
            r = await s.get(url, stream=True, allow_redirects=False)
            hops += 1
        if r.status_code >= 400:
            return {"success": False, "error": f"HTTP {r.status_code}", "status_code": r.status_code}
        size = int(r.headers.get("content-length") or 0)
        if size > MAX_BYTES:
            return {"success": False, "error": f"file is {size // 2**20} MB, over the {MAX_BYTES // 2**20} MB limit"}
        cd = r.headers.get("content-disposition", "")
        m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd)
        name = urllib.parse.unquote(m.group(1)) if m else Path(urllib.parse.urlparse(url).path).name
        path = _unique(OUT / _safe(name or "download"))
        got = 0
        with open(path, "wb") as f:
            async for chunk in r.aiter_content():
                got += len(chunk)
                if got > MAX_BYTES:
                    f.close()
                    path.unlink(missing_ok=True)
                    return {"success": False, "error": f"over the {MAX_BYTES // 2**20} MB limit"}
                f.write(chunk)
    return {"success": True, "kind": "file", "path": str(path), "bytes": got,
            "content_type": r.headers.get("content-type"), "final_url": url}


def parse_panel(html: str) -> list[tuple[str, str]]:
    """(timestamp, words) for every line of YouTube's "Show transcript" panel (old and new markup)."""
    from lxml import html as lxml_html
    out = []
    for seg in lxml_html.fromstring(html).xpath("//transcript-segment-view-model | //ytd-transcript-segment-renderer"):
        words = seg.xpath(".//*[@role='text' or contains(concat(' ', @class, ' '), ' segment-text ')]")
        stamp = seg.xpath(".//*[contains(@class, 'SegmentViewModelTimestamp') or contains(@class, 'segment-timestamp')]")
        text = " ".join(" ".join(w.text_content() for w in words).split())
        if text:
            out.append((stamp[0].text_content().strip() if stamp else "", text))
    return out


async def _panel_transcript(url: str, anonymous: bool = False) -> dict:
    """Caption file throttled (429): read the transcript the watch page itself shows.
    anonymous=False: in the user's Chrome (never on the public endpoint). anonymous=True: a fresh headless
    browser with no login, which is safe anywhere."""
    from acs.layers import chrome_layer
    from acs.models import CrawlRequest
    from acs.utils import limits
    segment = "ytd-transcript-segment-renderer, transcript-segment-view-model"
    # A busy PC renders slowly: wait for the description, expand and click twice (a repeat is harmless),
    # and wait_for more than once because each gives up after 10 s (it returns at once when found).
    expand = {"click": "tp-yt-paper-button#expand"}
    show = {"click": "ytd-video-description-transcript-section-renderer button"}
    actions = [{"wait_for": "ytd-watch-metadata #description"}, expand, {"wait": 4000}, expand, {"wait": 2000},
               show, {"wait_for": segment}, show, {"wait_for": segment}, {"wait_for": segment}, {"wait": 3000}]
    req = CrawlRequest(url=url, task="html", wait_ms=8000, timeout=90, actions=actions)
    if anonymous:
        from acs.layers import playwright_layer
        try:
            async with limits.browser_slot(wait=limits.LOW_MEM_WAIT_S):   # same slots and RAM ceiling as the router
                res = await playwright_layer.fetch(req)
        except limits.Busy as e:
            return {"success": False, "error": str(e)}
    else:
        deadline = time.monotonic() + limits.LOW_MEM_WAIT_S
        while True:                   # same RAM ceiling as the router; free memory swings, so wait for a gap
            try:
                limits.light_check()
                break
            except limits.Busy as e:
                if time.monotonic() >= deadline:
                    return {"success": False, "error": str(e)}
                await asyncio.sleep(3)
        res = await chrome_layer.fetch(req)
    lines = parse_panel(res.html) if res and res.success and res.html else []
    if not lines:
        steps = "; ".join(res.escalation_log) if res else ""      # all steps: which one broke matters
        return {"success": False, "error": (res.error if res else None) or f"no transcript panel ({steps or 'no steps ran'})"}
    text = " ".join(words for _, words in lines)
    title = re.search(r"<title>(.*?)(?: - YouTube)?</title>", res.html, re.S)
    return {"success": True, "kind": "transcript",
            "source": "youtube transcript panel (" + ("anonymous browser" if anonymous else "Chrome") + ")",
            "note": "caption file was rate-limited; language is the one YouTube's panel shows by default",
            "title": unescape(title.group(1)) if title else None, "webpage_url": url,
            "segments": len(lines), "last_timestamp": lines[-1][0], "transcript": text, "chars": len(text)}


async def _panel_any(url: str, public: bool, meta: dict | None = None) -> dict:
    """First transcript panel that answers: this PC's Chrome (never on the public endpoint), then an anonymous
    headless browser. Video details from yt-dlp (channel, length, auto-caption flag) are added to the result."""
    why = ""
    for anonymous in ((True,) if public else (False, True)):
        panel = await _panel_transcript(url, anonymous)
        if panel["success"]:
            return {**(meta or {}), **{k: v for k, v in panel.items() if v is not None}}
        why = why or panel["error"]
        if why.startswith("RAM ") or "browser slots busy" in why:      # no room for a second browser either
            break
    return {"success": False, "error": why}


async def download(url: str, kind: str = "auto", lang: str = "en", cookies_from_browser: str | None = None) -> dict:
    """kind: auto | file | video | audio | transcript. auto = video for media sites, else file."""
    from acs.utils import failure_log
    return await failure_log.logged_call(
        "download()", {"url": url, "kind": kind, "lang": lang, "browser_login": cookies_from_browser},
        lambda: _download(url, kind, lang, cookies_from_browser))


async def _download(url: str, kind: str, lang: str, cookies_from_browser: str | None) -> dict:
    if not url.startswith(("http://", "https://")):
        return {"success": False, "error": "only http(s) URLs"}
    if reason := await private_host_reason(url):
        return {"success": False, "error": reason}
    if kind == "auto":
        kind = "video" if _MEDIA.search(urllib.parse.urlparse(url).netloc) else "file"
    if kind not in ("file", "video", "audio", "transcript"):
        return {"success": False, "error": "kind must be auto, file, video, audio or transcript"}
    try:
        if kind == "file":
            return await _file(url)
        cookiefile = None
        if cookies_from_browser == "chrome":
            # Chrome encrypts its cookies against other programs; the ACS extension hands over this site's.
            from acs.layers import chrome_layer
            host = urllib.parse.urlparse(url).hostname or ""
            site = "youtube.com" if "youtu" in host else ".".join(host.split(".")[-2:])   # ponytail: naive for co.uk-style domains
            fd, tmp = tempfile.mkstemp(suffix=".txt")
            os.close(fd)
            if await chrome_layer.cookies_file(site, Path(tmp)):
                cookiefile, cookies_from_browser = tmp, None
            else:
                os.unlink(tmp)
        global _throttled_until
        yt_transcript = (kind == "transcript"
                         and re.search(r"youtube\.com|youtu\.be", urllib.parse.urlparse(url).netloc))
        public = os.environ.get("ACS_PUBLIC") == "1"
        try:
            # Throttled a moment ago: go straight to the panel, more caption requests only prolong the block.
            if yt_transcript and time.monotonic() < _throttled_until:
                panel = await _panel_any(url, public, await asyncio.to_thread(_video_meta, url, lang))
                if panel["success"]:
                    return panel
            return await asyncio.to_thread(_ytdlp, url, kind, lang, cookies_from_browser, cookiefile)
        except RateLimited as rl:
            _throttled_until = time.monotonic() + THROTTLE_COOLDOWN_S
            # Still 429 after backing off: read the watch page's transcript panel (this PC's Chrome, then an
            # anonymous browser; only the anonymous one on the public endpoint, which must not act as the
            # owner), else retry with Chrome's login.
            why = ""
            if yt_transcript:
                panel = await _panel_any(url, public, rl.meta)
                if panel["success"]:
                    return panel
                why = panel["error"]
            if public:
                if why:
                    raise RateLimited(f"YouTube rate-limited the caption request (HTTP 429) and reading the transcript panel in a browser "
                                      f"failed too ({why}). Do not loop: try this video once more later, or ask the owner to run it on the local ACS.")
                raise
            if cookiefile or cookies_from_browser:
                nxt = ("This PC is out of free RAM, so Chrome was not used: close something and call again."
                       if why.startswith("RAM ") else
                       "Do not loop: try this video once more later (the YouTube caption block may last hours).")
                raise RateLimited(f"YouTube rate-limited the caption request (HTTP 429) and the Chrome transcript "
                                  f"panel failed too ({why}). {nxt}")
            return await _download(url, kind, lang, "chrome")
        finally:
            if cookiefile:
                os.unlink(cookiefile)
    except Exception as e:
        msg = re.sub(r"\x1b\[[0-9;]*m", "", str(e))
        return {"success": False, "error": msg[:400] or type(e).__name__}
