// ACS browser tool (op "browser"): persistent agent tabs, element refs, real input, console/network capture,
// screenshots, eval, dialogs. Loaded by background.js with importScripts; shares its worker scope, so it reuses
// rnd, nap, typeText and statusByTab from there. The act kinds live in browser_act.js. See BROWSER_NOTES.md.
importScripts("browser_helpers.js", "browser_act.js");

const BR_PAGE_V = 2;                   // must match __acsAgentV in browser_page.js
const BR_MAX_TABS = 8;
const BR_IDLE_DETACH_MS = 5 * 60 * 1000;   // the debugger leaves tabs idle this long
const BR_GLOBAL = new Set(["tabs", "open", "use", "close", "status", "record"]);   // not tied to one tab's queue
const BR_LONG = new Set(["open", "navigate", "wait"]);                    // honour args.timeout (max 120 s)

const brTabs = new Map();   // tabId -> {adopted, last}   (kept in chrome.storage.session too)
const brDbg = new Map();    // tabId -> debugger state (brNewDbg)
const brQ = new Map();      // tabId -> tail of that tab's command chain
const brBusy = new Map();   // tabId -> the work still running there, even after its caller was told it timed out
const brSnap = new Map();   // tabId -> text of the last snapshot (for diff)
const brRec = new Map();    // tabId -> recorded jpeg frames
let brOpening = 0;
let brCurrent = null, brWin = null, brLoaded = null;

// ---------------------------------------------------------------- state that survives a worker restart
const brState = () => ({ tabs: [...brTabs], current: brCurrent, win: brWin });
function brSave() { return chrome.storage.session.set({ acsBrowser: brState() }).catch(() => {}); }
// Before a reload, so the tabs stay ours afterwards and can still be closed.
async function brHandOver() { await brLoad(); await chrome.storage.local.set({ acsReload: brState() }).catch(() => {}); }
function brLoad() {
  return brLoaded || (brLoaded = (async () => {
    let s = (await chrome.storage.session.get("acsBrowser").catch(() => ({}))).acsBrowser;
    if (!s) {   // an extension reload empties session storage but keeps the tabs: take over the note left for it
      s = (await chrome.storage.local.get("acsReload").catch(() => ({}))).acsReload;
      await chrome.storage.local.remove("acsReload").catch(() => {});
    }
    if (!s) return;
    for (const [id, v] of s.tabs || []) if (await chrome.tabs.get(id).catch(() => null)) brTabs.set(id, v);
    brCurrent = brTabs.has(s.current) ? s.current : null;
    brWin = s.win ?? null;
  })());
}
function brTouch(tabId) { const t = brTabs.get(tabId); if (t) { t.last = Date.now(); brSave(); } }

// ---------------------------------------------------------------- debugger
function brNewDbg() {
  return { attached: false, attaching: null, failReason: null, last: Date.now(), console: [], net: new Map(),
    netList: [], inflight: new Map(), netLast: 0, sessions: new Map(), contexts: new Map(), dialog: null,
    dialogsSeen: [], mouse: null, dragData: null, mainFrame: null };
}

function brSend(tabId, method, params = {}, ms = 4000, sessionId) {
  if (method.startsWith("Input.")) ms = Math.max(ms, 12000);   // a busy page answers input events late, not never
  const target = sessionId ? { tabId, sessionId } : { tabId };
  let timer;
  return Promise.race([chrome.debugger.sendCommand(target, method, params),
    new Promise((_, rej) => { timer = setTimeout(() => rej(new Error(`Chrome did not answer ${method} within ${ms / 1000} s: the page may be busy; try again`)), ms); })])
    .finally(() => clearTimeout(timer));
}

// ACS's own window is never shown, so its default viewport is narrow (about 1040 px): give its tabs a desktop one.
async function brDesktopSize(tabId) {
  const t = await chrome.tabs.get(tabId).catch(() => null);
  if (t && t.windowId === brWin) await brSend(tabId, "Emulation.setDeviceMetricsOverride", { width: 1264, height: 800, deviceScaleFactor: 0, mobile: false }).catch(() => {});
}

async function brEnable(tabId, sid) {
  for (const m of ["Runtime.enable", "Log.enable", "Network.enable", "Page.enable"]) await brSend(tabId, m, {}, 4000, sid).catch(() => {});
  await brSend(tabId, "Target.setAutoAttach", { autoAttach: true, waitForDebuggerOnStart: false, flatten: true }, 4000, sid).catch(() => {});
  if (!sid) {
    await brSend(tabId, "Emulation.setFocusEmulationEnabled", { enabled: true }).catch(() => {});   // page believes it has focus
    await brDesktopSize(tabId);
  }
}

// Attach lazily, keep attached while the tab is in the session. Returns the state; st.attached false = no debugger.
async function brAttach(tabId) {
  let st = brDbg.get(tabId);
  if (!st) brDbg.set(tabId, st = brNewDbg());
  st.last = Date.now();
  if (st.attached) return st;
  if (st.attaching) return st.attaching;
  st.attaching = (async () => {
    const t = { tabId };
    const attach = () => brTimed(chrome.debugger.attach(t, "1.3"), 5000, "attaching the debugger");
    try { await attach(); }
    catch (e) {
      // After a worker restart our old session can still be attached: drop it and attach once more.
      try { await chrome.debugger.detach(t).catch(() => {}); await attach(); }
      catch (e2) { st.failReason = String((e && e.message) || e); return st; }
    }
    st.attached = true; st.failReason = null;
    await brEnable(tabId);
    return st;
  })().finally(() => { st.attaching = null; });
  return st.attaching;
}

function brDetach(tabId) {
  const st = brDbg.get(tabId);
  if (st && st.dialog) clearTimeout(st.dialog.timer);
  brDbg.delete(tabId);
  if (st && st.attached) chrome.debugger.detach({ tabId }).catch(() => {});
}

function brPushRing(list, item, max) { list.push(item); if (list.length > max) list.splice(0, list.length - max); }

chrome.debugger.onEvent.addListener((src, method, p) => {
  const tabId = src.tabId, st = tabId != null && brDbg.get(tabId);
  if (!st || !st.attached) return;
  const sid = src.sessionId || "";
  switch (method) {
    case "Runtime.consoleAPICalled": {
      const text = (p.args || []).map((x) => x.value !== undefined ? (typeof x.value === "string" ? x.value : JSON.stringify(x.value))
        : (x.unserializableValue || x.description || x.type)).join(" ");
      const f = p.stackTrace && p.stackTrace.callFrames && p.stackTrace.callFrames[0];
      brPushRing(st.console, { level: p.type === "warning" ? "warn" : p.type, text: brCut(text, 1000),
        url: f ? brRedactUrl(f.url) : "", line: f ? f.lineNumber + 1 : null, ts: Math.round(p.timestamp || Date.now()) }, 300);
      break;
    }
    case "Runtime.exceptionThrown": {
      const d = p.exceptionDetails || {};
      brPushRing(st.console, { level: "error", text: brCut((d.exception && d.exception.description) || d.text || "exception", 1000),
        url: brRedactUrl(d.url || ""), line: d.lineNumber != null ? d.lineNumber + 1 : null, ts: Math.round(p.timestamp || Date.now()) }, 300);
      break;
    }
    case "Log.entryAdded": {
      const e = p.entry || {};
      brPushRing(st.console, { level: e.level === "warning" ? "warn" : e.level, text: brCut(e.text || "", 1000),
        url: brRedactUrl(e.url || ""), line: e.lineNumber != null ? e.lineNumber + 1 : null, ts: Math.round(e.timestamp || Date.now()) }, 300);
      break;
    }
    case "Runtime.executionContextCreated": {
      const c = p.context, aux = c.auxData || {};
      st.contexts.set(sid + ":" + c.id, { sid, id: c.id, isDefault: !!aux.isDefault, frameId: aux.frameId || null });
      break;
    }
    case "Runtime.executionContextDestroyed": st.contexts.delete(sid + ":" + p.executionContextId); break;
    case "Runtime.executionContextsCleared": for (const [k, c] of st.contexts) if (c.sid === sid) st.contexts.delete(k); break;
    case "Network.requestWillBeSent": {
      const key = sid + p.requestId, old = st.net.get(key);
      if (old && p.redirectResponse) { old.status = p.redirectResponse.status; old.ms = Math.round((p.timestamp - old.start) * 1000); }
      const rec = { method: p.request.method, url: brRedactUrl(p.request.url), status: null, type: p.type || "", start: p.timestamp, ms: null };
      st.net.set(key, rec); brPushRing(st.netList, rec, 400);
      if (st.net.size > 600) for (const k of [...st.net.keys()].slice(0, st.net.size - 400)) st.net.delete(k);
      st.inflight.set(key, Date.now()); st.netLast = Date.now();
      break;
    }
    case "Network.responseReceived": {
      const rec = st.net.get(sid + p.requestId);
      if (rec) { rec.status = p.response.status; if (p.type) rec.type = p.type; }
      break;
    }
    case "Network.loadingFinished": case "Network.loadingFailed": {
      const key = sid + p.requestId, rec = st.net.get(key);
      if (rec) {
        rec.ms = Math.round((p.timestamp - rec.start) * 1000);
        if (method === "Network.loadingFinished") rec.size = p.encodedDataLength;
        else rec.failed = p.canceled ? "canceled" : (p.blockedReason ? "blocked: " + p.blockedReason : p.errorText || "failed");
      }
      st.inflight.delete(key); st.netLast = Date.now();
      break;
    }
    case "Page.javascriptDialogOpening": {
      const d = { type: p.type, message: brCut(p.message || "", 300), url: brRedactUrl(p.url || ""), sid,
        default_prompt: p.type === "prompt" ? brCut(p.defaultPrompt || "", 100) : undefined };
      if (p.type === "alert") {   // alerts are accepted at once and reported
        brSend(tabId, "Page.handleJavaScriptDialog", { accept: true }, 4000, sid || undefined).catch(() => {});
        brPushRing(st.dialogsSeen, { type: d.type, message: d.message }, 20);
        break;
      }
      d.timer = setTimeout(() => {   // nobody answered in 30 s: dismiss so the page is not stuck forever
        if (st.dialog !== d) return;
        brSend(tabId, "Page.handleJavaScriptDialog", { accept: false }, 4000, sid || undefined).catch(() => {});
        st.dialog = null;
        brPushRing(st.dialogsSeen, { type: d.type, message: d.message, auto_dismissed: true }, 20);
      }, 30000);
      st.dialog = d;
      break;
    }
    case "Page.javascriptDialogClosed":
      if (st.dialog && st.dialog.sid === sid) { clearTimeout(st.dialog.timer); st.dialog = null; }
      break;
    case "Target.attachedToTarget": {   // out-of-process (cross-origin) iframes and workers
      st.sessions.set(p.sessionId, { type: p.targetInfo.type, url: p.targetInfo.url });
      brEnable(tabId, p.sessionId);
      if (p.waitingForDebugger) brSend(tabId, "Runtime.runIfWaitingForDebugger", {}, 4000, p.sessionId).catch(() => {});
      break;
    }
    case "Target.detachedFromTarget":
      st.sessions.delete(p.sessionId);
      for (const [k, c] of st.contexts) if (c.sid === p.sessionId) st.contexts.delete(k);
      break;
    case "Input.dragIntercepted": st.dragData = p.data; break;
  }
});

chrome.debugger.onDetach.addListener((src) => {
  const st = src.tabId != null && brDbg.get(src.tabId);
  if (st) { if (st.dialog) clearTimeout(st.dialog.timer); brDbg.delete(src.tabId); }   // re-attached on the next command
});

chrome.tabs.onRemoved.addListener((tabId) => {
  const had = brTabs.delete(tabId);
  const st = brDbg.get(tabId);
  if (st && st.dialog) clearTimeout(st.dialog.timer);
  brDbg.delete(tabId); brQ.delete(tabId); brSnap.delete(tabId); brRec.delete(tabId);
  if (brCurrent === tabId) brCurrent = null;
  if (had) { if (typeof statusByTab !== "undefined") statusByTab.delete(tabId); brSave(); }
});

chrome.alarms.create("acs-browser-idle", { periodInMinutes: 1 });
chrome.alarms.onAlarm.addListener(async (al) => {
  if (al.name !== "acs-browser-idle") return;
  await brLoad();
  const now = Date.now();
  for (const [id, st] of [...brDbg]) if (now - st.last > BR_IDLE_DETACH_MS) brDetach(id);
});

// ---------------------------------------------------------------- small utilities
// A human-like pause, skipped when the running action asked for fast.
const brNap = (tabId, ms) => nap(brDbg.get(tabId)?.fast ? 0 : ms);

function brTimed(p, ms, what) {
  let t;
  return Promise.race([p, new Promise((_, rej) => { t = setTimeout(() => rej(new Error(`${what} took longer than ${Math.round(ms / 1000)} s and was given up: take a screenshot to see the page, then try again`)), ms); })])
    .finally(() => clearTimeout(t));
}

function brExec(details, ms = 20000) {
  return brTimed(chrome.scripting.executeScript(details), ms, "the page script");
}

const brTimeout = (a, def) => brClamp(a.timeout, def, 1, 120) * 1000;

// Commands for one tab never interleave: each waits for the previous one on that tab.
function brQueue(tabId, fn) {
  const prev = brQ.get(tabId) || Promise.resolve();
  const run = prev.then(fn, fn);
  const tail = run.catch(() => {});
  brQ.set(tabId, tail);
  tail.then(() => { if (brQ.get(tabId) === tail) brQ.delete(tabId); });
  return run;
}

function brErr(e) {
  const m = String((e && e.message) || e || "unknown error");
  if (/Cannot access contents|Cannot access a chrome|chrome:\/\/|chrome-extension:\/\/|extensions gallery|cannot be scripted|Cannot attach to this target/i.test(m))
    return "this page can't be controlled by extensions (chrome://, Chrome Web Store, PDF viewer or another protected page): navigate to a normal http(s) page";
  if (/No tab with id/i.test(m)) return "that tab no longer exists: call tabs to see what is open, or open a new one";
  if (/No frame with id|Frame with ID .* (was removed|not found)|frame .* not found/i.test(m)) return "that frame is gone (the page changed): take a new snapshot";
  if (/Cannot find a (next|previous) page|Cannot go (back|forward)/i.test(m)) return "there is no page in that direction of the tab's history: use navigate with a url instead";
  return m;
}

function brDialogInfo(d) { return { type: d.type, message: d.message, url: d.url, default_prompt: d.default_prompt }; }
function brDialogBlock(d) { return `a ${d.type} dialog is open ("${d.message}"): answer it first with dialog {accept: true|false, text?}`; }

const brTargetText = (t) => (t && typeof t === "object" ? JSON.stringify(t) : String(t));

function brPageErr(r, target) {
  const t = brTargetText(target);
  switch (r.err) {
    case "stale": return `stale ref ${t}: take a new snapshot`;
    case "nomatch": return `no element matches "${t}": take a snapshot or use find`;
    case "badcss": return `"${t}" is not a valid CSS selector: fix it, or use text=..., role=... or a ref from snapshot`;
    case "sensitive": return "refused (sensitive field: type it yourself)";
    case "noteditable": return `${t} is not a text field: target a textbox (input, textarea or editable area)`;
    case "isselect": return `${t} is a drop-down: use act kind="select" with value`;
    case "nooption": return `no such option: the options are ${(r.options || []).join(", ")}`;
    case "disabledoption": return "that option is disabled on the page: pick another one";
    case "nofile": return "no file input found on the page: take a snapshot to see what the upload button is, or click it first";
    case "noform": return `${t} is not inside a form: click the page's own submit button instead`;
    case "nosubmit": return "that form has no visible submit button or text field: take a snapshot and click the right control";
    case "noframe": return "could not find the iframe on its parent page: take a new snapshot";
    default: return "the page script failed: " + (r.message || r.err);
  }
}

// One page op in the given frames ("all" or [frameIds]); injects the agent where it is missing or outdated.
async function brPage(tabId, frames, op, arg = {}, ms = 20000) {
  const st = brDbg.get(tabId);
  if (st && st.dialog) throw new Error(brDialogBlock(st.dialog));
  const call = (target) => brExec({ target, func: brPageCall, args: [op, arg, BR_PAGE_V], injectImmediately: true }, ms);
  let res = await call(frames === "all" ? { tabId, allFrames: true } : { tabId, frameIds: frames });
  const missing = res.filter((r) => r.result && r.result.__acsMissing).map((r) => r.frameId);
  if (missing.length) {
    await brExec({ target: { tabId, frameIds: missing }, files: ["browser_helpers.js", "browser_page.js"], injectImmediately: true }, ms);
    res = res.filter((r) => !missing.includes(r.frameId)).concat(await call({ tabId, frameIds: missing }));
  }
  return res.filter((r) => r.result != null).sort((x, y) => x.frameId - y.frameId);
}
function brPageCall(op, arg, v) {   // runs in the page; must stay self-contained
  return typeof __acsAgent === "function" && typeof __acsAgentV !== "undefined" && __acsAgentV === v
    ? __acsAgent(op, arg) : { __acsMissing: true };
}
// The single result of a one-frame op; throws plain words on errors.
function brPick(res, target) {
  const r = res[0] && res[0].result;
  if (!r) throw new Error("the page did not answer (it may be reloading): try again in a moment");
  if (r.err) throw new Error(brPageErr(r, target));
  return r;
}

// Position of a sub frame's viewport inside the top viewport, walking up the frame tree. null = unknown.
async function brFrameOffset(tabId, frameId) {
  const frames = await chrome.webNavigation.getAllFrames({ tabId });
  const byId = new Map((frames || []).map((f) => [f.frameId, f]));
  let x = 0, y = 0, cur = byId.get(frameId);
  while (cur && cur.frameId !== 0) {
    const idx = (await brPage(tabId, [cur.frameId], "frame_index", {}).catch(() => []))[0];
    const r = (await brPage(tabId, [cur.parentFrameId], "iframe_rect", { idx: idx ? idx.result.idx : -1, url: cur.url }).catch(() => []))[0];
    if (!r || !r.result || r.result.err) return null;
    x += r.result.x; y += r.result.y;
    cur = byId.get(cur.parentFrameId);
  }
  if (!cur) return null;
  const vp = (await brPage(tabId, [0], "viewport", {}))[0].result;
  return { x, y, vw: vp.w, vh: vp.h };
}

// Find the element a target names, scroll it into view, return {frameId, info, x, y (top viewport), coords}.
// coords=false means real mouse input cannot be aimed (offset unknown or outside the viewport).
async function brLocate(tabId, target, opts = {}) {
  if (target == null || target === "") throw new Error("this action needs a target: a ref like e12 from snapshot, css=..., text=..., role=button[name=Save] or {x,y}");
  const p = brParseTarget(target);
  if (p.kind === "xy") {
    const info = (await brPage(tabId, [0], "at_point", { x: p.x, y: p.y }))[0].result;
    const vp = (await brPage(tabId, [0], "viewport", {}))[0].result;
    return { frameId: 0, info, x: p.x, y: p.y, xy: true, coords: p.x >= 0 && p.y >= 0 && p.x < vp.w && p.y < vp.h };
  }
  const scroll = opts.scroll !== false;
  const res = await brPage(tabId, p.kind === "ref" ? [p.frame] : "all", "resolve", { t: p, scroll })
    .catch((e) => { if (p.kind === "ref" && /frame is gone|No frame/i.test(brErr(e))) throw new Error(`stale ref ${target}: take a new snapshot`); throw e; });
  const hit = res.find((r) => r.result.ok);
  if (!hit) throw new Error(brPageErr(res.length ? res.find((r) => r.result.err === "badcss") ? { err: "badcss" } : res[0].result : { err: p.kind === "ref" ? "stale" : "nomatch" }, target));
  let info = hit.result;
  const frameId = hit.frameId;
  if (scroll && opts.settle !== false) {   // let smooth scrolling finish, then measure again
    await brNap(tabId, rnd(180, 380));
    const again = (await brPage(tabId, [frameId], "resolve", { t: { kind: "ref", ref: info.ref }, scroll: false }).catch(() => []))[0];
    if (again && again.result.ok) info = again.result;
  }
  let off = { x: 0, y: 0, vw: info.vw, vh: info.vh };
  if (frameId !== 0) off = await brFrameOffset(tabId, frameId).catch(() => null);
  const x = info.x + (off ? off.x : 0), y = info.y + (off ? off.y : 0);
  return { frameId, info, x, y, rect: { left: info.left + (off ? off.x : 0), top: info.top + (off ? off.y : 0), width: info.width, height: info.height },
    coords: !!off && x >= 0 && y >= 0 && x < off.vw && y < off.vh && info.width > 0 && info.height > 0 };
}

// Main-world execution context of a sub frame (for eval/upload): the default context whose location matches.
async function brFrameContext(tabId, frameId) {
  const st = brDbg.get(tabId);
  const f = await chrome.webNavigation.getFrame({ tabId, frameId }).catch(() => null);
  if (!f) throw new Error(`frame f${frameId} is gone (the page changed): take a new snapshot`);
  if (!st.mainFrame) st.mainFrame = (await brSend(tabId, "Page.getFrameTree").catch(() => null))?.frameTree?.frame?.id || null;
  for (const c of st.contexts.values()) {
    if (!c.isDefault || (!c.sid && c.frameId === st.mainFrame)) continue;
    const r = await brSend(tabId, "Runtime.evaluate", { expression: "location.href", contextId: c.id, returnByValue: true }, 2000, c.sid || undefined).catch(() => null);
    if (r && r.result && r.result.value === f.url) return { sid: c.sid || undefined, ctx: c.id };
  }
  throw new Error(`could not reach frame f${frameId} through the debugger: take a new snapshot and retry`);
}

// Wait for a load to finish. sawLoading=false: allow 0.6 s for a navigation to start first.
async function brSettle(tabId, ms, sawLoading = false) {
  const t0 = Date.now();
  let navigated = sawLoading;
  while (Date.now() - t0 < ms) {
    const t = await chrome.tabs.get(tabId).catch(() => null);
    if (!t) return { loaded: false, navigated };
    if (t.status === "loading") navigated = true;
    else if (navigated || Date.now() - t0 > (brDbg.get(tabId)?.fast ? 250 : 600)) return { loaded: true, navigated };
    await nap(brDbg.get(tabId)?.fast ? 30 : 150);
  }
  return { loaded: false, navigated };
}

// ACS tabs live in their own window, which stays minimized: restoring it popped Chrome over the user's other apps.
// Focus emulation (brEnable) is what lets input and screenshots work there.
async function brOpenTab(url, active) {
  brWin = await acsWindow();   // the same parked, minimized window the other ACS jobs use
  const tab = await chrome.tabs.create({ windowId: brWin, url, active });
  await own(tab.id);
  return tab;
}

async function brWithWindow(tabId, fn) {
  const t = await chrome.tabs.get(tabId);
  const mine = brTabs.has(tabId) && !brTabs.get(tabId).adopted && t.windowId === brWin;
  // the user's own window is never touched; in ACS's window only the active tab is switched, never the window
  if (mine && !t.active) { await chrome.tabs.update(tabId, { active: true }).catch(() => {}); await nap(150); }
  return fn();
}

async function brEnvelope(tabId, res) {
  const out = { ok: true, ...res };
  delete out._tab;
  out.tab = tabId;
  if (tabId == null) { out.url = null; out.title = null; out.dialog = null; return out; }
  const t = await chrome.tabs.get(tabId).catch(() => null);
  out.url = t ? t.url || t.pendingUrl || "" : null;
  out.title = t ? t.title || "" : null;
  const st = brDbg.get(tabId);
  out.dialog = st && st.dialog ? brDialogInfo(st.dialog) : null;
  if (st && st.dialogsSeen.length) out.dialogs_seen = st.dialogsSeen.splice(0);
  return out;
}

async function brTabFor(a) {
  const id = a.tab != null ? Number(a.tab) : brCurrent;
  if (id == null || Number.isNaN(id)) throw new Error('no tab is open yet: use open {url} first, or use {tab} to pick one of your tabs (tabs {scope:"all"} lists them)');
  if (!(await chrome.tabs.get(id).catch(() => null))) {
    brTabs.delete(id); if (brCurrent === id) brCurrent = null; brSave();
    throw new Error(`tab ${id} no longer exists: call tabs to see what is open, or open a new one`);
  }
  if (!brTabs.has(id)) throw new Error(`tab ${id} is not in the ACS session: call use {tab: ${id}} first`);
  brTouch(id);
  return id;
}

// ---------------------------------------------------------------- session / tabs
async function brCmdTabs(a) {
  const list = a.scope === "all" ? await chrome.tabs.query({})
    : (await Promise.all([...brTabs.keys()].map((id) => chrome.tabs.get(id).catch(() => null)))).filter(Boolean);
  return { _tab: brCurrent, current: brCurrent, tabs: list.map((t) => {
    const s = brTabs.get(t.id);
    // sign-in pages put one-time codes in the address (and Chrome repeats it as the title): never report those
    return { tab: t.id, url: brRedactUrl(t.url || t.pendingUrl || ""), title: brRedactTitle(t.title || ""), active: t.active,
      owned: !!s && !s.adopted, adopted: !!(s && s.adopted) };
  }) };
}

async function brCmdOpen(a) {
  if (!brIsHttpUrl(a.url)) throw new Error('open needs a full http(s) URL, like "https://example.com"');
  const owned = [...brTabs.values()].filter((t) => !t.adopted).length + brOpening;
  if (owned >= BR_MAX_TABS) throw new Error(`ACS already has ${BR_MAX_TABS} tabs open: close one first (close {tab} or close {all: true})`);
  brOpening++;   // two opens at once must not both slip under the limit
  let tab;
  try { tab = await brOpenTab("about:blank", !a.background); }   // blank first: the debugger must be listening before the page loads
  finally { brOpening--; }
  brTabs.set(tab.id, { adopted: false, last: Date.now() });
  brCurrent = tab.id;
  await brSave();
  await brAttach(tab.id).catch(() => {});   // console/network capture from the start
  await chrome.tabs.update(tab.id, { url: a.url.trim() });
  const s = await brSettle(tab.id, brTimeout(a, 30), false);
  if (brRec.has("*")) await brWithWindow(tab.id, () => brRecordFrame(tab.id)).catch(() => {});
  return { _tab: tab.id, status: (typeof statusByTab !== "undefined" && statusByTab.get(tab.id)) ?? null, loaded: s.loaded };
}

async function brCmdUse(a) {
  const id = Number(a.tab);
  const t = await chrome.tabs.get(id).catch(() => null);
  if (!t) throw new Error(`there is no tab ${a.tab}: call tabs {scope: "all"} to see tab ids`);
  const cur = brTabs.get(id);
  brTabs.set(id, { adopted: cur ? cur.adopted : true, last: Date.now() });
  brCurrent = id;
  await brSave();
  return { _tab: id, adopted: brTabs.get(id).adopted };
}

async function brCmdClose(a) {
  // force + an explicit tab id: close that tab whoever opened it (left-overs from before a restart, a handed-over tab)
  if (a.force && a.tab != null && !a.all) {
    const id = Number(a.tab);
    if (!(await chrome.tabs.get(id).catch(() => null))) throw new Error(`there is no tab ${a.tab}: call tabs {scope: "all"} to see tab ids`);
    brDetach(id); brTabs.delete(id); brSnap.delete(id); brRec.delete(id);
    await chrome.tabs.remove(id);
    if (brCurrent === id) brCurrent = [...brTabs.keys()].pop() ?? null;
    await brSave();
    return { _tab: brCurrent, closed: [id], detached: [], current: brCurrent };
  }
  const ids = a.all ? [...brTabs.keys()] : [a.tab != null ? Number(a.tab) : brCurrent];
  if (!ids.length || ids[0] == null) throw new Error("nothing to close: there is no current tab");
  const closed = [], detached = [];
  for (const id of ids) {
    const t = brTabs.get(id);
    if (!t) throw new Error(`tab ${id} is not an ACS tab: ACS only closes tabs it opened (call tabs to list them)`);
    brDetach(id); brTabs.delete(id); brSnap.delete(id); brRec.delete(id);
    if (t.adopted) detached.push(id);   // the user's own tab stays open
    else { await chrome.tabs.remove(id).catch(() => {}); closed.push(id); }
  }
  if (ids.includes(brCurrent)) brCurrent = [...brTabs.keys()].pop() ?? null;
  await brSave();
  return { _tab: brCurrent, closed, detached, current: brCurrent };
}

async function brCmdStatus() {
  return { _tab: brCurrent, version: typeof VERSION !== "undefined" ? VERSION : chrome.runtime.getManifest().version,
    current: brCurrent, window: brWin,
    tabs: [...brTabs].map(([id, t]) => ({ tab: id, adopted: t.adopted, idle_s: Math.round((Date.now() - t.last) / 1000) })),
    debugger: [...brDbg].map(([id, st]) => ({ tab: id, attached: st.attached, console: st.console.length, network: st.netList.length,
      inflight: st.inflight.size, frame_sessions: st.sessions.size, dialog: !!st.dialog, recording: brRec.has("*"),
      attach_error: st.failReason })) };
}

async function brCmdNavigate(a, tabId) {
  const ms = brTimeout(a, 30);
  if (a.go) {
    if (a.go === "back") await chrome.tabs.goBack(tabId);
    else if (a.go === "forward") await chrome.tabs.goForward(tabId);
    else if (a.go === "reload") await chrome.tabs.reload(tabId);
    else throw new Error('go must be "back", "forward" or "reload"');
  } else {
    if (!brIsHttpUrl(a.url)) throw new Error('navigate needs a full http(s) URL (like "https://example.com") or go: "back"|"forward"|"reload"');
    await chrome.tabs.update(tabId, { url: a.url.trim() });
  }
  const s = await brSettle(tabId, ms);
  brSnap.delete(tabId);
  return { status: (typeof statusByTab !== "undefined" && statusByTab.get(tabId)) ?? null, loaded: s.loaded };
}

async function brCmdWait(a, tabId) {
  const ms = brTimeout(a, 10), t0 = Date.now(), kind = a.for || "load", v = a.value;
  const done = () => ({ met: true, waited_ms: Date.now() - t0 });
  if (kind === "time") { await nap(Math.min(brClamp(v, 1, 0, 120) * 1000, ms)); return done(); }
  let check;
  if (kind === "load") check = async () => (await chrome.tabs.get(tabId)).status === "complete";
  else if (kind === "text" || kind === "gone") {
    if (!v) throw new Error(`wait for "${kind}" needs value: the text to look for`);
    check = async () => {
      const any = (await brPage(tabId, "all", "has_text", { q: String(v) }).catch(() => [])).some((r) => r.result.yes);
      return kind === "text" ? any : !any;
    };
  } else if (kind === "selector") {
    if (!v) throw new Error('wait for "selector" needs value: a CSS selector');
    check = async () => {
      const res = await brPage(tabId, "all", "selector", { sel: String(v) });
      if (res.some((r) => r.result.err)) throw new Error(brPageErr({ err: "badcss" }, v));
      return res.some((r) => r.result.yes);
    };
  } else if (kind === "idle") {
    check = async () => {   // no request in flight (long-polls older than 10 s ignored) and no DOM change for 500 ms
      const st = brDbg.get(tabId), now = Date.now();
      if (st && st.attached) {
        if ([...st.inflight.values()].some((t0r) => now - t0r < 10000) || now - st.netLast < 500) return false;
      }
      const q = (await brPage(tabId, [0], "quiet", {}).catch(() => []))[0];
      return !!q && q.result.ms >= 500 && (await chrome.tabs.get(tabId)).status === "complete";
    };
  } else throw new Error('wait for must be one of "load", "idle", "text", "gone", "selector", "time"');
  while (true) {
    if (await check()) return done();
    if (Date.now() - t0 > ms) break;
    await nap(kind === "idle" ? 200 : 250);
  }
  throw new Error(`waited ${Math.round(ms / 1000)} s but ${kind === "load" ? "the page did not finish loading" : kind === "idle" ? "the page never went quiet" : `"${v}" ${kind === "gone" ? "did not go away" : "did not appear"}`}: take a snapshot or screenshot to see the page`);
}

// ---------------------------------------------------------------- reading
// snapshot and text zoom into one element: a ref is used as it is, any other target (css=, text=, role=) is found first.
async function brRefTarget(tabId, target) {
  const p = brParseTarget(target);
  if (p.kind === "ref") return p;
  if (p.kind === "xy") throw new Error("give an element here (a ref, css=, text= or role=), not a point");
  const T = await brLocate(tabId, target, { scroll: false, settle: false });
  return { kind: "ref", frame: T.frameId, ref: T.info.ref };
}

async function brCmdSnapshot(a, tabId) {
  const mode = a.mode === "all" ? "all" : "interactive", max = brClamp(a.max_chars, 12000, 500, 200000);
  let frames = "all";
  const arg = { mode, budget: max * 2 };
  if (a.ref) {
    const p = await brRefTarget(tabId, a.ref);
    frames = [p.frame]; arg.ref = p.ref;
  }
  const res = await brPage(tabId, frames, "snapshot", arg, 25000).catch((e) => {
    if (a.ref && /frame is gone/.test(brErr(e))) throw new Error(`stale ref ${a.ref}: take a new snapshot`);
    throw e;
  });
  const parts = [];
  let nFrames = 0, pageCut = false;
  for (const r of res) {
    const v = r.result;
    if (v.err) { if (a.ref) throw new Error(brPageErr(v, a.ref)); continue; }
    nFrames++; pageCut = pageCut || v.truncated;
    if (!v.tree) continue;
    const tree = brPrefixRefs(v.tree, r.frameId);
    if (r.frameId === 0 || a.ref) parts.push(tree);
    else parts.push(`frame f${r.frameId} ${JSON.stringify(brCut(v.url, 100))}${v.title ? " " + JSON.stringify(brCut(v.title, 60)) : ""}`, tree.replace(/^/gm, "  "));
  }
  if (!nFrames && a.ref) throw new Error(`stale ref ${a.ref}: take a new snapshot`);
  const full = parts.join("\n"), refs = (full.match(/^\s*\[(?:f\d+)?e\d+\]/gm) || []).length;
  if (!a.ref) {
    const prev = brSnap.get(tabId);
    brSnap.set(tabId, full);
    if (a.diff && prev != null) {
      const d = brDiffLines(prev, full);
      if (d.ratio <= 0.6) {
        let added = d.added, cut = false;
        while (added.join("\n").length > max && added.length) { added = added.slice(0, -1); cut = true; }
        return { tree: null, diff: { added, removed: d.removed.slice(0, 200) }, unchanged: !d.added.length && !d.removed.length, refs, frames: nFrames, truncated: cut };
      }
    }
  }
  const truncated = full.length > max || pageCut;
  return { tree: full.length > max ? full.slice(0, max) + "\n... (truncated: use find, or snapshot ref=<a landmark or list ref>)" : full,
    refs, truncated, frames: nFrames };
}

async function brCmdFind(a, tabId) {
  const q = String(a.query || a.q || "").trim();
  if (!q) throw new Error('find needs query, like "sign in button"');
  const limit = brClamp(a.limit, 20, 1, 100);
  const res = await brPage(tabId, "all", "find", { query: q, limit });
  const matches = [];
  for (const r of res) for (const m of r.result.matches || []) matches.push({ ...m, ref: brRefName(r.frameId, m.ref) });
  const out = { matches: matches.slice(0, limit) };
  if (!matches.length) out.hint = "nothing matched every word of the query: try fewer words, or take a snapshot";
  return out;
}

async function brCmdText(a, tabId) {
  const max = brClamp(a.max_chars, 30000, 100, 500000);
  let res;
  if (a.ref) {
    const p = await brRefTarget(tabId, a.ref);
    res = await brPage(tabId, [p.frame], "text", { ref: p.ref, max });
    if (!res.length || res[0].result.err) throw new Error(`stale ref ${a.ref}: take a new snapshot`);
    return { text: res[0].result.text, truncated: res[0].result.total > max };
  }
  res = await brPage(tabId, "all", "text", { max });
  let text = "", total = 0;
  for (const r of res) {
    const v = r.result;
    if (v.err || !v.text.trim()) continue;
    total += v.total;
    text += (r.frameId === 0 ? "" : `\n--- frame f${r.frameId} (${brCut(v.url, 100)}) ---\n`) + v.text;
  }
  return { text: text.slice(0, max), truncated: text.length > max || total > text.length };
}

async function brCmdScreenshot(a, tabId) {
  const quality = Math.round(brClamp(a.quality, 70, 10, 100)), scale = brClamp(a.scale, 1, 0.1, 2);
  const st = await brAttach(tabId);
  return brWithWindow(tabId, async () => {
    if (!st.attached) {   // no debugger: the visible-tab capture still works for the plain viewport
      if (a.full || a.ref || a.region) throw new Error("full, ref and region screenshots need the debugger, which could not attach (DevTools open on this tab?): close DevTools and retry, or take a plain screenshot");
      const t = await chrome.tabs.get(tabId);
      if (!t.active) throw new Error("this tab is in the background of your window: bring it to the front, or open the page with open {url} so ACS has its own tab");
      const b64 = (await chrome.tabs.captureVisibleTab(t.windowId, { format: "jpeg", quality })).split(",")[1];
      return { b64, ...brJpegSize(b64), via: "captureVisibleTab" };
    }
    let clip = null, T = null;
    if (a.ref) {
      T = await brLocate(tabId, a.ref);
      if (!T.coords && T.frameId !== 0) throw new Error("could not work out where that element sits inside its frame: take a plain screenshot instead");
    }
    const lm = await brSend(tabId, "Page.getLayoutMetrics");
    const vv = lm.cssVisualViewport || lm.visualViewport;
    if (a.full) {
      const cs = lm.cssContentSize || lm.contentSize;
      clip = { x: 0, y: 0, width: Math.ceil(cs.width), height: Math.min(Math.ceil(cs.height), 8000) };
    } else if (T) {
      clip = { x: vv.pageX + T.rect.left, y: vv.pageY + T.rect.top, width: Math.max(1, T.rect.width), height: Math.max(1, T.rect.height) };
    } else if (a.region) {
      const [x0, y0, x1, y1] = (a.region || []).map(Number);
      if (![x0, y0, x1, y1].every(Number.isFinite) || x1 <= x0 || y1 <= y0) throw new Error("region must be [x0, y0, x1, y1] in CSS pixels of the viewport, with x1 > x0 and y1 > y0");
      clip = { x: vv.pageX + x0, y: vv.pageY + y0, width: x1 - x0, height: y1 - y0 };
    } else if (scale !== 1) {
      clip = { x: vv.pageX, y: vv.pageY, width: vv.clientWidth, height: vv.clientHeight };
    }
    const p = { format: "jpeg", quality, captureBeyondViewport: !!a.full };
    if (clip) p.clip = { ...clip, scale };
    const r = await shoot((m, q, ms) => brSend(tabId, m, q, ms), p);
    return { b64: r.data, ...brJpegSize(r.data) };
  });
}

async function brCmdEval(a, tabId) {
  if (typeof a.js !== "string" || !a.js.trim()) throw new Error("eval needs js: a JavaScript expression or statements");
  const frameId = a.frame == null ? 0 : Number(String(a.frame).replace(/^f/, ""));
  if (!Number.isInteger(frameId)) throw new Error('frame must be a frame number, like 3 (from a ref such as f3e5)');
  const st = await brAttach(tabId);
  let value, type;
  if (st.attached) {
    const where = frameId ? await brFrameContext(tabId, frameId) : {};
    const base = { expression: a.js, awaitPromise: true, userGesture: false, replMode: true, ...(where.ctx ? { contextId: where.ctx } : {}) };
    let r;
    try { r = await brSend(tabId, "Runtime.evaluate", { ...base, returnByValue: true }, 15000, where.sid); }
    catch (e) {   // not serializable (DOM node, cyclic object): describe it instead
      if (!/by value|serializ|reference chain/i.test(String(e && e.message))) throw e;
      r = await brSend(tabId, "Runtime.evaluate", { ...base, returnByValue: false }, 15000, where.sid);
      if (r.result && r.result.objectId) brSend(tabId, "Runtime.releaseObject", { objectId: r.result.objectId }, 2000, where.sid).catch(() => {});
      if (r.result) r.result.value = r.result.description;
    }
    if (r.exceptionDetails) {
      const d = r.exceptionDetails;
      return { result: null, type: "error", error: brCut((d.exception && d.exception.description) || d.text || "exception", 2000) };
    }
    value = r.result.value === undefined ? null : r.result.value;
    type = r.result.type + (r.result.subtype ? "/" + r.result.subtype : "");
  } else {
    const res = await brExec({ target: { tabId, frameIds: [frameId] }, world: "MAIN", args: [a.js],
      func: async (code) => { try { const v = await (0, eval)(code); return { v: v === undefined ? null : JSON.parse(JSON.stringify(v)), t: typeof v }; } catch (e) { return { e: String(e) }; } } }, 15000);
    const r = res[0] && res[0].result;
    if (!r) throw new Error("the page did not answer: try again");
    if (r.e) return { result: null, type: "error", error: brCut(r.e, 2000) + " (ran as a page script because the debugger could not attach; pages that forbid eval block this)" };
    value = r.v; type = r.t;
  }
  const json = JSON.stringify(value);
  if (json && json.length > 20000) return { result: json.slice(0, 20000), type, truncated: true };
  return { result: value, type };
}

async function brCmdConsole(a, tabId) {
  const st = await brAttach(tabId);
  if (!st.attached) throw new Error("console capture needs the debugger, which could not attach (DevTools open on this tab?): close DevTools and retry");
  const lv = a.level || "all";
  const pick = (m) => lv === "error" ? m.level === "error" : lv === "warn" ? m.level === "warn" || m.level === "error" : true;
  const msgs = st.console.filter(pick).slice(-brClamp(a.limit, 50, 1, 300));
  if (a.clear) st.console = [];
  return { messages: msgs, note: "capture starts when ACS attaches to the tab" };
}

async function brCmdNetwork(a, tabId) {
  const st = await brAttach(tabId);
  if (!st.attached) throw new Error("network capture needs the debugger, which could not attach (DevTools open on this tab?): close DevTools and retry");
  const f = a.filter ? String(a.filter).toLowerCase() : "";
  const list = st.netList.filter((r) => (!f || r.url.toLowerCase().includes(f)) &&
    (a.only !== "failed" || r.failed || r.status >= 400) && (a.only !== "xhr" || /^(xhr|fetch)$/i.test(r.type)));
  const requests = list.slice(-brClamp(a.limit, 50, 1, 400)).map((r) => {
    const o = { method: r.method, url: r.url, status: r.status, type: r.type, ms: r.ms };
    if (r.failed) o.failed = r.failed;
    if (r.size != null) o.size = r.size;
    return o;
  });
  if (a.clear) { st.netList = []; st.net.clear(); }
  return { requests, in_flight: st.inflight.size };
}

async function brRecordFrame(tabId) {
  const fr = brRec.get("*"), st = brDbg.get(tabId);   // one recording for the whole session, whichever tab the action ran in
  if (!fr || fr.length >= 40 || !st || !st.attached || st.dialog) return;
  const lm = await brSend(tabId, "Page.getLayoutMetrics");
  const vv = lm.cssVisualViewport || lm.visualViewport, dpr = (lm.visualViewport && lm.cssVisualViewport) ? lm.visualViewport.clientWidth / lm.cssVisualViewport.clientWidth || 1 : 1;
  const scale = Math.min(1, 800 / (vv.clientWidth * dpr));
  const r = await shoot((m, q, ms) => brSend(tabId, m, q, ms), { format: "jpeg", quality: 50,
    clip: { x: vv.pageX, y: vv.pageY, width: vv.clientWidth, height: vv.clientHeight, scale } });
  fr.push(r.data);
}

async function brCmdRecord(a, tabId) {
  if (a.action === "start") { brRec.set("*", []); return { recording: true, count: 0, note: "a frame is taken after every action and every page open, in any tab, 40 at most" }; }
  if (a.action === "stop") { const frames = brRec.get("*") || []; brRec.delete("*"); return { recording: false, frames, count: frames.length }; }
  if (a.action === "status" || !a.action) return { recording: brRec.has("*"), count: (brRec.get("*") || []).length };
  throw new Error('record action must be "start", "stop" or "status"');
}

// ---------------------------------------------------------------- dispatch
const BR_CMDS = { tabs: brCmdTabs, open: brCmdOpen, use: brCmdUse, close: brCmdClose, status: brCmdStatus,
  navigate: brCmdNavigate, wait: brCmdWait, snapshot: brCmdSnapshot, find: brCmdFind, text: brCmdText,
  screenshot: brCmdScreenshot, eval: brCmdEval, console: brCmdConsole, network: brCmdNetwork, record: brCmdRecord,
  act: brAct, dialog: (a, tabId) => brAct({ ...a, kind: "dialog" }, tabId), resize: (a, tabId) => brAct({ ...a, kind: "resize" }, tabId) };

async function brRunCmd(cmd, a, queued) {
  const h = Object.prototype.hasOwnProperty.call(BR_CMDS, cmd) ? BR_CMDS[cmd] : null;
  if (!h) return { ok: false, error: `unknown browser command "${cmd}": use one of ${Object.keys(BR_CMDS).concat("batch").join(", ")}` };
  const ms = BR_LONG.has(cmd) ? brTimeout(a, cmd === "wait" ? 10 : 30) + 15000 : 45000;
  let tabId = null;
  try {
    if (BR_GLOBAL.has(cmd)) { const r = await brTimed(h(a), ms, cmd); return await brEnvelope(r._tab ?? null, r); }
    tabId = await brTabFor(a);
    const id = tabId;
    const job = () => {
      const prev = brBusy.get(id);
      const work = (async () => {
        if (prev) await Promise.race([prev, nap(15000)]);   // a command that timed out may still be typing: let it end
        await brAttach(id);
        return h(a, id);
      })();
      const done = work.catch(() => {}).then(() => { if (brBusy.get(id) === done) brBusy.delete(id); });
      brBusy.set(id, done);
      return brTimed(work, ms, cmd);
    };
    return await brEnvelope(id, await (queued ? brQueue(id, job) : job()));
  } catch (e) {
    const env = await brEnvelope(tabId, {}).catch(() => ({ tab: tabId }));
    return { ...env, ok: false, error: brErr(e) };
  }
}

async function brBatch(a) {
  const steps = Array.isArray(a.steps) ? a.steps : null;
  if (!steps || !steps.length) return { ok: false, error: 'batch needs steps: [{"cmd": "act", "args": {...}}, ...]' };
  if (steps.length > 50) return { ok: false, error: "batch takes at most 50 steps: split it into smaller batches" };
  const stop = a.stop_on_error !== false;
  const run = async () => {
    const results = [];
    for (const s of steps) {
      const cmd = s && s.cmd, sa = { ...((s && s.args) || {}) };
      if (a.tab != null && sa.tab == null && !BR_GLOBAL.has(cmd)) sa.tab = a.tab;
      const r = cmd === "batch" ? { ok: false, error: "a batch cannot contain another batch" } : await brRunCmd(cmd, sa, false);
      if (typeof r.tree === "string" && r.tree.length > 4000) { r.tree = r.tree.slice(0, 4000) + "\n... (truncated inside batch)"; r.truncated = true; }
      results.push(r);
      if (!r.ok && stop) break;
    }
    return results;
  };
  const lock = a.tab != null ? Number(a.tab) : brCurrent;
  const results = lock != null && brTabs.has(lock) ? await brQueue(lock, run) : await run();
  const failed = results.findIndex((r) => !r.ok);
  const env = await brEnvelope(brCurrent, {});
  return { ...env, results, completed: results.length, of: steps.length, all_ok: failed < 0, ...(failed >= 0 ? { failed_step: failed + 1 } : {}) };
}

// Entry point, called from background.js for {op: "browser", cmd, args}.
async function browserCmd(cmd, args) {
  args = args && typeof args === "object" ? args : {};
  await brLoad();
  if (cmd === "batch") return brBatch(args);
  return brRunCmd(String(cmd || ""), args, true);
}
