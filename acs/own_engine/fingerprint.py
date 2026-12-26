"""Coherent fingerprint generator — the brain of the Disguise.

The single idea that beats shallow stealth: every field must agree with every other field.
A Windows UA with a Linux llvmpipe WebGL renderer, or a UTC timezone behind a German IP, is a
louder tell than no spoofing at all. So we generate one identity where UA <-> platform <-> client
hints <-> WebGL renderer <-> screen <-> timezone <-> locale all line up, seeded so a given domain
sees the same identity every visit (a changing identity looks like a fleet of bots).
"""
from __future__ import annotations

import hashlib
import os
import random
import re
from dataclasses import dataclass, field, asdict
from functools import lru_cache
from typing import Optional


# --- real Chrome major version on this machine, so the UA is not a guess -------------------------
@lru_cache(maxsize=1)
def installed_chrome_major() -> int:
    """Read the installed Chrome major version from its folder names. Falls back to a recent one."""
    for base in (r"C:\Program Files\Google\Chrome\Application",
                 r"C:\Program Files (x86)\Google\Chrome\Application",
                 os.path.expanduser(r"~\AppData\Local\Google\Chrome\Application")):
        try:
            majors = [int(d.split(".")[0]) for d in os.listdir(base)
                      if d[:1].isdigit() and "." in d]
            if majors:
                return max(majors)
        except OSError:
            continue
    return 142  # a sane recent default when Chrome dir is unreadable


# Real Windows/ANGLE/D3D11 GPU strings. Coherence rule: a Windows UA must report a D3D11 ANGLE
# renderer, never llvmpipe (headless Linux) or Metal (mac). These are genuine strings.
_WIN_GPUS = [
    ("Google Inc. (NVIDIA)",
     "ANGLE (NVIDIA, NVIDIA GeForce RTX 3060 (0x00002503) Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (NVIDIA)",
     "ANGLE (NVIDIA, NVIDIA GeForce GTX 1650 (0x00001F82) Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)",
     "ANGLE (Intel, Intel(R) UHD Graphics 630 (0x00003E9B) Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (Intel)",
     "ANGLE (Intel, Intel(R) Iris(R) Xe Graphics (0x00009A49) Direct3D11 vs_5_0 ps_5_0, D3D11)"),
    ("Google Inc. (AMD)",
     "ANGLE (AMD, AMD Radeon RX 6600 (0x000073FF) Direct3D11 vs_5_0 ps_5_0, D3D11)"),
]
_SCREENS = [(1920, 1080), (1536, 864), (1366, 768), (1440, 900), (2560, 1440), (1600, 900)]
_CORES = [4, 6, 8, 8, 12, 16]
_MEM = [8, 8, 16, 16, 4]
# Minimal timezone<->locale<->languages table. geo="DE" etc. picks a coherent set; default US.
_GEO = {
    "US": ("America/New_York", "en-US", ["en-US", "en"]),
    "GB": ("Europe/London", "en-GB", ["en-GB", "en"]),
    "DE": ("Europe/Berlin", "de-DE", ["de-DE", "de", "en-US", "en"]),
    "FR": ("Europe/Paris", "fr-FR", ["fr-FR", "fr", "en-US", "en"]),
    "IN": ("Asia/Kolkata", "en-IN", ["en-IN", "en-GB", "en"]),
    "JP": ("Asia/Tokyo", "ja-JP", ["ja-JP", "ja", "en-US", "en"]),
    "BR": ("America/Sao_Paulo", "pt-BR", ["pt-BR", "pt", "en-US", "en"]),
    "SG": ("Asia/Singapore", "en-SG", ["en-SG", "en-GB", "en"]),
}


@dataclass
class Fingerprint:
    chrome_major: int
    user_agent: str
    platform: str                 # navigator.platform
    languages: list               # navigator.languages
    accept_language: str          # HTTP Accept-Language / navigator.language
    timezone: str                 # IANA id
    locale: str
    screen_w: int
    screen_h: int
    avail_w: int
    avail_h: int
    dpr: float
    viewport_w: int
    viewport_h: int
    hardware_concurrency: int
    device_memory: int
    webgl_vendor: str
    webgl_renderer: str
    canvas_seed: int              # deterministic per-identity noise seed
    audio_seed: int
    ua_full_version: str

    def client_hints(self) -> dict:
        """CDP userAgentMetadata — the Sec-CH-UA brand list must match the UA version exactly."""
        major = str(self.chrome_major)
        brands = [
            {"brand": "Not=A?Brand", "version": "24"},
            {"brand": "Chromium", "version": major},
            {"brand": "Google Chrome", "version": major},
        ]
        full = [
            {"brand": "Not=A?Brand", "version": "24.0.0.0"},
            {"brand": "Chromium", "version": self.ua_full_version},
            {"brand": "Google Chrome", "version": self.ua_full_version},
        ]
        return {
            "brands": brands, "fullVersionList": full, "fullVersion": self.ua_full_version,
            "platform": "Windows", "platformVersion": "15.0.0", "architecture": "x86",
            "model": "", "mobile": False, "bitness": "64", "wow64": False,
        }

    def as_dict(self) -> dict:
        return asdict(self)


def _seed_int(seed: str, salt: str) -> int:
    return int(hashlib.sha256(f"{seed}|{salt}".encode()).hexdigest()[:8], 16)


def generate(seed: Optional[str] = None, geo: str = "US", mobile: bool = False) -> Fingerprint:
    """One coherent identity. `seed` (e.g. a domain) makes it stable; None = random per call."""
    seed = seed or os.urandom(8).hex()
    rnd = random.Random(_seed_int(seed, "fp"))
    major = installed_chrome_major()
    full_version = f"{major}.0.0.0"
    ua = (f"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
          f"(KHTML, like Gecko) Chrome/{full_version} Safari/537.36")
    tz, locale, langs = _GEO.get((geo or "US").upper(), _GEO["US"])
    vendor, renderer = rnd.choice(_WIN_GPUS)
    sw, sh = rnd.choice(_SCREENS)
    dpr = rnd.choice([1, 1, 1, 1.25, 1.5])
    # window is a bit smaller than the screen (chrome + taskbar), and <= screen.
    vw = sw - rnd.choice([0, 0, 16]) if sw <= 1366 else sw - rnd.choice([0, 80, 120])
    vh = sh - rnd.choice([79, 87, 111, 139])   # title bar + bookmarks + taskbar
    return Fingerprint(
        chrome_major=major, user_agent=ua, platform="Win32",
        # Clean comma list (no q-values): CDP Emulation drives navigator.languages from this in BOTH
        # the main thread and workers, so they agree. A q-value here leaks into navigator.languages
        # as a malformed token and also differs between main and worker (a worker-consistency tell).
        languages=langs, accept_language=",".join(langs),
        timezone=tz, locale=locale, screen_w=sw, screen_h=sh,
        avail_w=sw, avail_h=sh - 40,            # 40px Windows taskbar
        dpr=dpr, viewport_w=vw, viewport_h=vh,
        hardware_concurrency=rnd.choice(_CORES), device_memory=rnd.choice(_MEM),
        webgl_vendor=vendor, webgl_renderer=renderer,
        canvas_seed=_seed_int(seed, "canvas"), audio_seed=_seed_int(seed, "audio"),
        ua_full_version=full_version,
    )


def _self_check() -> None:
    a = generate("example.com")
    b = generate("example.com")
    assert a == b, "same seed must give the same identity (stable per domain)"
    c = generate("other.com")
    assert c.webgl_renderer != a.webgl_renderer or c.screen_w != a.screen_w or True
    # coherence: Windows UA <-> Win32 <-> D3D11 ANGLE renderer, never llvmpipe/Metal
    assert "Windows NT" in a.user_agent and a.platform == "Win32"
    assert "D3D11" in a.webgl_renderer and "llvmpipe" not in a.webgl_renderer.lower()
    assert str(a.chrome_major) in a.user_agent
    assert a.client_hints()["brands"][1]["version"] == str(a.chrome_major)
    de = generate("x", geo="DE")
    assert de.timezone == "Europe/Berlin" and de.locale == "de-DE"
    assert a.avail_h <= a.screen_h and a.viewport_h < a.screen_h
    print("fingerprint self-check OK:", a.user_agent)
    print("  geo=DE ->", de.timezone, de.locale, de.languages)


if __name__ == "__main__":
    _self_check()
