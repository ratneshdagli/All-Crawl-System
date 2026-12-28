// ACS Bridge: keeps one WebSocket to the ACS server on this PC and opens pages on request.
importScripts("acs_token.js");   // const ACS_TOKEN, written by ACS
importScripts("browser.js");     // op "browser": the agent's persistent tabs (see BROWSER_NOTES.md)

const WS_URL = "ws://127.0.0.1:8900/ext?token=" + encodeURIComponent(ACS_TOKEN);
const VERSION = chrome.runtime.getManifest().version;
let ws = null;
let acsWindowId = null;
const statusByTab = new Map();   // tabId -> HTTP status of its main document

// Never more than MAX_TABS ACS tabs open in your Chrome at once; extra requests wait their turn.
const MAX_TABS = 2;
let openTabs = 0;
const waiting = [];
async function oneTabAtATime(fn) {
  while (openTabs >= MAX_TABS) await new Promise((r) => waiting.push(r));
  openTabs++;
  try { return await fn(); } finally { openTabs--; const next = waiting.shift(); if (next) next(); }
}

function badge(on) {
  chrome.action.setBadgeText({ text: on ? "ON" : "OFF" });
  chrome.action.setBadgeBackgroundColor({ color: on ? "#16a34a" : "#9ca3af" });
}

function connect() {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) return;
  try { ws = new WebSocket(WS_URL); } catch (e) { badge(false); return; }
  let opened = false;
  ws.onopen = () => { opened = true; badge(true); ws.send(JSON.stringify({ hello: true, version: VERSION })); };
  // One quick redial after a drop; if ACS is really down the alarm below takes over.
  ws.onclose = () => { badge(false); ws = null; if (opened) setTimeout(connect, 1000); };
  ws.onerror = () => {};
  ws.onmessage = async (ev) => {
    const msg = JSON.parse(ev.data);
    let reply;
    try {
      if (msg.op === "fetch") reply = await oneTabAtATime(() => fetchPage(msg));
      else if (msg.op === "ask_google") reply = await oneTabAtATime(() => askGoogle(msg));
      else if (msg.op === "cookies") reply = await siteCookies(msg);
      else if (msg.op === "ping") reply = { ok: true };
      else if (msg.op === "browser") reply = await browserCmd(msg.cmd, msg.args || {});
      else if (msg.op === "reload") { await brHandOver().catch(() => {}); setTimeout(() => chrome.runtime.reload(), 300); reply = { ok: true }; }  // pick up new files
      else reply = { ok: false, error: "unknown op " + msg.op };
    } catch (e) {
      reply = { ok: false, error: String(e && e.message || e) };
    }
    if (ws && ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ id: msg.id, ...reply }));
  };
}

// Keep the service worker alive while connected, and reconnect when ACS comes back.
setInterval(() => { if (ws && ws.readyState === WebSocket.OPEN) ws.send('{"keepalive":1}'); }, 20000);
chrome.alarms.create("acs-reconnect", { periodInMinutes: 0.5 });
chrome.alarms.onAlarm.addListener(connect);
chrome.runtime.onStartup.addListener(connect);
chrome.runtime.onInstalled.addListener(connect);
connect();

chrome.webRequest.onCompleted.addListener(
  (d) => { if (d.type === "main_frame") statusByTab.set(d.tabId, d.statusCode); },
  { urls: ["<all_urls>"] });

// Chrome on Windows ignores state:"minimized" at creation (the window stayed on screen for the whole job), so the
// window is created unfocused and minimized straight after: on screen for a frame or so.
async function quietWindow(url) {
  const w = await chrome.windows.create({ url, focused: false });
  // not awaited: a fast page could finish loading before the caller starts listening for it
  chrome.windows.update(w.id, { state: "minimized" }).catch(() => {});
  return w;
}

// ONE window for everything ACS opens, kept (minimized, holding a blank tab) between jobs: creating a window is the
// only thing that still put ACS on screen. The blank tab is how it is found again after the worker restarts.
const PARK = "about:blank#acs";
const isPark = (t) => (t.url || t.pendingUrl) === PARK;
// The tabs ACS opened itself (and their popups), kept across worker restarts. Everything else is the owner's, whichever
// window it is in: Chrome opens their links in the window used last, which can be ACS's.
let acsOwned = null;
async function owned() {
  return acsOwned ||= new Set((await chrome.storage.session.get("acsOwned").catch(() => ({}))).acsOwned || []);
}
async function own(tabId, yes = true) {
  const s = await owned();
  if (yes) s.add(tabId); else if (!s.delete(tabId)) return;
  // ACS's tabs make no sound (a video page starts playing by itself); a tab handed back to the owner gets it back
  chrome.tabs.update(tabId, { muted: yes })?.catch?.(() => {});
  await chrome.storage.session.set({ acsOwned: [...s] }).catch(() => {});
}
let acsWindowFinding = null;
function acsWindow() {
  return acsWindowFinding ||= (async () => {
    const mine = await owned();
    for (const park of (await chrome.tabs.query({})).filter(isPark)) {
      const tabs = await chrome.tabs.query({ windowId: park.windowId });
      if (tabs.every((t) => isPark(t) || mine.has(t.id))) return park.windowId;
      await chrome.tabs.remove(park.id).catch(() => {});   // it holds tabs of the owner's: it is their window now
    }
    return (await quietWindow(PARK)).id;
  })().finally(() => { acsWindowFinding = null; });
}

// A tab of the owner's that landed in ACS's minimized window (a link clicked in another app): move it to theirs.
async function handBack(tabId) {
  await nap(700);   // a tab ACS is creating is in the list by now
  const t = await chrome.tabs.get(tabId).catch(() => null);
  if (!t || (await owned()).has(tabId) || isPark(t)) return;
  const all = await chrome.windows.getAll({ populate: true, windowTypes: ["normal"] });
  if (!all.some((w) => w.id === t.windowId && w.tabs.some(isPark))) return;   // not ACS's window
  const theirs = all.find((w) => w.id !== t.windowId && !w.incognito && !w.tabs.some(isPark));
  if (!theirs) return chrome.windows.create({ tabId, focused: true });
  await chrome.tabs.move(tabId, { windowId: theirs.id, index: -1 });
  await chrome.tabs.update(tabId, { active: true });
  await chrome.windows.update(theirs.id, { focused: true, ...(theirs.state === "minimized" ? { state: "normal" } : {}) });
}

async function openTab(url) {
  acsWindowId = await acsWindow();
  const tab = await chrome.tabs.create({ windowId: acsWindowId, url, active: false });
  await own(tab.id);
  return tab;
}

// A page ACS is working on can open popups or new tabs: Chrome shows those in a new window that takes focus and stays.
// They are minimized at once and remembered, so the job that caused them closes them.
const acsSpawned = new Map();   // tab id -> the tab that opened it
chrome.tabs.onCreated.addListener(async (t) => {
  const o = t.openerTabId == null ? null : await chrome.tabs.get(t.openerTabId).catch(() => null);
  if (!o || !((await owned()).has(o.id) || acsSpawned.has(o.id))) return handBack(t.id).catch(() => {});   // the owner's
  await own(t.id);
  acsSpawned.set(t.id, o.id);
  if (t.windowId !== o.windowId) {
    const tabs = await chrome.tabs.query({ windowId: t.windowId }).catch(() => []);
    if (!tabs.length || !tabs.every((x) => acsSpawned.has(x.id))) return;   // never a window that also holds a tab of yours
  }
  // a new tab also restores ACS's own window, a little after this event: minimize now and again shortly after
  for (const ms of [0, 60, 200, 600])
    setTimeout(() => chrome.windows.update(t.windowId, { state: "minimized" }).catch(() => {}), ms);
});
chrome.tabs.onRemoved.addListener((id) => { acsSpawned.delete(id); own(id, false); });

function waitForLoad(tabId, ms) {
  return new Promise((resolve) => {
    const done = () => { clearTimeout(timer); chrome.tabs.onUpdated.removeListener(onUpd); resolve(); };
    const onUpd = (id, info) => { if (id === tabId && info.status === "complete") done(); };
    const timer = setTimeout(done, ms);
    chrome.tabs.onUpdated.addListener(onUpd);
  });
}

// One read-only page step, run inside the tab. Clicking anything that would submit a form is refused.
function pageStep(kind, arg) {
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms * (0.8 + Math.random() * 0.5)));   // never the same pace twice
  return (async () => {
    if (kind === "scroll") {
      if (String(arg) === "bottom") {
        for (let i = 0; i < 25; i++) {
          const h = document.documentElement.scrollHeight;
          window.scrollBy(0, 500 + Math.random() * 600);
          window.dispatchEvent(new Event("scroll"));   // a window nobody is looking at draws no frames, so no real scroll event
          await sleep(700);
          if (scrollY + innerHeight >= document.documentElement.scrollHeight - 5 &&
              document.documentElement.scrollHeight === h) break;
        }
      } else { window.scrollBy(0, Number(arg) || 0); window.dispatchEvent(new Event("scroll")); await sleep(700); }
      return "ok";
    }
    if (kind === "wait") { await sleep(Math.min(Number(arg) || 0, 15000)); return "ok"; }
    if (kind === "wait_for") {
      for (let t = 0; t < 10000; t += 250) { if (document.querySelector(arg)) return "ok"; await sleep(250); }
      return "failed (not found within 10 s)";
    }
    if (kind === "fill") {
      const el = ([...document.querySelectorAll(arg.selector)].find((e) => e.getBoundingClientRect().width) || document.querySelector(arg.selector));
      if (!el) return "failed (no element matches)";
      el.scrollIntoView({ block: "center" }); el.focus();
      if (el.isContentEditable) { el.textContent = arg.text; }
      else {   // the native setter, so React-style pages notice the change
        const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
        Object.getOwnPropertyDescriptor(proto, "value").set.call(el, arg.text);
      }
      el.dispatchEvent(new Event("input", { bubbles: true })); el.dispatchEvent(new Event("change", { bubbles: true }));
      await sleep(300);
      return "ok";
    }
    if (kind === "click" || kind === "submit") {
      const el = ([...document.querySelectorAll(arg)].find((e) => e.getBoundingClientRect().width) || document.querySelector(arg));
      if (!el) return "failed (no element matches)";
      if (kind === "click" && el.closest("form") && (el.type === "submit" || el.tagName === "INPUT" ||
          (el.tagName === "BUTTON" && !el.getAttribute("type"))))
        return "refused (this button submits a form: use {\"submit\": \"<selector>\"} to press it on purpose)";
      el.scrollIntoView({ block: "center" });
      const r = el.getBoundingClientRect(), o = { bubbles: true, cancelable: true, view: window,
        clientX: r.left + r.width * (0.3 + Math.random() * 0.4), clientY: r.top + r.height * (0.3 + Math.random() * 0.4) };
      for (const t of ["pointerover", "mouseover", "pointermove", "mousemove", "pointerdown", "mousedown"]) el.dispatchEvent(new MouseEvent(t, o));
      await sleep(70);   // press-to-release gap, like a finger
      for (const t of ["pointerup", "mouseup"]) el.dispatchEvent(new MouseEvent(t, o));
      el.click();     // no waiting in here: if the click opens a new page, this script dies with the old one
      return "ok";
    }
    return "failed (unknown step)";
  })();
}

// ---- Real input: Chrome's debugging interface sends mouse moves, clicks and wheel turns the page sees as a
// real mouse (isTrusted = true), unlike in-page scripts. The pointer is virtual: your own mouse is never touched.
// Chrome shows a "debugging this browser" bar in the ACS window only while it is attached; if attaching fails
// (DevTools open on that tab) the steps fall back to the in-page versions above.
const rnd = (a, b) => a + Math.random() * (b - a);
const nap = (ms) => new Promise((r) => setTimeout(r, ms));
const inPage = async (tabId, func, args = []) =>
  (await chrome.scripting.executeScript({ target: { tabId }, func, args }))[0].result;

async function realScroll(send, tabId, arg) {
  const vp = await inPage(tabId, () => ({ w: innerWidth, h: innerHeight }));
  const at = () => ({ x: rnd(vp.w * 0.3, vp.w * 0.7), y: rnd(vp.h * 0.3, vp.h * 0.7) });
  const wheel = async (dy) => { const p = at(); await send("Input.dispatchMouseEvent", { type: "mouseWheel", x: p.x, y: p.y, deltaX: 0, deltaY: dy }); };
  if (String(arg) !== "bottom") { await wheel(Number(arg) || 0); await nap(rnd(400, 900)); return "ok (real input)"; }
  for (let i = 0; i < 25; i++) {
    const h = await inPage(tabId, () => document.documentElement.scrollHeight);
    await wheel(rnd(450, 800));
    await nap(rnd(350, 1000));
    const st = await inPage(tabId, () => ({ h: document.documentElement.scrollHeight, end: scrollY + innerHeight >= document.documentElement.scrollHeight - 5 }));
    if (st.end && st.h === h) break;
  }
  return "ok (real input)";
}

async function realClick(send, tabId, selector, forText = false, noAck = false) {
  const t = await inPage(tabId, (sel, forText) => {
    const el = ([...document.querySelectorAll(sel)].find((e) => e.getBoundingClientRect().width) || document.querySelector(sel));
    if (!el) return { err: "failed (no element matches)" };
    if (!forText && el.closest("form") && (el.type === "submit" || el.tagName === "INPUT" || (el.tagName === "BUTTON" && !el.getAttribute("type"))))
      return { err: "refused (this button submits a form: use {\"submit\": \"<selector>\"} to press it on purpose)" };
    el.scrollIntoView({ block: "center" });
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) return { err: "failed (element is not visible)" };
    return { x: r.left + r.width * (0.3 + Math.random() * 0.4), y: r.top + r.height * (0.3 + Math.random() * 0.4), vw: innerWidth, vh: innerHeight };
  }, [selector, forText]);
  if (t.err) return t.err;
  await nap(rnd(250, 600));                       // let the smooth scroll settle
  const r2 = await inPage(tabId, (sel) => { const r = ([...document.querySelectorAll(sel)].find((e) => e.getBoundingClientRect().width) || document.querySelector(sel)).getBoundingClientRect(); return { x: r.left, y: r.top, w: r.width, h: r.height }; }, [selector]);
  const x = r2.x + r2.w * rnd(0.3, 0.7), y = r2.y + r2.h * rnd(0.3, 0.7);
  // curved path from a random start in the viewport to the target
  const sx = rnd(t.vw * 0.1, t.vw * 0.9), sy = rnd(t.vh * 0.1, t.vh * 0.9);
  const cx = (sx + x) / 2 + rnd(-120, 120), cy = (sy + y) / 2 + rnd(-120, 120);
  const n = Math.floor(rnd(12, 22));
  for (let i = 1; i <= n; i++) {
    const u = i / n, v = 1 - u;
    const move = send("Input.dispatchMouseEvent", { type: "mouseMoved", x: v * v * sx + 2 * v * u * cx + u * u * x, y: v * v * sy + 2 * v * u * cy + u * u * y });
    // A background tab next to a busy one confirms each move about a second late (14 s for one click): with noAck the
    // same path goes out at the same pace without waiting for each one.
    if (noAck) move.catch(() => {}); else await move;
    await nap(noAck ? rnd(20, 45) : rnd(6, 22))   /* unconfirmed moves: about half a second for the whole path, like a hand */;
  }
  await nap(rnd(120, 420));                        // hover, then press
  await send("Input.dispatchMouseEvent", { type: "mousePressed", x, y, button: "left", buttons: 1, clickCount: 1 });
  await nap(rnd(45, 130));
  await send("Input.dispatchMouseEvent", { type: "mouseReleased", x, y, button: "left", buttons: 0, clickCount: 1 });
  return "ok (real input)";
}

// Runs scroll/click steps with real input when the debugger can attach; returns null when it cannot.
async function realStep(tabId, kind, arg, held = false) {   // held: the caller already attached the debugger
  if (kind !== "scroll" && kind !== "click" && kind !== "submit") return null;
  const target = { tabId };
  if (!held) try { await chrome.debugger.attach(target, "1.3"); } catch (e) { return null; }
  try {
    // A command Chrome never acknowledges (window nobody is looking at) must not hang the whole fetch.
    const send = (m, p) => Promise.race([chrome.debugger.sendCommand(target, m, p),
      new Promise((_, rej) => setTimeout(() => rej(new Error("debugger command timed out: " + m)), 4000))]);
    await send("Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});   // page believes it has focus
    return kind === "scroll" ? await realScroll(send, tabId, arg) : await realClick(send, tabId, arg, kind === "submit");
  } catch (e) { return null; }
  finally { if (!held) chrome.debugger.detach(target).catch(() => {}); }
}

// The ACS window stays minimized (restoring it popped Chrome over your other apps). A minimized window draws nothing,
// so while attached the page is told it has focus (frames, lazy loading, input all work) and is given a viewport size.
async function wake(target, width, height) {
  const send = (m, p) => chrome.debugger.sendCommand(target, m, p).catch(() => {});
  await send("Emulation.setFocusEmulationEnabled", { enabled: true });
  await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 0, mobile: false });
}

// A minimized window draws a frame only when something changes, so a screenshot can wait for ever. Toggling the
// page's default background (invisible, nothing on the page is touched) makes Chrome draw until the capture is done.
async function shoot(send, params) {
  let done = false;
  const shot = send("Page.captureScreenshot", params, 15000).finally(() => { done = true; });
  shot.catch(() => {});
  for (let i = 0; !done && i < 40; i++) {
    await nap(200);
    if (!done) await send("Emulation.setDefaultBackgroundColorOverride", i % 2 ? {} : { color: { r: 255, g: 255, b: 254, a: 1 } }).catch(() => {});
  }
  await send("Emulation.setDefaultBackgroundColorOverride", {}).catch(() => {});
  return shot;
}

// Full-page screenshot of a tab through the debugger (the Chrome is already running, so this costs almost no memory).
async function shotTab(tab, mobile) {
  const target = { tabId: tab.id };
  await chrome.debugger.attach(target, "1.3");
  try {
    const send = (m, p) => Promise.race([chrome.debugger.sendCommand(target, m, p),
      new Promise((_, rej) => setTimeout(() => rej(new Error("debugger command timed out: " + m)), 15000))]);
    await wake(target, mobile ? 420 : 1264, 800);
    await new Promise((r) => setTimeout(r, 600));
    const lm = await send("Page.getLayoutMetrics");
    const cs = lm.cssContentSize || lm.contentSize;
    const h = Math.min(Math.ceil(cs.height), 8000), w = Math.ceil(cs.width);
    const r = await shoot(send, { format: "jpeg", quality: 70, captureBeyondViewport: true,
      clip: { x: 0, y: 0, width: w, height: h, scale: 1 } });
    return r.data;
  } finally { chrome.debugger.detach(target).catch(() => {}); }
}

async function fetchPage({ url, wait_ms = 2000, timeout = 30, scroll = false, actions = [], shot = "" }) {
  if (!/^https?:\/\//i.test(url)) return { ok: false, error: "only http(s) URLs" };
  const tab = await openTab(url);
  const deadline = Date.now() + timeout * 1000;
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const read = async () => (await chrome.scripting.executeScript({
    target: { tabId: tab.id },
    func: () => ({ html: document.documentElement.outerHTML, url: location.href, title: document.title }),
  }))[0].result;
  // "Checking your browser" screens (DataDome, Cloudflare) clear by themselves in a real browser: wait them out.
  // Nothing is clicked or solved; a real puzzle just stays until the deadline and ACS reports the challenge.
  const checking = (p) => /just a moment|checking your browser|please wait/i.test(p.title || "") ||
    /captcha-delivery\.com\/interstitial|challenges\.cloudflare\.com|cf-chl-/i.test(p.html || "");
  let held = false;   // debugger kept attached for the steps
  try {
    await waitForLoad(tab.id, timeout * 1000);
    await sleep(Math.min(wait_ms, 15000));
    let page = await read();
    while (checking(page) && Date.now() + 2000 < deadline) {
      await sleep(2000);
      page = await read().catch(() => page);   // the page may be mid-navigation
    }
    const steps = (scroll ? [{ scroll: "bottom" }] : []).concat(actions || []);
    const action_log = [];
    // Pages only load lazy sections while they are drawn: stay attached and keep the page "focused" through the steps.
    if (steps.length) {
      held = await chrome.debugger.attach({ tabId: tab.id }, "1.3").then(() => true, () => false);
      if (held) await wake({ tabId: tab.id }, 1084, 700);
    }
    for (const step of steps) {
      const [kind, arg] = Object.entries(step)[0];
      try {
        let r = await realStep(tab.id, kind, arg, held);   // real mouse events first
        if (r === null) r = (await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: pageStep,
                                                                   args: [kind, arg] }))[0].result;
        action_log.push(`${kind} ${kind === "fill" ? arg.selector : arg}: ${r}`);   // never log what was typed
        if (kind === "click" || kind === "submit") await sleep(1200);
      } catch (e) { action_log.push(`${kind} ${kind === "fill" ? arg.selector : arg}: failed (${String(e && e.message || e).slice(0, 120)})`); }
    }
    if (steps.length) {
      if ((await chrome.tabs.get(tab.id)).status === "loading") await waitForLoad(tab.id, 10000);  // a click navigated
      page = await read().catch(() => page);
    }
    if (held) { await chrome.debugger.detach({ tabId: tab.id }).catch(() => {}); held = false; }
    let shot_b64 = null;
    if (shot) { try { shot_b64 = await shotTab(tab, shot === "mobile"); } catch (e) { action_log.push("screenshot failed: " + String(e && e.message || e).slice(0, 120)); } }
    return { ok: true, status: statusByTab.get(tab.id) ?? null, action_log, shot_b64, ...page };
  } finally {
    if (held) chrome.debugger.detach({ tabId: tab.id }).catch(() => {});
    statusByTab.delete(tab.id);
    for (const [id, opener] of acsSpawned) if (opener === tab.id) chrome.tabs.remove(id).catch(() => {});
    chrome.tabs.remove(tab.id).catch(() => {});
  }
}

// Cookies of ONE site (e.g. youtube.com), so local ACS can download with your login.
async function siteCookies({ domain }) {
  if (!/^[a-z0-9.-]+\.[a-z]{2,}$/i.test(domain || "")) return { ok: false, error: "bad domain" };
  const cookies = await chrome.cookies.getAll({ domain });
  return { ok: true, cookies: cookies.map((c) => ({ domain: c.domain, path: c.path, secure: c.secure,
    expires: c.expirationDate ? Math.floor(c.expirationDate) : 0, name: c.name, value: c.value,
    hostOnly: c.hostOnly })) };
}

// ---- Ask Google AI Mode: a new tab in YOUR Chrome (your Google login), the question typed key by key with real
// keyboard input, the streamed answer read when it stops growing. Only ever opens google.com.
async function typeText(send, text) {
  for (const ch of text) {
    if (/^[ -~]$/.test(ch)) {
      await send("Input.dispatchKeyEvent", { type: "keyDown", key: ch, text: ch, unmodifiedText: ch });
      await send("Input.dispatchKeyEvent", { type: "keyUp", key: ch });
    } else {
      await send("Input.insertText", { text: ch });
    }
    await nap(rnd(45, 150) + (Math.random() < 0.08 ? rnd(200, 600) : 0));   // uneven rhythm, the odd pause
  }
}

async function askGoogle({ query, timeout = 90 }) {
  if (!query || !String(query).trim()) return { ok: false, error: "empty query" };
  const tab = await openTab("https://www.google.com/search?udm=50");
  const target = { tabId: tab.id };
  const deadline = Date.now() + timeout * 1000;
  let attached = false;
  try {
    await waitForLoad(tab.id, 20000);
    await nap(1500);
    // Google's "unusual traffic" page: never touched. ACS stops asking for a while (server.py).
    const stopped = async () => /\/sorry\//.test((await chrome.tabs.get(tab.id)).url || "");
    const refused = { ok: false, blocked: true, error: "Google showed its unusual-traffic check; ACS does not solve it. Use research(query, mode='answer') instead." };
    if (await stopped()) return refused;
    await chrome.debugger.attach(target, "1.3"); attached = true;
    const send = (m, p) => Promise.race([chrome.debugger.sendCommand(target, m, p),
      new Promise((_, rej) => setTimeout(() => rej(new Error("debugger command timed out: " + m)), 5000))]);
    await wake(target, 1084, 700);
    const box = 'textarea, input[name="q"], [role="textbox"], [contenteditable="true"]';
    const c = await realClick(send, tab.id, box, true, true);
    if (!String(c).startsWith("ok")) return { ok: false, error: "AI Mode input box not found: " + c };
    await nap(rnd(300, 800));
    const q = String(query).trim();
    // One trusted insert instead of ~130 ms per key (about 20 s for a 154-char query) and 2 debugger calls
    // per key (those are what time out when the PC is busy). Falls back to key-by-key if the box stays empty.
    const inserted = await send("Input.insertText", { text: q }).then(() => true, () => false);
    // -1 = could not read the box back: assume the insert worked, never type the query a second time
    const got = inserted ? await inPage(tab.id, () => { const e = document.activeElement; return ((e && (e.value ?? e.innerText)) || "").length; }).catch(() => -1) : 0;
    if (got === 0) await typeText(send, q);
    await nap(rnd(300, 700));
    await send("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, text: String.fromCharCode(13) });
    await send("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13 });
    // Wait for the answer to stream in: done when the page text stops growing for ~6 s.
    let last = -1, still = 0, text = "";
    await nap(4000);
    while (Date.now() < deadline) {
      text = await inPage(tab.id, () => document.body.innerText);
      if (text.length === last && text.length > 300) { if (++still >= 4) break; } else { still = 0; last = text.length; }
      await nap(1500);
    }
    if (await stopped()) return refused;
    const page = await inPage(tab.id, () => ({ url: location.href, title: document.title }));
    const links = await inPage(tab.id, () => {
      const seen = new Set(), out = [];
      for (const a of document.querySelectorAll('a[href^="http"]')) {
        let u; try { u = new URL(a.href); } catch (e) { continue; }
        if (/(^|\.)google\.[a-z.]+$/.test(u.hostname) || seen.has(a.href)) continue;
        seen.add(a.href);
        out.push({ url: a.href, title: (a.getAttribute("aria-label") || a.innerText || "").trim().split(String.fromCharCode(10))[0].slice(0, 140) });
      }
      return out.slice(0, 20);
    });
    return { ok: true, text, links, url: page.url, title: page.title, complete: still >= 4 };
  } finally {
    if (attached) chrome.debugger.detach(target).catch(() => {});
    chrome.tabs.remove(tab.id).catch(() => {});
  }
}
