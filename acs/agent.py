"""LLM-driven browser agent. Gemini (vision) or Groq/LMStudio (HTML+vision) plans, Playwright executes.

Called by server.py POST /agent. Streams events as dicts.
Event types: step | step_error | done | error
"""
import asyncio, base64, json, os, re, time
from typing import AsyncIterator, Optional
import httpx

from acs.config import GEMINI_BASE, GEMINI_HEADERS, GROQ_BASE, GROQ_HEADERS, GROQ_MODEL, need_model
from acs.utils import claude_cli
LM_BASE = os.environ.get("LM_STUDIO_URL", "http://localhost:1234/v1")

DEFAULT_MODELS = {
    "claude": "",             # ACS_CLAUDE_MODEL, default haiku
    "gemini": "gemini-2.0-flash",
    "groq": GROQ_MODEL,
    "lmstudio": "local-model",
}

_SYS = """You are a browser automation agent controlling Chromium to accomplish this task: {task}

Analyze the page and return the NEXT single action as JSON only (no markdown, no extra text):
{{"action":"click|type|scroll|select|goto|wait|done",
  "selector":"CSS selector (for click/type/select — prefer #id, [data-testid=], [aria-label=])",
  "text":"text to type",
  "value":"option value for select",
  "url":"full URL for goto",
  "direction":"down|up",
  "amount":500,
  "result":{{"key":"value"}},
  "reason":"one-line why (required)"}}

Rules:
- Use action="done" with result={{...}} when task is fully complete or impossible.
- For form fills: type into the field, then click the submit button.
- Prefer specific selectors: #id > [data-testid] > [aria-label] > .class > tag
- If a cookie/GDPR banner is visible, click accept first before doing anything else.
- Never loop — if the same action fails twice, try a different approach or return done.
- For date inputs: use action="type" with YYYY-MM-DD format; for date pickers use click to open then type or select the date parts individually.
- For dropdown/select date fields (day/month/year as separate selects): use action="select" on each one in order."""


async def _shot(page) -> str:
    buf = await page.screenshot(type="jpeg", quality=65, full_page=False)
    return base64.b64encode(buf).decode()


async def _page_elements(page) -> str:
    try:
        els = await page.evaluate("""() => {
            const tags = 'a,button,input,select,textarea,[role=button],[onclick]';
            return [...document.querySelectorAll(tags)].slice(0, 60).map(el => {
                const r = el.getBoundingClientRect();
                if (r.width < 2 || r.height < 2) return null;
                return {
                    tag: el.tagName.toLowerCase(),
                    id: el.id || null,
                    name: el.name || null,
                    type: el.type || null,
                    text: (el.innerText||el.value||el.placeholder||'').trim().slice(0, 60),
                    href: el.href ? el.href.slice(0,80) : null,
                    al: el.getAttribute('aria-label')||null,
                    dt: el.getAttribute('data-testid')||null,
                };
            }).filter(Boolean);
        }""")
        lines = []
        for e in (els or []):
            parts = [e["tag"]]
            if e.get("id"):   parts.append(f"#{e['id']}")
            if e.get("dt"):   parts.append(f'[data-testid="{e["dt"]}"]')
            if e.get("al"):   parts.append(f'[aria-label="{e["al"]}"]')
            if e.get("name"): parts.append(f'[name="{e["name"]}"]')
            if e.get("text"): parts.append(f'"{e["text"]}"')
            if e.get("href"): parts.append(f'-> {e["href"]}')
            lines.append(" ".join(parts))
        return "\n".join(lines[:40]) or "(no interactive elements found)"
    except Exception:
        return "(could not read DOM)"


def _parse(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        parts = text.split("```")
        body = parts[1] if len(parts) > 1 else ""
        text = body[4:].strip() if body.startswith("json") else body.strip()
    try:
        return json.loads(text)
    except Exception:
        m = re.search(r'\{.*\}', text, re.DOTALL)
        if m:
            try:
                return json.loads(m.group())
            except Exception:
                pass
    return {"action": "done", "result": {"error": "LLM returned invalid JSON"}, "reason": "parse error"}


def _build_prompt(task: str, url: str, elements: str, history: list) -> str:
    p = _SYS.format(task=task)
    if history:
        p += f"\n\nSteps taken so far: {json.dumps(history[-6:])}"
    p += f"\n\nCurrent URL: {url}\nVisible interactive elements:\n{elements}"
    return p


async def _gemini(shot: str, task: str, url: str, elements: str, history: list, model: str) -> dict:
    prompt = _build_prompt(task, url, elements, history)
    async with httpx.AsyncClient(timeout=40) as c:
        r = await c.post(f"{GEMINI_BASE}/models/{model}:generateContent", headers=GEMINI_HEADERS, json={
            "contents": [{"parts": [
                {"inlineData": {"mimeType": "image/jpeg", "data": shot}},
                {"text": prompt},
            ]}],
            "generationConfig": {"temperature": 0.1},
        })
        r.raise_for_status()
        return _parse(r.json()["candidates"][0]["content"]["parts"][0]["text"])


async def _openai_compat(shot: Optional[str], task: str, url: str, elements: str,
                          history: list, model: str, base: str) -> dict:
    need_model(model)
    prompt = _build_prompt(task, url, elements, history)
    content = []
    if shot:
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{shot}"}})
    content.append({"type": "text", "text": prompt})
    async with httpx.AsyncClient(timeout=40) as c:
        r = await c.post(f"{base}/chat/completions",
                         headers=GROQ_HEADERS if base == GROQ_BASE else {"Authorization": "Bearer dummy"},
                         json={"model": model,
                               "messages": [{"role": "user", "content": content}],
                               "temperature": 0.1})
        r.raise_for_status()
        return _parse(r.json()["choices"][0]["message"]["content"])


async def _call_with_retry(req, shot: str, url: str, elements: str, history: list, model: str) -> dict:
    """Bug 10: retry on 429 with backoff; fall back to groq when gemini exhausts retries."""
    backends = [(req.ai_backend, model)]
    if req.ai_backend == "gemini":
        backends.append(("groq", DEFAULT_MODELS["groq"]))  # groq fallback
    last_exc = None
    for b_name, b_model in backends:
        for attempt in range(3):
            try:
                if b_name == "claude":
                    prompt = _build_prompt(req.task, url, elements, history)
                    return _parse(await claude_cli.ask(prompt, shot or None, b_model or None))
                if b_name == "gemini":
                    return await _gemini(shot, req.task, url, elements, history, b_model)
                base = GROQ_BASE if b_name == "groq" else getattr(req, "lmstudio_url", LM_BASE)
                return await _openai_compat(shot, req.task, url, elements, history, b_model, base)
            except httpx.HTTPStatusError as e:
                last_exc = e
                if e.response.status_code == 429:
                    await asyncio.sleep(2 ** attempt)
                    continue
                break  # non-429 → try next backend
            except Exception as e:
                last_exc = e
                break  # connection/timeout → try next backend
    raise last_exc or RuntimeError("All LLM backends failed")


async def run_stream(req) -> AsyncIterator[dict]:
    """Yield step/done/error events. req: AgentRequest from models.py. Holds one machine-wide browser slot."""
    from acs.utils.limits import Busy, browser_slot
    try:
        async with browser_slot(wait=60):
            async for ev in _run_stream(req):
                yield ev
    except Busy as e:
        yield {"type": "error", "error": str(e), "elapsed": 0.0}


async def _run_stream(req) -> AsyncIterator[dict]:
    t0 = time.monotonic()

    # C1: only http/https — reject file:, data:, ftp:, etc.
    import urllib.parse as _up
    _parsed = _up.urlparse(req.url)
    if _parsed.scheme not in ("http", "https"):
        yield {"type": "error", "error": f"Scheme '{_parsed.scheme}' not allowed; use http or https", "elapsed": 0.0}
        return

    # Bug I: SSRF guard
    if not getattr(req, "allow_private", False):
        from acs.utils.netguard import private_host_reason
        ssrf = await private_host_reason(req.url)
        if ssrf:
            yield {"type": "error", "error": ssrf, "elapsed": 0.0}
            return

    model = req.ai_model or DEFAULT_MODELS.get(req.ai_backend, "gemini-2.0-flash")
    history = []
    use_cdp = getattr(req, "use_cdp", False)
    cdp_url = getattr(req, "cdp_url", "http://localhost:9222")

    from playwright.async_api import async_playwright     # optional dependency: the light install has no browser
    from acs.layers._browser import started
    async with started(async_playwright()) as pw:
        if use_cdp:
            browser = await pw.chromium.connect_over_cdp(cdp_url, timeout=10000)
            # Bug A: always create a new page — never adopt user's existing tabs
            ctx = browser.contexts[0] if browser.contexts else await browser.new_context()
        else:
            from acs.utils import egress
            browser = await pw.chromium.launch(
                headless=True, proxy=await egress.for_browser(req), args=[
                    "--disable-blink-features=AutomationControlled",
                    "--disable-http2",
                    "--no-sandbox",
                    "--disable-dev-shm-usage",
                ])
            ctx = await browser.new_context(
                viewport={"width": 1280, "height": 800},
                user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                            "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
                locale="en-US")
        page = await ctx.new_page()
        from acs.utils.netguard import guard_page, redirect_reason
        await guard_page(page, req)

        try:
            await page.goto(req.url, wait_until="domcontentloaded", timeout=req.timeout * 1000)
            await page.wait_for_timeout(1500)
        except Exception as e:
            yield {"type": "error", "error": f"Navigation failed: {e}",
                   "elapsed": time.monotonic() - t0}
            await page.close()
            if not use_cdp:
                await browser.close()
            return

        # C2: enforce overall wall-clock deadline; also limit consecutive LLM errors
        deadline = t0 + req.timeout
        n = 0          # real action steps (LLM errors don't count)
        llm_errors = 0 # consecutive LLM failures — stop after 3
        while n < req.max_steps and time.monotonic() < deadline:
            n_display = n + 1
            # Redirects and clicks can land somewhere private: stop before reading the page.
            if page.url != req.url and await redirect_reason(req, page.url):
                yield {"type": "error", "error": "Blocked: page navigated to a private address",
                       "elapsed": time.monotonic() - t0}
                await page.close()
                if not use_cdp:
                    await browser.close()
                return
            shot = await _shot(page)
            elements = await _page_elements(page)
            current_url = page.url

            # Bug 10: retry on 429 with backoff; fall back groq when gemini rate-limits
            # C2: wrap each LLM call in remaining-time budget
            remaining = max(1.0, deadline - time.monotonic())
            try:
                action = await asyncio.wait_for(
                    _call_with_retry(req, shot, current_url, elements, history, model),
                    timeout=remaining)
                llm_errors = 0  # reset on success
            except Exception as e:
                llm_errors += 1
                yield {"type": "step_error", "step": n_display, "error": f"LLM: {e}",
                       "screenshot_b64": shot, "elapsed": time.monotonic() - t0}
                if llm_errors >= 3:
                    break  # stop looping on persistent LLM failure
                await asyncio.sleep(1)
                continue  # Bug 8: don't increment n — LLM error is not a real step

            n += 1  # Bug 8: count only after a successful LLM response
            llm_errors = 0
            act = action.get("action", "done")
            reason = action.get("reason", "")
            history.append({"step": n, "action": act, "detail": reason, "url": current_url})

            yield {"type": "step", "step": n, "action": act, "detail": reason,
                   "url": current_url, "screenshot_b64": shot,
                   "selector": action.get("selector"), "text_to_type": action.get("text")}

            if act == "done":
                yield {"type": "done", "success": True,
                       "result": action.get("result", {}),
                       "steps": history, "elapsed": time.monotonic() - t0}
                await page.close()
                if not use_cdp:
                    await browser.close()
                return

            # Execute
            try:
                if act == "click":
                    sel = action.get("selector", "")
                    # Bug 9: translate jQuery :contains() → Playwright :has-text()
                    if sel:
                        sel = re.sub(r':contains\((["\'])(.*?)\1\)', r':has-text(\1\2\1)', sel)
                    if sel:
                        await page.click(sel, timeout=5000)
                    else:
                        await page.locator("button:visible").first.click(timeout=3000)
                elif act == "type":
                    sel = action.get("selector") or "input:visible"
                    await page.fill(sel, action.get("text", ""), timeout=5000)
                elif act == "scroll":
                    amt = int(action.get("amount", 600))
                    if action.get("direction") == "up":
                        amt = -amt
                    await page.evaluate(f"window.scrollBy(0, {amt})")
                elif act == "select":
                    await page.select_option(action["selector"],
                                             value=action.get("value", ""), timeout=5000)
                elif act == "goto":
                    _goto_url = action.get("url", "")
                    _goto_p = __import__("urllib.parse", fromlist=["urlparse"]).urlparse(_goto_url)
                    if _goto_p.scheme not in ("http", "https"):
                        yield {"type": "step_error", "step": n, "error": f"goto blocked: scheme '{_goto_p.scheme}' not allowed"}
                        continue
                    if not getattr(req, "allow_private", False):
                        from acs.utils.netguard import private_host_reason as _phr
                        _ssrf = await _phr(_goto_url)
                        if _ssrf:
                            yield {"type": "step_error", "step": n, "error": f"goto blocked: {_ssrf}"}
                            continue
                    await page.goto(_goto_url, wait_until="domcontentloaded", timeout=30000)
                elif act == "wait":
                    await page.wait_for_timeout(2000)
                # extract/other: just screenshot and re-ask
                await page.wait_for_timeout(1200)
            except Exception as e:
                yield {"type": "step_error", "step": n, "error": str(e)}

        # C2: loop exited — either max_steps, deadline, or 3 consecutive LLM errors
        try:
            final_shot = await _shot(page)
            last_url = page.url
            partial_text = (await page.inner_text("body")).strip()[:2000]
        except Exception:
            final_shot = ""
            last_url = page.url if page else req.url
            partial_text = ""
        timed_out = time.monotonic() >= deadline
        reason = "timeout" if timed_out else ("llm_errors" if llm_errors >= 3 else "max_steps")
        yield {"type": "done", "success": False,
               "result": {"error": reason, "last_url": last_url, "partial_content": partial_text},
               "steps": history, "elapsed": time.monotonic() - t0,
               "screenshot_b64": final_shot}
        try:
            await page.close()
        except Exception:
            pass
        if not use_cdp:
            try:
                await browser.close()
            except Exception:
                pass
