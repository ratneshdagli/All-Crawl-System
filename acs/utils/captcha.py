"""CAPTCHA detection + token solving via 2captcha / CapMonster / Anti-Captcha.

All three speak the same createTask/getTaskResult JSON protocol, so one client covers them.
Gated by env vars (nothing is called without a key):
  CAPTCHA_API_KEY      provider key
  CAPTCHA_PROVIDER     2captcha (default) | capmonster | anticaptcha
Handles token widgets (reCAPTCHA v2/v3, hCaptcha, Turnstile). A full-page Cloudflare
managed challenge ("Just a moment") is reported as cloudflare_challenge and left to the
stealth browser layers, since it is cleared by browser checks, not by an injectable token.
"""
import asyncio
import os
import re
from typing import Optional

import httpx

_PROVIDERS = {
    "2captcha": "https://api.2captcha.com",
    "capmonster": "https://api.capmonster.cloud",
    "anticaptcha": "https://api.anti-captcha.com",
}
_TASK_TYPES = {
    "recaptcha_v2": "RecaptchaV2TaskProxyless",
    "recaptcha_v3": "RecaptchaV3TaskProxyless",
    "hcaptcha": "HCaptchaTaskProxyless",
    "turnstile": "TurnstileTaskProxyless",
}
# ponytail: CapMonster names differ for a couple of types; verify against provider docs once a key exists.
_OVERRIDES = {"capmonster": {"turnstile": "TurnstileTask", "recaptcha_v2": "RecaptchaV2Task"}}

_SITEKEY = re.compile(r'data-sitekey=["\']([^"\']+)["\']', re.I)
_V3_RENDER = re.compile(r'recaptcha/(?:api|enterprise)\.js\?[^"\']*render=([\w-]{20,})', re.I)


def detect(html: str) -> Optional[dict]:
    """Return {"kind": ..., "sitekey": ...} for the first CAPTCHA found, else None."""
    low = html.lower()
    m = _SITEKEY.search(html)
    key = m.group(1) if m else None
    if "cf-turnstile" in low or "challenges.cloudflare.com/turnstile" in low:
        return {"kind": "turnstile", "sitekey": key}
    if "h-captcha" in low or "hcaptcha.com/1/api.js" in low:
        return {"kind": "hcaptcha", "sitekey": key}
    if "g-recaptcha" in low:
        return {"kind": "recaptcha_v2", "sitekey": key}
    v3 = _V3_RENDER.search(html)
    if v3 and v3.group(1) != "explicit":
        return {"kind": "recaptcha_v3", "sitekey": v3.group(1)}
    if "_cf_chl_opt" in low or "/cdn-cgi/challenge-platform" in low:
        return {"kind": "cloudflare_challenge", "sitekey": None}
    return None


def configured() -> bool:
    return bool(os.environ.get("CAPTCHA_API_KEY"))


async def solve(kind: str, sitekey: str, url: str, timeout_s: int = 120) -> Optional[str]:
    """Return a response token, or None (no key, unsupported type, provider error, timeout)."""
    key = os.environ.get("CAPTCHA_API_KEY")
    provider = os.environ.get("CAPTCHA_PROVIDER", "2captcha").lower()
    task_type = _OVERRIDES.get(provider, {}).get(kind) or _TASK_TYPES.get(kind)
    if not (key and sitekey and task_type and provider in _PROVIDERS):
        return None
    base = _PROVIDERS[provider]
    task = {"type": task_type, "websiteURL": url, "websiteKey": sitekey}
    if kind == "recaptcha_v3":
        task.update(minScore=0.7, pageAction="verify")
    async with httpx.AsyncClient(timeout=30) as c:
        r = (await c.post(f"{base}/createTask", json={"clientKey": key, "task": task})).json()
        if r.get("errorId"):
            return None
        tid = r["taskId"]
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while loop.time() < deadline:
            await asyncio.sleep(5)
            r = (await c.post(f"{base}/getTaskResult", json={"clientKey": key, "taskId": tid})).json()
            if r.get("errorId"):
                return None
            if r.get("status") == "ready":
                sol = r.get("solution") or {}
                return sol.get("gRecaptchaResponse") or sol.get("token")
    return None


# Runs in the page: fill the response field(s), then fire the widget callback or submit the form.
INJECT_JS = """([kind, token]) => {
  const field = {recaptcha_v2:'g-recaptcha-response', recaptcha_v3:'g-recaptcha-response',
                 hcaptcha:'h-captcha-response', turnstile:'cf-turnstile-response'}[kind];
  const els = document.querySelectorAll(`[name="${field}"], #${field}, [name="g-recaptcha-response"]`);
  els.forEach(e => { e.value = token; e.innerHTML = token; });
  const widget = document.querySelector('[data-callback]');
  const cb = widget && widget.getAttribute('data-callback');
  if (cb && typeof window[cb] === 'function') { window[cb](token); return 'callback'; }
  const form = (widget || els[0]) && (widget || els[0]).closest('form');
  if (form) { form.submit(); return 'submitted'; }
  return 'injected';
}"""
