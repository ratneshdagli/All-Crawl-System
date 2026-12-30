// In-page half of the ACS browser tool. brPage() in browser.js injects browser_helpers.js + this file into each
// frame's isolated world (page scripts cannot see it) and then calls __acsAgent(op, args). Element refs live in
// window.__acsRefs (ref -> WeakRef(element)) per frame; nothing is ever written into the page's DOM.
// Errors come back as {err: "<code>"}; browser.js turns the codes into plain words.
var __acsAgentV = 2;

function __acsAgent(op, a) {
  a = a || {};
  const W = window;
  if (!W.__acsRefs) { W.__acsRefs = new Map(); W.__acsRefN = 0; W.__acsRefOf = new WeakMap(); }

  const SKIP = new Set(["SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "HEAD", "META", "LINK", "TITLE"]);
  const INLINE = new Set(["SPAN", "B", "I", "EM", "STRONG", "SMALL", "CODE", "ABBR", "SUP", "SUB", "MARK", "TIME", "S",
    "U", "Q", "CITE", "KBD", "LABEL", "FONT", "BDI", "BDO", "DATA", "VAR", "DFN", "INS", "DEL"]);
  const INTERACTIVE = new Set(["button", "link", "textbox", "searchbox", "checkbox", "radio", "combobox", "listbox",
    "option", "menuitem", "menuitemcheckbox", "menuitemradio", "tab", "switch", "slider", "spinbutton", "file",
    "iframe", "treeitem", "clickable"]);
  const CONTAINER = new Set(["listbox", "treeitem", "clickable"]);   // interactive but may hold other controls
  const LANDMARK = new Set(["navigation", "main", "banner", "contentinfo", "complementary", "form", "search",
    "dialog", "alertdialog", "menu", "menubar", "tablist", "region", "tree", "grid"]);
  const NOTEXT = new Set(["textbox", "searchbox", "combobox", "listbox", "file", "slider", "spinbutton"]);

  const norm = (s) => String(s == null ? "" : s).replace(/\s+/g, " ").trim();
  const cut = (s, n) => { s = norm(s); return s.length > n ? s.slice(0, n - 1) + "…" : s; };
  const quote = (s) => '"' + String(s).replace(/"/g, "'") + '"';

  // Rendered children: open shadow roots instead of light DOM, slots by what is assigned to them.
  function kids(n) {
    if (n.shadowRoot) return [...n.shadowRoot.childNodes];
    if (n.tagName === "SLOT") { const s = n.assignedNodes({ flatten: true }); return s.length ? s : [...n.childNodes]; }
    return [...n.childNodes];
  }
  function visit(node, fn) {
    for (const c of kids(node)) {
      if (c.nodeType !== 1 || SKIP.has(c.tagName)) continue;
      if (fn(c) !== false) visit(c, fn);
    }
  }
  function deepAll(sel, root) {
    root = root || document;
    const out = [...root.querySelectorAll(sel)];
    for (const h of root.querySelectorAll("*")) if (h.shadowRoot) out.push(...deepAll(sel, h.shadowRoot));
    return out;
  }
  function hiddenEl(el) {
    if (el.checkVisibility) return !el.checkVisibility({ visibilityProperty: true }) && getComputedStyle(el).display !== "contents";
    const s = getComputedStyle(el);
    return s.display === "none" || s.visibility === "hidden";
  }
  // aria-hidden alone is not "invisible": Gmail keeps its whole compose window under it. Drop such a subtree only
  // when it holds nothing a person could use (decorative icons and duplicate text).
  const USABLE = 'a[href],button,input:not([type=hidden]),select,textarea,[contenteditable]:not([contenteditable="false"]),[role=button],[role=textbox],[tabindex]:not([tabindex="-1"])';
  const skipEl = (el) => hiddenEl(el) || (el.getAttribute("aria-hidden") === "true" && !el.matches(USABLE) && !el.querySelector(USABLE));
  const isFileInput = (el) => el.tagName === "INPUT" && el.type === "file";
  const hasBox = (r) => r.width > 0 && r.height > 0;
  const offscreen = (r) => r.bottom < 0 || r.right < 0 || r.top > innerHeight || r.left > innerWidth;

  function roleOf(el) {
    const ar = (el.getAttribute("role") || "").trim().split(/\s+/)[0].toLowerCase();
    if (ar && ar !== "presentation" && ar !== "none" && ar !== "generic") return ar;
    switch (el.tagName) {
      case "A": case "AREA": return el.hasAttribute("href") ? "link" : "";
      case "BUTTON": case "SUMMARY": return "button";
      case "SELECT": return el.multiple || el.size > 1 ? "listbox" : "combobox";
      case "TEXTAREA": return "textbox";
      case "IFRAME": case "FRAME": return "iframe";
      case "H1": case "H2": case "H3": case "H4": case "H5": case "H6": return "heading";
      case "NAV": return "navigation";
      case "MAIN": return "main";
      case "HEADER": return "banner";
      case "FOOTER": return "contentinfo";
      case "ASIDE": return "complementary";
      case "FORM": return "form";
      case "SEARCH": return "search";
      case "DIALOG": return "dialog";
      case "SECTION": return el.hasAttribute("aria-label") || el.hasAttribute("aria-labelledby") ? "region" : "";
      case "UL": case "OL": case "MENU": return "list";
      case "TABLE": return "table";
      case "OPTION": return "option";
      case "INPUT": {
        const t = el.type;
        if (t === "hidden") return "";
        if (/^(button|submit|reset|image)$/.test(t)) return "button";
        if (t === "checkbox") return "checkbox";
        if (t === "radio") return "radio";
        if (t === "range") return "slider";
        if (t === "number") return "spinbutton";
        if (t === "file") return "file";
        if (t === "search") return "searchbox";
        return el.hasAttribute("list") ? "combobox" : "textbox";
      }
    }
    if (el.isContentEditable && !(el.parentElement && el.parentElement.isContentEditable)) return "textbox";
    return "";
  }
  const clickable = (el) => el.hasAttribute("onclick") ||
    (el.hasAttribute("tabindex") && el.tabIndex >= 0 && el !== document.body && el !== document.documentElement);
  const roleOrClick = (el) => roleOf(el) || (clickable(el) ? "clickable" : "");

  function ariaName(el) {
    const by = el.getAttribute("aria-labelledby");
    if (by) {
      const root = el.getRootNode();
      const t = by.split(/\s+/).map((id) => { const x = (root.getElementById && root.getElementById(id)) || document.getElementById(id); return x ? x.textContent : ""; }).join(" ");
      if (norm(t)) return cut(t, 80);
    }
    return cut(el.getAttribute("aria-label"), 80);
  }
  // A label's own words: a wrapped <select> or <textarea> puts its options or content in the label's innerText.
  const labelText = (l, el) => !l.contains(el) ? l.innerText : [...l.childNodes].map((n) => n === el ? ""
    : n.nodeType === 3 ? n.data : n.nodeType !== 1 || hiddenEl(n) ? "" : n.contains(el) ? labelText(n, el) : n.innerText || "").join(" ");
  function nameOf(el, role) {
    const an = ariaName(el);
    if (an) return an;
    if (el.labels && el.labels.length) { const t = [...el.labels].map((l) => labelText(l, el)).join(" "); if (norm(t)) return cut(t, 80); }
    if (role === "iframe") return cut(el.title || el.name || el.getAttribute("src") || "", 80);
    if (el.tagName === "INPUT" && /^(button|submit|reset)$/.test(el.type)) return cut(el.value || el.type, 80);
    if (NOTEXT.has(role) || el.tagName === "SELECT" || el.tagName === "TEXTAREA")
      return cut(el.getAttribute("placeholder") || el.getAttribute("title") || el.getAttribute("name") || "", 80);
    const t = norm(el.innerText);
    if (t) return cut(t, 80);
    const img = el.querySelector && el.querySelector("img[alt],[aria-label],[title]");
    return cut((img && (img.getAttribute("alt") || img.getAttribute("aria-label") || img.getAttribute("title"))) ||
      el.getAttribute("title") || el.getAttribute("alt") || "", 80);
  }
  const editable = (el) => (el.tagName === "INPUT" && !/^(button|submit|reset|checkbox|radio|file|image|range|color|hidden)$/.test(el.type)) ||
    el.tagName === "TEXTAREA" || !!el.isContentEditable;
  const sensitive = (el) => editable(el) && brIsSensitive({ type: el.type, autocomplete: el.getAttribute("autocomplete"),
    name: el.getAttribute("name"), id: el.id, label: el.getAttribute("aria-label") });
  function submitsForm(el) {
    const c = el.closest ? el.closest("button,input") : null;
    if (!c || !c.form) return false;
    if (c.tagName === "BUTTON") return (c.getAttribute("type") || "submit").toLowerCase() === "submit";
    return c.type === "submit" || c.type === "image";
  }

  function reg(el) {
    const old = W.__acsRefOf.get(el);
    if (old) { const w = W.__acsRefs.get(old); if (w && w.deref() === el) return old; }
    const r = "e" + (++W.__acsRefN);
    W.__acsRefs.set(r, new WeakRef(el)); W.__acsRefOf.set(el, r);
    return r;
  }
  function getRef(r) { const w = W.__acsRefs.get(r), el = w && w.deref(); return el && el.isConnected ? el : null; }
  function deepActive() { let x = document.activeElement; while (x && x.shadowRoot && x.shadowRoot.activeElement) x = x.shadowRoot.activeElement; return x; }
  function deepPoint(x, y) {
    let h = document.elementFromPoint(x, y);
    while (h && h.shadowRoot) { const i = h.shadowRoot.elementFromPoint(x, y); if (!i || i === h) break; h = i; }
    return h;
  }
  function within(inner, outer) {   // composed (shadow-crossing) containment
    for (let n = inner; n; n = n.parentNode || n.host) if (n === outer) return true;
    return false;
  }
  const label = (el) => el.tagName.toLowerCase() + (el.id ? "#" + el.id : "") +
    (typeof el.className === "string" && el.className.trim() ? "." + el.className.trim().split(/\s+/)[0] : "");

  // ---- one snapshot line for an interactive element
  function line(el, role, ref, r, hid) {
    const name = nameOf(el, role);
    let s = "[" + ref + "] " + role + (name ? " " + quote(name) : "");
    if (role === "link") {
      let v = el.getAttribute("href") || "";
      try { const u = new URL(el.href, location.href); v = u.origin === location.origin ? u.pathname + u.search + u.hash : u.href; } catch (e) {}
      if (v && !/^javascript:/i.test(v)) s += " -> " + cut(v, 100);
    }
    if (el.tagName === "SELECT") {
      const o = el.selectedOptions[0];
      if (o) s += " value=" + quote(cut(o.text, 60));
      const opts = [...el.options].map((x) => cut(x.text, 30));
      s += " options=[" + opts.slice(0, 12).join(",") + (opts.length > 12 ? ",...(+" + (opts.length - 12) + ")" : "") + "]";
    } else if (editable(el)) {
      const v = el.isContentEditable ? el.innerText : el.value;
      if (norm(v)) s += sensitive(el) ? " value=(hidden)" : " value=" + quote(cut(v, 80));
    } else if (role === "slider" || role === "spinbutton") {
      const v = el.value != null && el.value !== "" ? el.value : el.getAttribute("aria-valuenow");
      if (v != null) s += " value=" + quote(cut(v, 20));
    }
    if (role === "file") s += " (input type=file)" + (el.multiple ? " multiple" : "") + (el.files && el.files.length ? " files=" + el.files.length : "");
    if (el.checked === true || el.getAttribute("aria-checked") === "true") s += " checked";
    if (el.getAttribute("aria-pressed") === "true") s += " pressed";
    if (el.getAttribute("aria-selected") === "true" || (el.tagName === "OPTION" && el.selected)) s += " selected";
    const ex = el.getAttribute("aria-expanded");
    if (ex) s += ex === "true" ? " expanded" : " collapsed";
    if (el.disabled || el.getAttribute("aria-disabled") === "true") s += " disabled";
    if (el.required || el.getAttribute("aria-required") === "true") s += " required";
    if (hid) s += " hidden";
    else if (offscreen(r)) s += " (offscreen)";
    return s;
  }

  function snapshot(root) {
    if (!root) { W.__acsRefs = new Map(); W.__acsRefN = 0; W.__acsRefOf = new WeakMap(); }   // renumber from 1
    const out = [], ctx = { all: a.mode === "all", buf: "", chars: 0, budget: a.budget || 24000, cut: false, iframes: 0 };
    const push = (d, s) => {
      if (ctx.chars > ctx.budget) { ctx.cut = true; return; }
      const l = "  ".repeat(d) + s; out.push(l); ctx.chars += l.length + 1;
    };
    const flush = (d) => { if (ctx.all) { const t = norm(ctx.buf); if (t) push(d, ". " + cut(t, 160)); } ctx.buf = ""; };
    function walk(nodes, d) {
      for (const c of nodes) {
        if (ctx.cut) return;
        if (c.nodeType === 3) { if (ctx.all) ctx.buf += " " + c.data; continue; }
        if (c.nodeType !== 1 || SKIP.has(c.tagName)) continue;
        const el = c, file = isFileInput(el);
        if (!file && skipEl(el)) continue;
        if (el.tagName === "BR") { ctx.buf += " "; continue; }
        const role = roleOrClick(el);
        // a label that only repeats its control's name (shown on that control's own line) is not written twice
        if (ctx.all && el.tagName === "LABEL" && el.control && !skipEl(el.control) && hasBox(el.control.getBoundingClientRect())) {
          const c = el.control, t = norm(labelText(el, c));
          if (t && t.length <= 80 && nameOf(c, roleOf(c)).includes(t) && [...el.querySelectorAll(USABLE)].every((x) => x === c)) {
            flush(d);
            if (el.contains(c)) walk([c], d);
            continue;
          }
        }
        // a table row of plain text is one line, so the cells stay together
        if (ctx.all && el.tagName === "TR" && (!role || role === "row") && ![...el.querySelectorAll("*")].some((x) =>
            x.shadowRoot || x.tagName === "IFRAME" || x.tagName === "TABLE" || isFileInput(x) || INTERACTIVE.has(roleOrClick(x)))) {
          flush(d);
          const t = [...el.cells].filter((x) => !skipEl(x)).map((x) => cut(norm(x.innerText), 160)).join(" | ");
          if (t.replace(/[ |]/g, "")) push(d, ". " + t);
          continue;
        }
        if (!role && INLINE.has(el.tagName)) { walk(kids(el), d); continue; }
        flush(d);
        if (role === "heading") {
          const lv = Number(el.getAttribute("aria-level") || el.tagName.slice(1)) || 2, t = cut(el.innerText, 120);
          if (t) push(d, "#".repeat(Math.min(Math.max(lv, 1), 6)) + " " + t);
          continue;
        }
        if (INTERACTIVE.has(role) || file) {
          const r = el.getBoundingClientRect();
          if (!file && !hasBox(r)) { walk(kids(el), d); continue; }   // zero-size wrapper: its children may show
          push(d, line(el, file ? "file" : role, reg(el), r, file && (hiddenEl(el) || !hasBox(r))));
          if (role === "iframe") ctx.iframes++;
          if (CONTAINER.has(role) && el.tagName !== "SELECT") walk(kids(el), d + 1);
          continue;
        }
        if (LANDMARK.has(role) || (ctx.all && (role === "list" || role === "table"))) {
          const mark = out.length, nm = ariaName(el);
          push(d, role + (nm ? " " + quote(nm) : ""));
          walk(kids(el), d + 1); flush(d + 1);
          if (out.length === mark + 1) out.pop();   // nothing inside worth showing
          continue;
        }
        walk(kids(el), d);
        flush(d);
      }
    }
    walk(root ? [root] : kids(document.documentElement), 0);
    flush(0);
    return { tree: out.join("\n"), url: location.href, title: document.title, truncated: ctx.cut, iframes: ctx.iframes };
  }

  function find() {
    const words = norm(a.query).toLowerCase().split(" ").filter(Boolean), hits = [];
    if (!words.length) return { matches: [] };
    visit(document.documentElement, (el) => {
      if (hits.length >= 300) return false;
      const file = isFileInput(el);
      if (!file && skipEl(el)) return false;
      const role = roleOrClick(el), inter = INTERACTIVE.has(role) || file;
      const own = [...el.childNodes].some((n) => n.nodeType === 3 && n.data.trim());
      if (!inter && role !== "heading" && !own) return true;
      const r = el.getBoundingClientRect();
      if (!file && !hasBox(r)) return true;
      const name = inter || role === "heading" ? nameOf(el, role) : "";
      const text = cut(el.innerText || "", 160);
      const hay = (role + " " + name + " " + text + " " + (el.getAttribute("placeholder") || "")).toLowerCase();
      if (words.every((w) => hay.includes(w))) hits.push({ el, role: role || el.tagName.toLowerCase(), name, text, inter, r });
      return !(inter && !CONTAINER.has(role));   // the inside of a button/link is part of it
    });
    const keep = hits.filter((h) => !hits.some((o) => o !== h && within(o.el, h.el)));   // smallest match wins
    keep.sort((x, y) => y.inter - x.inter);
    return { matches: keep.slice(0, a.limit || 20).map((h) => ({ ref: reg(h.el), role: h.role, name: h.name,
      text: h.text === h.name ? "" : h.text, visible: !offscreen(h.r) })) };
  }

  // ---- target resolution
  function pickVisible(list) { return list.find((e) => !skipEl(e) && hasBox(e.getBoundingClientRect())) || list[0] || null; }
  function byText(text) {
    const t = norm(text).toLowerCase();
    if (!t) return null;
    let best = null, bs = -1;
    const score = (el, s, len) => { const v = s + (INTERACTIVE.has(roleOrClick(el)) ? 2 : 0) + 1 / (1 + len / 50); if (v >= bs) { best = el; bs = v; } };
    visit(document.documentElement, (el) => {   // visible text
      if (skipEl(el) || !norm(el.textContent).toLowerCase().includes(t)) return false;
      if (!hasBox(el.getBoundingClientRect())) return true;
      const it = norm(el.innerText).toLowerCase();
      if (it.includes(t)) score(el, it === t ? 4 : 0, it.length);
      return true;
    });
    for (const el of deepAll("[aria-label],[title],[alt],[placeholder],input[type=submit],input[type=button]")) {   // labels
      const v = norm(el.getAttribute("aria-label") || (el.tagName === "INPUT" && /^(submit|button)$/.test(el.type) ? el.value : "") ||
        el.getAttribute("title") || el.getAttribute("alt") || el.getAttribute("placeholder")).toLowerCase();
      if (v.includes(t) && !skipEl(el) && hasBox(el.getBoundingClientRect())) score(el, v === t ? 4 : 0, v.length);
    }
    if (best && best.closest) {   // a span inside a button: act on the button
      const ia = best.closest("a[href],button,[role=button],[role=link],[role=menuitem],[role=tab],[role=option],summary,label");
      if (ia && ia !== best && norm(ia.innerText).toLowerCase() === norm(best.innerText).toLowerCase()) best = ia;
    }
    return best;
  }
  function byRole(role, name) {
    const n = norm(name).toLowerCase();
    let best = null, bs = 0;
    visit(document.documentElement, (el) => {
      if (!isFileInput(el) && skipEl(el)) return false;
      const r = roleOrClick(el);
      if (r !== role && !(role === "textbox" && r === "searchbox")) return true;
      if (!isFileInput(el) && !hasBox(el.getBoundingClientRect())) return true;
      const nm = nameOf(el, r).toLowerCase();
      if (n && !nm.includes(n)) return true;
      const s = !n || nm === n ? 2 : 1;
      if (s > bs) { best = el; bs = s; }
      return true;
    });
    return best;
  }
  function resolveT(t) {
    if (!t) return null;
    if (t.kind === "ref") return getRef(t.ref);
    if (t.kind === "css") return pickVisible(deepAll(t.sel));
    if (t.kind === "text") return byText(t.text);
    if (t.kind === "role") return byRole(t.role, t.name);
    return null;
  }
  function describe(el, opt) {
    if (opt && opt.scroll) {
      const r0 = el.getBoundingClientRect();
      if (r0.top < 0 || r0.left < 0 || r0.bottom > innerHeight || r0.right > innerWidth) el.scrollIntoView({ block: "center", inline: "center", behavior: "instant" });
    }
    const r = el.getBoundingClientRect(), role = roleOrClick(el) || el.tagName.toLowerCase();
    const x0 = Math.max(r.left, 0), x1 = Math.min(r.right, innerWidth), y0 = Math.max(r.top, 0), y1 = Math.min(r.bottom, innerHeight);
    const x = (x0 + x1) / 2 + (x1 - x0) * (Math.random() - 0.5) * 0.3, y = (y0 + y1) / 2 + (y1 - y0) * (Math.random() - 0.5) * 0.3;
    let covered = null;
    if (x1 > x0 && y1 > y0) { const h = deepPoint(x, y); if (h && !within(h, el) && !within(el, h)) covered = label(h); }
    return { ok: true, ref: reg(el), role, name: nameOf(el, role), tag: el.tagName, x, y, left: r.left, top: r.top,
      width: r.width, height: r.height, vw: innerWidth, vh: innerHeight, submits: submitsForm(el), sensitive: sensitive(el),
      editable: editable(el), isFile: isFileInput(el), focused: deepActive() === el, covered };
  }
  function idxPath(el) {   // child-index path from document, "s" = enter the shadow root; used by the debugger side
    const p = [];
    let n = el;
    while (n) {
      const par = n.parentElement;
      if (par) { p.unshift([...par.children].indexOf(n)); n = par; continue; }
      const root = n.getRootNode();
      if (root instanceof ShadowRoot) { p.unshift("s", [...root.children].indexOf(n)); n = root.host; }
      else { p.unshift([...document.children].indexOf(n)); n = null; }
    }
    return p;
  }
  function fileFor(el) {
    if (!el) { const all = deepAll("input[type=file]"); return all.length ? [all[0], all.length === 1 ? "the only file input on the page" : "the first of " + all.length + " file inputs on the page"] : [null]; }
    if (isFileInput(el)) return [el, "the target itself"];
    if (el.tagName === "LABEL" && el.control && isFileInput(el.control)) return [el.control, "the input of that label"];
    const lab = el.closest && el.closest("label");
    if (lab && lab.control && isFileInput(lab.control)) return [lab.control, "the input of the enclosing label"];
    const inside = (el.querySelector && el.querySelector("input[type=file]")) || (el.shadowRoot && deepAll("input[type=file]", el.shadowRoot)[0]);
    if (inside) return [inside, "a file input inside the target"];
    for (let p = el.parentElement, i = 0; p && i < 6; p = p.parentElement, i++) {
      const f = p.querySelector("input[type=file]");
      if (f) return [f, "the nearest file input around the target"];
    }
    const [f, how] = fileFor(null);
    return f ? [f, how + " (nothing closer to the target)"] : [null];
  }
  function setValue(el, v) {   // native setter, so React-style pages notice
    const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    Object.getOwnPropertyDescriptor(proto, "value").set.call(el, v);
  }
  function selectContents(el) {
    if (el.select && !el.isContentEditable) { el.select(); return; }
    const rg = document.createRange(); rg.selectNodeContents(el);
    const s = getSelection(); s.removeAllRanges(); s.addRange(rg);
  }
  const fire = (el, type) => el.dispatchEvent(new Event(type, { bubbles: true, composed: true }));

  // ---- ops
  let R = null;
  if (a.ref) { R = getRef(a.ref); if (!R) return { err: "stale" }; }
  try {
    switch (op) {
      case "snapshot": return snapshot(R);
      case "find": return find();
      case "resolve": {
        let el;
        try { el = resolveT(a.t); } catch (e) { return { err: "badcss" }; }
        if (!el) return { err: a.t && a.t.kind === "ref" ? "stale" : "nomatch" };
        return describe(el, a);
      }
      case "at_point": {
        const el = deepPoint(a.x, a.y);
        return el ? Object.assign(describe(el, null), { x: a.x, y: a.y }) : { ok: true, role: "point", name: "", x: a.x, y: a.y };
      }
      case "focused": {
        const el = deepActive();
        if (!el || el === document.body || el === document.documentElement) return { none: true };
        if (el.tagName === "IFRAME" || el.tagName === "FRAME") return { iframe: true };
        return describe(el, null);
      }
      case "viewport": return { w: innerWidth, h: innerHeight, x: scrollX, y: scrollY };
      case "text": {
        const el = R || document.body || document.documentElement, t = el.innerText || "";
        return { text: t.slice(0, a.max || 30000), total: t.length, url: location.href, title: document.title };
      }
      case "has_text": return { yes: norm(document.body ? document.body.innerText : "").toLowerCase().includes(norm(a.q).toLowerCase()) };
      case "selector": {
        try { return { yes: deepAll(a.sel).some((e) => !skipEl(e) && hasBox(e.getBoundingClientRect())) }; }
        catch (e) { return { err: "badcss" }; }
      }
      case "quiet": {   // ms since the DOM last changed
        if (!W.__acsMut) {
          W.__acsLast = Date.now();
          W.__acsMut = new MutationObserver(() => { W.__acsLast = Date.now(); });
          W.__acsMut.observe(document, { subtree: true, childList: true, attributes: true, characterData: true });
        }
        clearTimeout(W.__acsMutT);
        W.__acsMutT = setTimeout(() => { if (W.__acsMut) W.__acsMut.disconnect(); W.__acsMut = null; }, 30000);
        return { ms: Date.now() - W.__acsLast };
      }
      case "frame_index": {   // which of the parent's frames is this one (works cross-origin)
        try { const p = window.parent; if (p !== window) for (let i = 0; i < p.frames.length; i++) if (p.frames[i] === window) return { idx: i }; } catch (e) {}
        return { idx: -1 };
      }
      case "iframe_rect": {   // viewport position of a child frame's content box, as seen from this frame
        const all = deepAll("iframe,frame");
        let el = a.idx >= 0 ? all.find((f) => f.contentWindow === window.frames[a.idx]) : null;
        if (!el && a.url) el = all.find((f) => f.src === a.url) || null;
        if (!el) return { err: "noframe" };
        const r0 = el.getBoundingClientRect();
        if (r0.top < 0 || r0.bottom > innerHeight || r0.left < 0 || r0.right > innerWidth) el.scrollIntoView({ block: "center", behavior: "instant" });
        const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
        return { x: r.left + el.clientLeft + parseFloat(cs.paddingLeft || 0), y: r.top + el.clientTop + parseFloat(cs.paddingTop || 0) };
      }
      case "synthetic": {   // in-page events: only when real input is impossible
        const el = R || deepPoint(a.x, a.y);
        if (!el) return { err: "nomatch" };
        if (a.kind === "submit") {
          const f = el.form || (el.closest && el.closest("form"));
          if (!f) return { err: "noform" };
          const btn = el.tagName === "BUTTON" || /^(submit|image)$/.test(el.type) ? el : undefined;
          btn ? f.requestSubmit(btn) : f.requestSubmit();
          return { ok: true };
        }
        if (offscreen(el.getBoundingClientRect())) el.scrollIntoView({ block: "center", behavior: "instant" });
        const r = el.getBoundingClientRect(), m = a.mods || 0;
        const o = { bubbles: true, cancelable: true, composed: true, view: window, clientX: r.left + r.width / 2,
          clientY: r.top + r.height / 2, altKey: !!(m & 1), ctrlKey: !!(m & 2), metaKey: !!(m & 4), shiftKey: !!(m & 8),
          button: a.kind === "rightclick" ? 2 : 0 };
        const ev = (t, P) => el.dispatchEvent(new (P || MouseEvent)(t, o));
        ev("pointerover", PointerEvent); ev("mouseover"); ev("pointermove", PointerEvent); ev("mousemove");
        if (a.kind === "hover") return { ok: true };
        ev("pointerdown", PointerEvent); ev("mousedown"); if (el.focus) el.focus(); ev("pointerup", PointerEvent); ev("mouseup");
        if (a.kind === "rightclick") { ev("contextmenu"); return { ok: true }; }
        el.click();
        if (a.kind === "dblclick") { el.click(); ev("dblclick"); }
        return { ok: true };
      }
      case "key_synthetic": {
        const el = deepActive() || document.body, m = a.modifiers || 0;
        const o = { key: a.key, code: a.code, bubbles: true, cancelable: true, composed: true,
          altKey: !!(m & 1), ctrlKey: !!(m & 2), metaKey: !!(m & 4), shiftKey: !!(m & 8) };
        el.dispatchEvent(new KeyboardEvent("keydown", o)); el.dispatchEvent(new KeyboardEvent("keyup", o));
        if (a.key === "Enter" && el.form && el.tagName === "INPUT") el.form.requestSubmit();
        return { ok: true };
      }
      case "fill": {
        if (!R) return { err: "stale" };
        if (sensitive(R) && !a.allow) return { err: "sensitive" };
        if (R.tagName === "SELECT") return { err: "isselect" };
        if (!editable(R)) return { err: "noteditable" };
        R.focus();
        if (R.isContentEditable) {
          selectContents(R);
          if (!(a.text ? document.execCommand("insertText", false, a.text) : document.execCommand("delete"))) { R.textContent = a.text; fire(R, "input"); }
        } else { setValue(R, a.text); fire(R, "input"); fire(R, "change"); }
        return { ok: true };
      }
      case "type_synthetic": {
        if (!R) return { err: "stale" };
        R.focus();
        if (R.isContentEditable) document.execCommand("insertText", false, a.text);
        else {
          const v = R.value || "", from = R.selectionStart, to = R.selectionEnd;   // null on number, email and the like
          setValue(R, from != null && to > from ? v.slice(0, from) + a.text + v.slice(to) : v + a.text);
          R.dispatchEvent(new InputEvent("input", { bubbles: true, composed: true, inputType: "insertText", data: a.text }));
          fire(R, "change");
        }
        return { ok: true };
      }
      case "select_all": if (R) { R.focus(); selectContents(R); } return { ok: true };
      case "caret_end": {
        if (!R) return { ok: true };
        if (a.keep) {   // the field already had focus and something is selected (ctrl+a): typing replaces it
          const s = getSelection();
          if (R.isContentEditable ? !s.isCollapsed && within(s.anchorNode, R) : R.selectionEnd > R.selectionStart) return { ok: true };
        }
        if (R.isContentEditable) { const rg = document.createRange(); rg.selectNodeContents(R); rg.collapse(false); const s = getSelection(); s.removeAllRanges(); s.addRange(rg); }
        else try { const n = (R.value || "").length; R.setSelectionRange(n, n); } catch (e) {}
        return { ok: true };
      }
      case "focus": if (R && R.focus) R.focus(); return { ok: true, focused: deepActive() === R };
      case "scroll_edge": {
        const s = R || document.scrollingElement || document.documentElement;
        s.scrollTo({ top: a.to === "top" ? 0 : s.scrollHeight, behavior: "instant" });
        return { ok: true, y: s.scrollTop };
      }
      case "scroll_by": {
        (R || window).scrollBy({ left: a.dx || 0, top: a.dy || 0, behavior: "instant" });
        return { ok: true };
      }
      case "select": {
        if (!R) return { err: "stale" };
        if (R.tagName !== "SELECT") return { aria: true };
        const v = norm(a.value).toLowerCase(), opts = [...R.options];
        const o = opts.find((x) => x.value === a.value) || opts.find((x) => norm(x.text).toLowerCase() === v) ||
          opts.find((x) => norm(x.text).toLowerCase().includes(v));
        if (!o) return { err: "nooption", options: opts.slice(0, 30).map((x) => cut(x.text, 40)) };
        if (o.disabled) return { err: "disabledoption" };
        R.focus();
        if (R.multiple) o.selected = true; else R.value = o.value;
        fire(R, "input"); fire(R, "change");
        return { ok: true, chosen: cut(o.text, 80) };
      }
      case "find_option": {   // an open ARIA listbox/menu: the option with this text
        const t = norm(a.text).toLowerCase();
        let best = null, bs = 0;
        visit(document.documentElement, (el) => {
          if (skipEl(el)) return false;
          const r = roleOf(el);
          if (!/^(option|menuitem|menuitemradio|menuitemcheckbox|treeitem|listitem)$/.test(r) && el.tagName !== "LI") return true;
          if (!hasBox(el.getBoundingClientRect())) return true;
          const tx = norm(el.innerText || el.getAttribute("aria-label")).toLowerCase();
          const s = tx === t ? 2 : tx.includes(t) ? 1 : 0;
          if (s > bs) { best = el; bs = s; }
          return true;
        });
        return best ? describe(best, { scroll: true }) : { err: "nomatch" };
      }
      case "check_info": {
        if (!R) return { err: "stale" };
        const box = R.tagName === "LABEL" && R.control ? R.control : R;
        const checked = box.checked != null ? box.checked : box.getAttribute("aria-checked") === "true";
        let click = R;
        if (!hasBox(R.getBoundingClientRect()) || skipEl(R)) {   // custom checkbox: hidden input, visible label
          const lab = (box.labels && [...box.labels].find((l) => hasBox(l.getBoundingClientRect()))) || box.parentElement;
          if (lab) click = lab;
        }
        return { ok: true, checked: !!checked, clickRef: reg(click) };
      }
      case "submit_target": {
        if (!R) return { err: "stale" };
        if (R.tagName === "FORM") {
          const btn = [...R.querySelectorAll("button:not([type]),button[type=submit],input[type=submit],input[type=image]")]
            .find((b) => hasBox(b.getBoundingClientRect()));
          if (btn) return Object.assign(describe(btn, { scroll: true }), { mode: "click" });
          const f = [...R.elements].find((e) => editable(e) && hasBox(e.getBoundingClientRect()));
          return f ? Object.assign(describe(f, { scroll: true }), { mode: "enter" }) : { err: "nosubmit" };
        }
        return Object.assign(describe(R, null), { mode: editable(R) || R.tagName === "SELECT" ? "enter" : "click" });
      }
      case "file_input": {
        let el = null;
        if (a.t) { try { el = resolveT(a.t); } catch (e) { return { err: "badcss" }; } if (!el) return { err: a.t.kind === "ref" ? "stale" : "nomatch" }; }
        const [inp, how] = fileFor(el);
        if (!inp) return { err: "nofile" };
        return { ok: true, ref: reg(inp), how, path: idxPath(inp), multiple: inp.multiple, disabled: inp.disabled, name: nameOf(inp, "file") };
      }
    }
    return { err: "page", message: "unknown page op " + op };
  } catch (e) {
    return { err: "page", message: String((e && e.message) || e).slice(0, 200) };
  }
}
