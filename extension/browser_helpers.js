// Pure helpers for the ACS browser tool. Loaded three ways: importScripts() in the service worker, injected into
// pages (before browser_page.js), and require()d by test/browser_helpers.test.js. Top level uses only `function` and
// `var`, so injecting this file twice into the same page is harmless.

var BR_KEYS = {   // name -> [windowsVirtualKeyCode, code, text]
  Enter: [13, "Enter", "\r"], Tab: [9, "Tab"], Escape: [27, "Escape"], Backspace: [8, "Backspace"],
  Delete: [46, "Delete"], Insert: [45, "Insert"], Home: [36, "Home"], End: [35, "End"], PageUp: [33, "PageUp"],
  PageDown: [34, "PageDown"], ArrowUp: [38, "ArrowUp"], ArrowDown: [40, "ArrowDown"], ArrowLeft: [37, "ArrowLeft"],
  ArrowRight: [39, "ArrowRight"], Space: [32, "Space", " "],
};
var BR_KEY_ALIAS = {
  enter: "Enter", return: "Enter", tab: "Tab", esc: "Escape", escape: "Escape", backspace: "Backspace",
  delete: "Delete", del: "Delete", insert: "Insert", ins: "Insert", home: "Home", end: "End", pageup: "PageUp",
  pgup: "PageUp", pagedown: "PageDown", pgdn: "PageDown", up: "ArrowUp", down: "ArrowDown", left: "ArrowLeft",
  right: "ArrowRight", arrowup: "ArrowUp", arrowdown: "ArrowDown", arrowleft: "ArrowLeft", arrowright: "ArrowRight",
  space: "Space", spacebar: "Space",
};
var BR_MODS = {   // name -> [CDP modifier bit, key, code, keyCode]
  alt: [1, "Alt", "AltLeft", 18], option: [1, "Alt", "AltLeft", 18],
  ctrl: [2, "Control", "ControlLeft", 17], control: [2, "Control", "ControlLeft", 17],
  meta: [4, "Meta", "MetaLeft", 91], cmd: [4, "Meta", "MetaLeft", 91], command: [4, "Meta", "MetaLeft", 91],
  win: [4, "Meta", "MetaLeft", 91], shift: [8, "Shift", "ShiftLeft", 16],
};
var BR_PUNCT = {   // char -> [keyCode, code]
  "-": [189, "Minus"], "=": [187, "Equal"], ",": [188, "Comma"], ".": [190, "Period"], "/": [191, "Slash"],
  ";": [186, "Semicolon"], "'": [222, "Quote"], "[": [219, "BracketLeft"], "]": [221, "BracketRight"],
  "\\": [220, "Backslash"], "`": [192, "Backquote"],
};

// "ctrl+shift+t" -> {key, code, keyCode, text, modifiers, mods:[...]}; null when the key is unknown.
function brParseKey(spec) {
  var parts = String(spec == null ? "" : spec).trim().split(/\+(?=.)/).map(function (s) { return s.trim(); })
    .filter(function (s) { return s; });
  if (!parts.length) return null;
  var modifiers = 0, mods = [];
  for (var i = 0; i < parts.length - 1; i++) {
    var m = BR_MODS[parts[i].toLowerCase()];
    if (!m) return null;
    if (!(modifiers & m[0])) { modifiers |= m[0]; mods.push({ key: m[1], code: m[2], keyCode: m[3], bit: m[0] }); }
  }
  var raw = parts[parts.length - 1], name = BR_KEY_ALIAS[raw.toLowerCase()] || raw;
  var key, code, keyCode, text;
  if (BR_KEYS[name]) { keyCode = BR_KEYS[name][0]; code = BR_KEYS[name][1]; text = BR_KEYS[name][2]; key = name === "Space" ? " " : name; }
  else if (/^f([1-9]|1[0-2])$/i.test(name)) { var n = Number(name.slice(1)); key = "F" + n; code = key; keyCode = 111 + n; }
  else if (/^[a-z]$/i.test(name)) {
    var up = name.toUpperCase(); keyCode = up.charCodeAt(0); code = "Key" + up;
    key = (modifiers & 8) ? up : name.toLowerCase(); text = key;
  }
  else if (/^[0-9]$/.test(name)) { keyCode = 48 + Number(name); code = "Digit" + name; key = name; text = name; }
  else if (BR_MODS[name.toLowerCase()]) { var mm = BR_MODS[name.toLowerCase()]; key = mm[1]; code = mm[2]; keyCode = mm[3]; }
  else if (name.length === 1 && name >= " " && name <= "~") {
    var p = BR_PUNCT[name] || [0, ""]; key = name; text = name; keyCode = p[0]; code = p[1];
  }
  else return null;
  if (modifiers & 7) text = undefined;   // ctrl/alt/meta combos type nothing
  return { key: key, code: code, keyCode: keyCode, text: text, modifiers: modifiers, mods: mods };
}

// "ctrl|shift" (also "ctrl+shift", ["ctrl","shift"]) -> CDP modifier bitmask.
function brModifiers(spec) {
  if (!spec) return 0;
  var list = Array.isArray(spec) ? spec : String(spec).split(/[|+, ]+/);
  var bits = 0;
  for (var i = 0; i < list.length; i++) { var m = BR_MODS[String(list[i]).trim().toLowerCase()]; if (m) bits |= m[0]; }
  return bits;
}

// Target forms: "e12" / "f3e5" (ref), "css=...", "text=...", "role=button[name=Save]", {x,y}, other strings = css.
function brParseTarget(t) {
  if (t && typeof t === "object") {
    var x = Number(t.x), y = Number(t.y);
    if (isFinite(x) && isFinite(y) && t.x !== null && t.y !== null) return { kind: "xy", x: x, y: y };
    throw new Error('a point target needs numbers, like {"x": 100, "y": 200}');
  }
  var s = String(t == null ? "" : t).trim();
  if (!s) throw new Error("empty target: use a ref like e12, css=<selector>, text=<visible text>, role=button[name=Save] or {x,y}");
  var m = /^(?:f(\d+))?e(\d+)$/.exec(s);
  if (m) return { kind: "ref", frame: m[1] ? Number(m[1]) : 0, ref: "e" + m[2] };
  if (/^css=/i.test(s)) return { kind: "css", sel: s.slice(4).trim() };
  if (/^text=/i.test(s)) return { kind: "text", text: brUnquote(s.slice(5).trim()) };
  m = /^role=([a-z]+)\s*(?:\[\s*name\s*=\s*(.*?)\s*\])?$/i.exec(s);
  if (m) return { kind: "role", role: m[1].toLowerCase(), name: brUnquote(m[2] || "") };
  if (/^role=/i.test(s)) throw new Error('bad role target: write it like role=button[name="Save"]');
  return { kind: "css", sel: s };
}

function brUnquote(s) { var m = /^(["'])(.*)\1$/.exec(s); return m ? m[2] : s; }

function brRefName(frameId, ref) { return frameId ? "f" + frameId + ref : ref; }

// Refs in a sub frame's tree get the frame prefix: "[e5]" -> "[f3e5]".
function brPrefixRefs(tree, frameId) {
  return frameId ? String(tree).replace(/^(\s*)\[e(\d+)\]/gm, "$1[f" + frameId + "e$2]") : String(tree);
}

// Line diff of two snapshot texts, ignoring ref numbers and indentation. ratio = share of lines that changed.
function brDiffLines(oldText, newText) {
  var key = function (l) { return l.replace(/\[(?:f\d+)?e\d+\]\s?/g, "").trim(); };
  var A = String(oldText || "").split("\n").filter(function (l) { return l.trim(); });
  var B = String(newText || "").split("\n").filter(function (l) { return l.trim(); });
  var count = new Map(), added = [], removed = [];
  A.forEach(function (l) { var k = key(l); count.set(k, (count.get(k) || 0) + 1); });
  B.forEach(function (l) { var k = key(l), c = count.get(k) || 0; if (c > 0) count.set(k, c - 1); else added.push(l); });
  A.forEach(function (l) { var k = key(l), c = count.get(k) || 0; if (c > 0) { removed.push(k); count.set(k, c - 1); } });
  return { added: added, removed: removed, ratio: (added.length + removed.length) / Math.max(1, A.length + B.length) };
}

var BR_SECRET_PARAM = /token|key|secret|auth|password|passwd|sig|session|code|jwt|credential/i;

// URL safe to report: no user:pass, secret-looking query/fragment params replaced by REDACTED, data: URLs cut.
function brRedactUrl(u) {
  var s = String(u == null ? "" : u);
  if (/^data:/i.test(s)) return s.slice(0, Math.min(s.indexOf(",") + 1 || 40, 60)) + "...";
  var url;
  try { url = new URL(s); } catch (e) { return s.length > 300 ? s.slice(0, 300) + "..." : s; }
  var changed = false;
  if (url.username || url.password) { url.username = ""; url.password = ""; changed = true; }
  var keys = Array.from(url.searchParams.keys());
  for (var i = 0; i < keys.length; i++) {
    if (BR_SECRET_PARAM.test(keys[i])) { url.searchParams.set(keys[i], "REDACTED"); changed = true; }
  }
  if (url.hash.indexOf("=") > 0) {
    var h = new URLSearchParams(url.hash.slice(1)), hk = Array.from(h.keys()), hc = false;
    for (var j = 0; j < hk.length; j++) if (BR_SECRET_PARAM.test(hk[j])) { h.set(hk[j], "REDACTED"); hc = true; }
    if (hc) { url.hash = h.toString(); changed = true; }
  }
  var out = changed ? url.toString() : s;
  return out.length > 300 ? out.slice(0, 300) + "..." : out;
}

// A tab title that is really an address ("host/path?code=..."): cut its query when it looks secret.
function brRedactTitle(t) {
  var s = String(t == null ? "" : t), q = s.indexOf("?");
  return q > 0 && !/\s/.test(s) && /=/.test(s.slice(q)) && BR_SECRET_PARAM.test(s.slice(q)) ? s.slice(0, q) + "?REDACTED" : s;
}

// f = {type, autocomplete, name, id, label}: true for passwords, card numbers, CVCs, one-time codes.
function brIsSensitive(f) {
  if (!f) return false;
  if (String(f.type || "").toLowerCase() === "password") return true;
  if (/cc-number|cc-csc|cc-exp|one-time-code|current-password|new-password/i.test(String(f.autocomplete || ""))) return true;
  return /(card.?num|cvv|cvc|security.?code|otp|pass(word|wd|code)|pwd|\bpin\b)/i.test([f.name, f.id, f.label].join(" "));   // a "show password" toggle turns type=password into type=text
}

// Width and height of a base64 JPEG, read from its SOF header (no image library needed).
function brJpegSize(b64) {
  var none = { width: null, height: null }, s;
  try { s = atob(String(b64 || "").slice(0, 87384)); } catch (e) { return none; }
  if (s.charCodeAt(0) !== 0xFF || s.charCodeAt(1) !== 0xD8) return none;
  var i = 2;
  while (i + 8 < s.length) {
    if (s.charCodeAt(i) !== 0xFF) { i++; continue; }
    var m = s.charCodeAt(i + 1);
    if (m === 0xFF) { i++; continue; }
    if (m >= 0xC0 && m <= 0xCF && m !== 0xC4 && m !== 0xC8 && m !== 0xCC)
      return { height: (s.charCodeAt(i + 5) << 8) | s.charCodeAt(i + 6), width: (s.charCodeAt(i + 7) << 8) | s.charCodeAt(i + 8) };
    if (m === 0xD8 || m === 0x01 || (m >= 0xD0 && m <= 0xD7)) { i += 2; continue; }
    i += 2 + ((s.charCodeAt(i + 2) << 8) | s.charCodeAt(i + 3));
  }
  return none;
}

function brIsHttpUrl(u) {
  if (typeof u !== "string" || !/^https?:\/\/\S+$/i.test(u.trim())) return false;
  try { new URL(u.trim()); return true; } catch (e) { return false; }
}

function brBaseName(p) { return String(p).split(/[\\/]/).pop(); }

function brCut(s, n) { s = String(s == null ? "" : s); return s.length > n ? s.slice(0, n - 1) + "..." : s; }

// Number from v, else def, kept inside [lo, hi].
function brClamp(v, def, lo, hi) { var n = Number(v); if (v == null || v === "" || !isFinite(n)) n = def; return Math.min(Math.max(n, lo), hi); }

if (typeof module !== "undefined" && module.exports) {
  module.exports = { brParseKey: brParseKey, brModifiers: brModifiers, brParseTarget: brParseTarget,
    brRefName: brRefName, brRedactTitle: brRedactTitle, brPrefixRefs: brPrefixRefs, brDiffLines: brDiffLines, brRedactUrl: brRedactUrl,
    brIsSensitive: brIsSensitive, brJpegSize: brJpegSize, brIsHttpUrl: brIsHttpUrl, brBaseName: brBaseName,
    brCut: brCut, brClamp: brClamp };
}
