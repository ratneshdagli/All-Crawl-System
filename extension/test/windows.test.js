// node extension/test/windows.test.js : ACS must only ever minimize or reuse a window that holds nothing of the owner's.
const fs = require("fs"), path = require("path"), vm = require("vm"), assert = require("assert");
const src = fs.readFileSync(path.join(__dirname, "..", "background.js"), "utf8");
const code = src.slice(src.indexOf("async function quietWindow"), src.indexOf("function waitForLoad"));

let tabs = [], wins = [], next = 1, created, moved = [], minimized = [], stored = {};
const win = (state = "maximized") => { const w = { id: next++, state, type: "normal" }; wins.push(w); return w; };
const tab = (windowId, url, openerTabId) => { const t = { id: next++, windowId, url, openerTabId }; tabs.push(t); return t; };
const chrome = {
  storage: { session: { get: async () => stored, set: async (v) => Object.assign(stored, v) } },
  tabs: {
    query: async (q) => tabs.filter((t) => q.windowId == null || t.windowId === q.windowId),
    get: async (id) => tabs.find((t) => t.id === id) || Promise.reject(new Error("no tab")),
    create: async ({ windowId, url }) => { const t = tab(windowId, url); setImmediate(() => created(t)); return t; },
    remove: async (id) => { tabs = tabs.filter((t) => t.id !== id); },
    move: async (id, { windowId }) => { tabs.find((t) => t.id === id).windowId = windowId; moved.push(id); },
    update: async (id, p) => { const t = tabs.find((x) => x.id === id); if (t) Object.assign(t, p); },
    onCreated: { addListener: (f) => { created = f; } }, onRemoved: { addListener: () => {} },
  },
  windows: {
    create: async ({ url, tabId }) => { const w = win(); if (url) tab(w.id, url); else tabs.find((t) => t.id === tabId).windowId = w.id; return w; },
    update: async (id, p) => { if (p.state === "minimized") minimized.push(id); if (p.state) wins.find((w) => w.id === id).state = p.state; },
    getAll: async () => wins.map((w) => ({ ...w, tabs: tabs.filter((t) => t.windowId === w.id) })),
  },
};
const box = { chrome, nap: () => new Promise((r) => setTimeout(r, 5)), setTimeout, console, acsWindowId: null };
vm.createContext(box);
vm.runInContext(code, box);
const settle = () => new Promise((r) => setTimeout(r, 700));

(async () => {
  const theirs = win(), myTab = tab(theirs.id, "https://mail.example/");
  const job = await box.openTab("https://site.example/");
  await settle();
  const acs = job.windowId;
  assert.strictEqual(job.muted, true, "a tab ACS opens makes no sound");
  assert.ok(!myTab.muted, "the owner's tabs keep theirs");
  assert.notStrictEqual(acs, theirs.id);
  assert.strictEqual(moved.length, 0, "ACS's own tab stays in ACS's window");

  minimized = [];
  const ctrlT = tab(theirs.id, "chrome://newtab/", myTab.id); created(ctrlT); await settle();
  assert.deepStrictEqual(minimized, [], "a new tab of the owner's minimizes nothing");

  const link = tab(acs, "https://pypi.org/"); created(link); await settle();
  assert.strictEqual(link.windowId, theirs.id, "a link that landed in ACS's window moves to the owner's");
  assert.ok(!link.muted, "and is not muted");

  const popup = tab(acs, "https://ad.example/", job.id); created(popup); await settle();
  assert.ok(minimized.includes(acs) && popup.windowId === acs, "a popup from an ACS page is still minimized");

  tab(acs, "https://theirs.example/");   // already there before this fix: that window is now the owner's
  minimized = [];
  const job2 = await box.openTab("https://other.example/");
  await settle();
  assert.notStrictEqual(job2.windowId, acs, "ACS leaves a window that holds the owner's tabs");
  const ctrlT2 = tab(acs, "chrome://newtab/", tabs.find((t) => t.url === "https://theirs.example/").id);
  minimized = []; created(ctrlT2); await settle();
  assert.deepStrictEqual(minimized, [], "and Ctrl+T there minimizes nothing");
  console.log("ok: windows");
  process.exit(0);
})().catch((e) => { console.error(e.message); process.exit(1); });
