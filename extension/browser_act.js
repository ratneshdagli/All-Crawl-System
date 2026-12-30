// "act" half of the ACS browser tool: real mouse and keyboard through the debugger (the page sees isTrusted events;
// your own mouse is never touched), with in-page fallbacks reported as input:"synthetic". Loaded by browser.js.

const BR_NAV_KINDS = new Set(["click", "dblclick", "submit", "key", "select", "type"]);
const BR_QUIET_KINDS = new Set(["fill", "clear", "focus", "scroll_to", "upload"]);   // no need to switch to the tab
const BR_SUBMIT_REFUSAL = 'refused (this control submits a form: use act kind="submit" to press it on purpose)';

async function brAct(a, tabId) {
  const kind = String(a.kind || "");
  const st = await brAttach(tabId);
  if (kind === "dialog") return brDialogAct(a, tabId, st);
  if (kind === "resize") return brResizeAct(a, tabId, st);
  const fn = Object.prototype.hasOwnProperty.call(BR_ACTS, kind) ? BR_ACTS[kind] : null;
  if (!fn) throw new Error(`unknown act kind "${kind}": use ${Object.keys(BR_ACTS).join(", ")}, dialog or resize`);
  if (st.dialog) throw new Error(brDialogBlock(st.dialog));
  st.fast = a.fast === true && kind !== "drag";   // no human-like pauses or mouse path for this call
  const before = await chrome.tabs.get(tabId);
  const nav = BR_NAV_KINDS.has(kind) && (kind !== "type" || a.submit);
  const opened = nav ? brWatchOpened(tabId) : null;
  let r;
  try {
    r = BR_QUIET_KINDS.has(kind) ? await fn(a, tabId, st) : await brWithWindow(tabId, () => fn(a, tabId, st));
  } catch (e) {
    // An input event that opens confirm()/prompt() never gets its answer from Chrome until the dialog is closed.
    if (!st.dialog) { st.fast = false; if (opened) opened.stop(); throw e; }
    r = { did: `${kind} done; the page opened a ${st.dialog.type} dialog` };
  }
  let navigated = false;
  if (nav && !st.dialog) navigated = (await brSettle(tabId, 10000)).navigated;
  const openedTab = opened ? opened.stop() : null;
  const after = await chrome.tabs.get(tabId).catch(() => null);
  if (after && after.url !== before.url) navigated = true;
  if (navigated) brSnap.delete(tabId);
  if (openedTab != null && a.new_tab_ok !== false) {   // a link with target=_blank: carry on in the new tab
    const nt = await chrome.tabs.get(openedTab).catch(() => null);
    if (nt) {
      const mine = brTabs.has(tabId) && !brTabs.get(tabId).adopted && (nt.windowId === brWin || acsSpawned.has(openedTab));
      brTabs.set(openedTab, { adopted: !mine, last: Date.now() });
      brCurrent = openedTab;
      await brSave();
      await brSettle(openedTab, 10000, true);
    }
  }
  st.fast = false;
  if (brRec.has("*")) await brWithWindow(tabId, () => brRecordFrame(tabId)).catch(() => {});
  const out = { did: r.did, input: r.input || (st.attached ? "real" : "synthetic"), navigated, target: r.target || null };
  if (openedTab != null) out.opened_tab = openedTab;
  if (r.extra) Object.assign(out, r.extra);
  return out;
}

function brWatchOpened(tabId) {
  let id = null;
  const on = (t) => { if (t.openerTabId === tabId && id === null) id = t.id; };
  chrome.tabs.onCreated.addListener(on);
  return { stop: () => { chrome.tabs.onCreated.removeListener(on); return id; } };
}

const brTgt = (T) => ({ ref: T.info.ref ? brRefName(T.frameId, T.info.ref) : null, role: T.info.role, name: T.info.name });
const brDesc = (T) => (T.info.role || "element") + (T.info.name ? ` "${T.info.name}"` : "");
const brWhy = (st) => st.attached
  ? " (in-page events: could not aim the real mouse at it, e.g. it sits in a frame whose position is unknown)"
  : " (in-page events: the debugger could not attach, e.g. DevTools is open on this tab)";

// ---------------------------------------------------------------- real input primitives
async function brMove(tabId, st, x, y, buttons = 0) {
  const s = st.mouse || { x: Math.max(0, x + rnd(-300, 300)), y: Math.max(0, y + rnd(-200, 200)) };
  const cx = (s.x + x) / 2 + rnd(-120, 120), cy = (s.y + y) / 2 + rnd(-120, 120);
  const n = st.fast ? 1 : Math.floor(rnd(12, 22));
  // Chrome answers a mouse move only when it draws a frame, about once a second in the minimized ACS window: waiting
  // for each step made one click take 20 s. Send the steps at the same human pace and wait for them together.
  const sent = [];
  for (let i = 1; i <= n; i++) {   // curved path, uneven speed: the same curve background.js realClick draws
    const u = i / n, v = 1 - u;
    sent.push(brSend(tabId, "Input.dispatchMouseEvent", { type: "mouseMoved", button: buttons ? "left" : "none", buttons,
      x: Math.max(0, v * v * s.x + 2 * v * u * cx + u * u * x), y: Math.max(0, v * v * s.y + 2 * v * u * cy + u * u * y) }));
    await brNap(tabId, rnd(6, 22));
  }
  // not awaited: Chrome handles input in order, so the press that follows lands after these, and its own reply says so
  Promise.all(sent).catch(() => {});
  st.mouse = { x, y };
}

async function brClickAt(tabId, x, y, button = "left", clickCount = 1, modifiers = 0) {
  const buttons = button === "right" ? 2 : 1;
  const down = brSend(tabId, "Input.dispatchMouseEvent", { type: "mousePressed", x, y, button, buttons, clickCount, modifiers });
  await brNap(tabId, rnd(45, 130));   // press-to-release gap, like a finger
  await Promise.all([down, brSend(tabId, "Input.dispatchMouseEvent", { type: "mouseReleased", x, y, button, buttons: 0, clickCount, modifiers })]);
}

const BR_MAC = /Mac/i.test((typeof navigator !== "undefined" && navigator.userAgent) || "");
const BR_EDIT_CMDS = { a: "selectAll", c: "copy", v: "paste", x: "cut", z: "undo" };

async function brKey(tabId, k) {
  let mods = 0;
  const modEvent = (type, m) => brSend(tabId, "Input.dispatchKeyEvent", { type, key: m.key, code: m.code,
    windowsVirtualKeyCode: m.keyCode, nativeVirtualKeyCode: m.keyCode, modifiers: mods });
  for (const m of k.mods) { mods |= m.bit; await modEvent("rawKeyDown", m); }
  const base = { key: k.key, code: k.code, windowsVirtualKeyCode: k.keyCode, nativeVirtualKeyCode: k.keyCode, modifiers: k.modifiers };
  const down = { ...base, type: k.text ? "keyDown" : "rawKeyDown" };
  if (k.text) { down.text = k.text; down.unmodifiedText = k.text; }
  // macOS Chrome only runs editing shortcuts sent this way when they are named as commands
  if (BR_MAC && (k.modifiers & 4) && BR_EDIT_CMDS[k.key.toLowerCase()]) down.commands = [BR_EDIT_CMDS[k.key.toLowerCase()]];
  await brSend(tabId, "Input.dispatchKeyEvent", down);
  await brNap(tabId, rnd(30, 90));
  await brSend(tabId, "Input.dispatchKeyEvent", { ...base, type: "keyUp" });
  for (const m of [...k.mods].reverse()) { mods &= ~m.bit; await modEvent("keyUp", m); }
}

// Real click at T when possible, else in-page events.
async function brPointer(tabId, st, T, kind, mods = 0) {
  const what = { click: "clicked", dblclick: "double-clicked", rightclick: "right-clicked", hover: "hovered over", submit: "pressed" }[kind];
  if (!T.xy && !(T.info.width > 0 && T.info.height > 0))
    throw new Error(`${brDesc(T)} is not visible (zero size or hidden): scroll to it, open its menu first, or target its label`);
  if (T.info.covered && /^i?frame\b/i.test(T.info.covered) && kind !== "hover")   // the click would land in another page, not in the element the caller named
    throw new Error(`refused (a frame, ${T.info.covered}, covers ${brDesc(T)}: the click would land inside it, possibly on another site. Scroll or close the overlay first, or target the frame's own content)`);
  let input = "real";
  if (st.attached && T.coords) {
    await brMove(tabId, st, T.x, T.y);
    await brNap(tabId, rnd(120, 380));   // hover, then press
    if (kind !== "hover") {
      const button = kind === "rightclick" ? "right" : "left";
      await brClickAt(tabId, T.x, T.y, button, 1, mods);
      if (kind === "dblclick") { await brNap(tabId, rnd(60, 120)); await brClickAt(tabId, T.x, T.y, button, 2, mods); }
    }
  } else {
    input = "synthetic";
    brPick(await brPage(tabId, [T.frameId], "synthetic", T.xy ? { x: T.x, y: T.y, kind, mods } : { ref: T.info.ref, kind, mods }), brTgt(T).ref);
  }
  const note = T.info.covered && input === "real" ? ` (note: the point was covered by ${T.info.covered}, which got the click)` : "";
  return { did: `${what} ${brDesc(T)}${note}${input === "synthetic" ? brWhy(st) : ""}`, input, target: brTgt(T) };
}

// ---------------------------------------------------------------- kinds
async function brMouseAct(a, tabId, st, kind) {
  const T = await brLocate(tabId, a.target);
  if ((kind === "click" || kind === "dblclick") && T.info.submits) throw new Error(BR_SUBMIT_REFUSAL);
  return brPointer(tabId, st, T, kind, brModifiers(a.modifiers));
}

async function brSubmitAct(a, tabId, st) {
  const T0 = await brLocate(tabId, a.target, { settle: false });
  const s = brPick(await brPage(tabId, [T0.frameId], "submit_target", { ref: T0.info.ref }), a.target);
  const T = await brLocate(tabId, brRefName(T0.frameId, s.ref));
  if (s.mode === "click") return brPointer(tabId, st, T, "submit");
  if (st.attached && T.coords) {   // a field: focus it and press Enter, like a person
    if (!T.info.focused) { await brMove(tabId, st, T.x, T.y); await brNap(tabId, rnd(100, 250)); await brClickAt(tabId, T.x, T.y); }
    await brNap(tabId, rnd(150, 350));
    await brKey(tabId, brParseKey("Enter"));
    return { did: `pressed Enter in ${brDesc(T)} to submit its form`, input: "real", target: brTgt(T) };
  }
  brPick(await brPage(tabId, [T.frameId], "synthetic", { ref: T.info.ref, kind: "submit" }), a.target);
  return { did: `submitted the form of ${brDesc(T)}${brWhy(st)}`, input: "synthetic", target: brTgt(T) };
}

async function brDragAct(a, tabId, st) {
  if (a.to == null || a.to === "") throw new Error('drag needs "to": where to drop it (a ref, css=, text=, role= or {x,y})');
  const A = await brLocate(tabId, a.target);
  const B = await brLocate(tabId, a.to, { scroll: false });
  if (!st.attached || !A.coords || !B.coords)
    throw new Error("drag needs the real mouse with both points on screen: close DevTools on this tab, scroll so both are visible, and retry");
  st.dragData = null;
  await brSend(tabId, "Input.setInterceptDrags", { enabled: true }).catch(() => {});   // so HTML5 drag-and-drop works too
  try {
    await brMove(tabId, st, A.x, A.y);
    await brNap(tabId, rnd(100, 250));
    await brSend(tabId, "Input.dispatchMouseEvent", { type: "mousePressed", x: A.x, y: A.y, button: "left", buttons: 1, clickCount: 1 });
    await brNap(tabId, rnd(150, 300));
    await brMove(tabId, st, B.x, B.y, 1);
    await brNap(tabId, rnd(150, 300));
    if (st.dragData) for (const type of ["dragEnter", "dragOver", "drop"]) {
      await brSend(tabId, "Input.dispatchDragEvent", { type, x: B.x, y: B.y, data: st.dragData, modifiers: 0 });
      await brNap(tabId, rnd(40, 90));
    }
    await brSend(tabId, "Input.dispatchMouseEvent", { type: "mouseReleased", x: B.x, y: B.y, button: "left", buttons: 0, clickCount: 1 });
  } finally {
    await brSend(tabId, "Input.setInterceptDrags", { enabled: false }).catch(() => {});
  }
  return { did: `dragged ${brDesc(A)} to ${brDesc(B)}${st.dragData ? " (HTML drag-and-drop)" : ""}`, input: "real", target: brTgt(A) };
}

async function brScrollAct(a, tabId, st) {
  if (a.to === "top" || a.to === "bottom") {
    let frameId = 0, ref, T = null;
    if (a.target != null && a.target !== "") { T = await brLocate(tabId, a.target, { scroll: false }); frameId = T.frameId; ref = T.info.ref; }
    const r = brPick(await brPage(tabId, [frameId], "scroll_edge", { ref, to: a.to }), a.target);
    return { did: `scrolled ${T ? "inside " + brDesc(T) : "the page"} to the ${a.to}`, input: "synthetic", target: T ? brTgt(T) : null, extra: { scroll_y: r.y } };
  }
  const dx = Number(a.dx) || 0, dy = Number(a.dy) || 0;
  if (!dx && !dy) throw new Error('scroll needs dy (pixels down, negative = up), dx, or to: "top"|"bottom"');
  let T = null, x, y;
  if (a.target != null && a.target !== "") { T = await brLocate(tabId, a.target, { scroll: false }); x = T.x; y = T.y; }
  else { const vp = brPick(await brPage(tabId, [0], "viewport", {})); x = vp.w / 2 + rnd(-40, 40); y = vp.h / 2 + rnd(-40, 40); }
  let input = "real";
  if (st.attached && (!T || T.coords)) {
    await brMove(tabId, st, x, y);
    const ticks = Math.min(60, Math.max(1, Math.ceil(Math.max(Math.abs(dx), Math.abs(dy)) / 120)));
    for (let i = 0; i < ticks; i++) {   // a hand on a wheel: many small turns
      await brSend(tabId, "Input.dispatchMouseEvent", { type: "mouseWheel", x, y, deltaX: dx / ticks, deltaY: dy / ticks });
      await brNap(tabId, rnd(16, 45));
    }
    await brNap(tabId, rnd(300, 600));
  } else {
    input = "synthetic";
    brPick(await brPage(tabId, [T ? T.frameId : 0], "scroll_by", { ref: T ? T.info.ref : undefined, dx, dy }), a.target);
  }
  const vp2 = (await brPage(tabId, [0], "viewport", {}))[0].result;
  return { did: `scrolled by ${dx},${dy}${T ? " over " + brDesc(T) : ""}${input === "synthetic" ? brWhy(st) : ""}`, input,
    target: T ? brTgt(T) : null, extra: { scroll_x: vp2.x, scroll_y: vp2.y } };
}

async function brScrollToAct(a, tabId) {
  const T = await brLocate(tabId, a.target);
  return { did: `scrolled ${brDesc(T)} into view`, input: "synthetic", target: brTgt(T) };
}

// The focused editable element, as a located target (null when nothing is focused).
async function brFocused(tabId) {
  const res = await brPage(tabId, "all", "focused", {});
  const top = res.find((r) => r.frameId === 0);
  const pick = top && top.result.ok ? top : res.find((r) => r.frameId !== 0 && r.result.ok);
  return pick ? brLocate(tabId, brRefName(pick.frameId, pick.result.ref), { scroll: false }) : null;
}

function brTypedText(T, text) { return !T.info.sensitive && text.length <= 40 ? JSON.stringify(text) : text.length + " chars"; }

async function brTypeAct(a, tabId, st) {
  const text = a.text == null ? "" : String(a.text);
  const T = a.target != null && a.target !== "" ? await brLocate(tabId, a.target) : await brFocused(tabId);
  if (!T) throw new Error("nothing is focused: give a target to type into (a ref like e12, css=..., text=...)");
  if (T.info.sensitive && a.allow_sensitive !== true) throw new Error("refused (sensitive field: type it yourself)");
  if (!T.info.editable) throw new Error(`${brDesc(T)} is not a text field: target a textbox (input, textarea or editable area)`);
  const real = st.attached && T.coords, ref = T.info.ref, fr = [T.frameId];
  if (real && !T.info.focused) { await brMove(tabId, st, T.x, T.y); await brNap(tabId, rnd(100, 250)); await brClickAt(tabId, T.x, T.y); await brNap(tabId, rnd(150, 350)); }
  else await brPage(tabId, fr, "focus", { ref });
  if (a.clear) {
    await brPage(tabId, fr, "select_all", { ref });
    if (real) await brKey(tabId, brParseKey("Backspace"));
    else brPick(await brPage(tabId, fr, "fill", { ref, text: "", allow: true }), a.target);
  } else await brPage(tabId, fr, "caret_end", { ref, keep: T.info.focused });   // a click lands mid-text: type at the end
  if (text) {
    if (!real) brPick(await brPage(tabId, fr, "type_synthetic", { ref, text }), a.target);
    else if (text.length > 120) await brSend(tabId, "Input.insertText", { text }, 10000);   // long text: one real insert, stays under the time cap
    else await typeText((m, p) => brSend(tabId, m, p), text);
  }
  if (a.submit) {
    if (real) await brKey(tabId, brParseKey("Enter"));
    else brPick(await brPage(tabId, fr, "synthetic", { ref, kind: "submit" }), a.target);
  }
  return { did: `typed ${brTypedText(T, text)} into ${brDesc(T)}${a.clear ? " (cleared first)" : ""}${a.submit ? " and pressed Enter" : ""}${real ? "" : brWhy(st)}`,
    input: real ? "real" : "synthetic", target: brTgt(T) };
}

async function brFillAct(a, tabId) {
  const text = a.text == null ? "" : String(a.text);
  const T = await brLocate(tabId, a.target, { settle: false });
  brPick(await brPage(tabId, [T.frameId], "fill", { ref: T.info.ref, text, allow: a.allow_sensitive === true }), a.target);
  return { did: `filled ${brTypedText(T, text)} into ${brDesc(T)}`, input: "synthetic", target: brTgt(T) };
}

async function brKeyAct(a, tabId, st) {
  const k = brParseKey(a.key);
  if (!k) throw new Error(`unknown key "${a.key}": use names like Enter, Tab, Escape, ArrowDown, PageDown, F5, a letter, or combos like ctrl+a, ctrl+shift+t, alt+Left`);
  const n = Math.round(brClamp(a.repeat, 1, 1, 50));
  if (a.allow_sensitive !== true && k.key.length === 1 && !(k.modifiers & 7)) {   // typing letters one key at a time must not get around the field guard
    const fr = await brPage(tabId, "all", "focused").catch(() => []);
    if (fr.some((r) => r.result && r.result.sensitive)) throw new Error("refused (sensitive field: type it yourself)");
  }
  for (let i = 0; i < n; i++) {
    if (st.attached) await brKey(tabId, k);
    else brPick(await brPage(tabId, [0], "key_synthetic", { key: k.key, code: k.code, modifiers: k.modifiers }));
    if (i < n - 1) await brNap(tabId, rnd(40, 110));
  }
  return { did: `pressed ${a.key}${n > 1 ? " " + n + " times" : ""}${st.attached ? "" : brWhy(st) + "; key events made in the page do not trigger browser defaults"}`,
    input: st.attached ? "real" : "synthetic" };
}

async function brSelectAct(a, tabId, st) {
  if (a.value == null) throw new Error("select needs value: the option's value or its visible text");
  const value = String(a.value);
  const T = await brLocate(tabId, a.target);
  if (T.info.tag === "SELECT") {   // a native drop-down's popup cannot be clicked, so set it the way the page would
    const r = brPick(await brPage(tabId, [T.frameId], "select", { ref: T.info.ref, value }), a.target);
    return { did: `selected "${r.chosen}" in ${brDesc(T)}`, input: "synthetic", target: brTgt(T) };
  }
  await brPointer(tabId, st, T, "click");   // ARIA combobox/listbox: open it, then click the option
  await nap(rnd(300, 600));   // the list has to render
  const res = await brPage(tabId, "all", "find_option", { text: value });
  const hit = res.find((r) => r.result.ok);
  if (!hit) throw new Error(`opened ${brDesc(T)} but no option "${value}" showed up: take a snapshot to see the list`);
  const O = await brLocate(tabId, brRefName(hit.frameId, hit.result.ref));
  const r = await brPointer(tabId, st, O, "click");
  return { did: `selected ${brDesc(O)} in ${brDesc(T)}`, input: r.input, target: brTgt(T) };
}

async function brCheckAct(a, tabId, st) {
  const want = a.checked !== false;
  const T = await brLocate(tabId, a.target);
  const s = brPick(await brPage(tabId, [T.frameId], "check_info", { ref: T.info.ref }), a.target);
  if (s.checked === want) return { did: `${brDesc(T)} was already ${want ? "checked" : "unchecked"}`, input: "real", target: brTgt(T) };
  const C = s.clickRef === T.info.ref ? T : await brLocate(tabId, brRefName(T.frameId, s.clickRef));
  const r = await brPointer(tabId, st, C, "click");
  await nap(150);   // the page's own handler has to run
  const s2 = brPick(await brPage(tabId, [T.frameId], "check_info", { ref: T.info.ref }), a.target);
  if (s2.checked !== want) throw new Error(`clicked ${brDesc(C)} but ${brDesc(T)} is still ${s2.checked ? "checked" : "unchecked"}: take a snapshot; the page may use a different control`);
  return { did: `${want ? "checked" : "unchecked"} ${brDesc(T)}`, input: r.input, target: brTgt(T) };
}

async function brClearAct(a, tabId) {
  const T = await brLocate(tabId, a.target, { settle: false });
  brPick(await brPage(tabId, [T.frameId], "fill", { ref: T.info.ref, text: "", allow: true }), a.target);
  return { did: `cleared ${brDesc(T)}`, input: "synthetic", target: brTgt(T) };
}

async function brFocusAct(a, tabId) {
  const T = await brLocate(tabId, a.target, { settle: false });
  brPick(await brPage(tabId, [T.frameId], "focus", { ref: T.info.ref }), a.target);
  return { did: `focused ${brDesc(T)}`, input: "synthetic", target: brTgt(T) };
}

async function brUploadAct(a, tabId, st) {
  const files = Array.isArray(a.files) ? a.files.map(String) : typeof a.files === "string" ? [a.files] : [];
  if (!files.length) throw new Error("upload needs files: a list of absolute file paths");
  if (!st.attached) throw new Error("file upload needs the debugger, which could not attach (DevTools open on this tab?): close DevTools and retry");
  const p = a.target != null && a.target !== "" ? brParseTarget(a.target) : null;
  if (p && p.kind === "xy") throw new Error("upload needs an element target (a ref, css=, text= or role=), not a point");
  const res = await brPage(tabId, p && p.kind === "ref" ? [p.frame] : "all", "file_input", { t: p });
  const hit = res.find((r) => r.result.ok);
  if (!hit) throw new Error(brPageErr(res.length ? res[0].result : { err: p && p.kind === "ref" ? "stale" : "nofile" }, a.target || "file input"));
  const f = hit.result;
  if (f.disabled) throw new Error("that file input is disabled on the page: finish the earlier steps of the form first");
  if (files.length > 1 && !f.multiple) throw new Error("this file input takes one file: pass a single path");
  // Find the same input in the page's main world through the debugger (by its child-index path), then set the files.
  const where = hit.frameId ? await brFrameContext(tabId, hit.frameId) : {};
  const expr = `(function(p){let n=document;for(const s of p){n=s==="s"?n.shadowRoot:n.children[s];if(!n)return null}return n})(${JSON.stringify(f.path)})`;
  const r = await brSend(tabId, "Runtime.evaluate", { expression: expr, returnByValue: false, ...(where.ctx ? { contextId: where.ctx } : {}) }, 4000, where.sid);
  const obj = r && r.result;
  if (!obj || obj.subtype !== "node" || !obj.objectId) throw new Error("found the file input but could not reach it through the debugger (the page changed): take a new snapshot and retry");
  try {
    await brSend(tabId, "DOM.setFileInputFiles", { files, objectId: obj.objectId }, 10000, where.sid);   // Chrome fires input + change
  } finally {
    brSend(tabId, "Runtime.releaseObject", { objectId: obj.objectId }, 2000, where.sid).catch(() => {});
  }
  const ref = brRefName(hit.frameId, f.ref);
  return { did: `attached ${files.length} file${files.length > 1 ? "s" : ""} to file input${f.name ? ` "${f.name}"` : ""} (${f.how})`,
    input: "real", target: { ref, role: "file", name: f.name }, extra: { files: files.map(brBaseName), input_ref: ref, found_by: f.how } };
}

async function brDialogAct(a, tabId, st) {
  const d = st.dialog;
  if (!d) throw new Error("no JavaScript dialog is open on this tab (alerts are accepted by themselves and listed in dialogs_seen)");
  const accept = a.accept !== false;
  const p = { accept };
  if (a.text != null && d.type === "prompt") p.promptText = String(a.text);
  await brSend(tabId, "Page.handleJavaScriptDialog", p, 4000, d.sid || undefined);
  clearTimeout(d.timer);
  st.dialog = null;
  return { did: `${accept ? "accepted" : "dismissed"} the ${d.type} dialog${p.promptText != null ? ` (answered ${p.promptText.length} chars)` : ""}`, input: "real" };
}

async function brResizeAct(a, tabId, st) {
  if (a.reset) {
    if (st.attached) { await brSend(tabId, "Emulation.clearDeviceMetricsOverride").catch(() => {}); await brDesktopSize(tabId); }
    return { did: "viewport size back to the window's own", input: "real" };
  }
  const w = Math.round(brClamp(a.width, 0, 0, 4000)), h = Math.round(brClamp(a.height, 0, 0, 4000));
  if (w < 200 || h < 200) throw new Error("resize needs width and height in CSS pixels (200 to 4000), e.g. 390 x 844 for a phone");
  const dsf = brClamp(a.device_scale, 1, 0.5, 4), mobile = !!a.mobile;
  if (!st.attached) throw new Error("resize needs the debugger, which could not attach (DevTools open on this tab?): close DevTools and retry");
  await brSend(tabId, "Emulation.setDeviceMetricsOverride", { width: w, height: h, deviceScaleFactor: dsf, mobile });
  const t = await chrome.tabs.get(tabId);
  return { did: `viewport set to ${w}x${h}${mobile ? " (mobile)" : ""}${dsf !== 1 ? " at scale " + dsf : ""}`, input: "real" };
}

const BR_ACTS = {
  click: (a, t, st) => brMouseAct(a, t, st, "click"),
  dblclick: (a, t, st) => brMouseAct(a, t, st, "dblclick"),
  rightclick: (a, t, st) => brMouseAct(a, t, st, "rightclick"),
  hover: (a, t, st) => brMouseAct(a, t, st, "hover"),
  submit: brSubmitAct, drag: brDragAct, scroll: brScrollAct, scroll_to: brScrollToAct, type: brTypeAct, fill: brFillAct,
  key: brKeyAct, select: brSelectAct, check: brCheckAct, clear: brClearAct, focus: brFocusAct, upload: brUploadAct,
};
