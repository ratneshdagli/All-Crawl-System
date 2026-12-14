// Run: node extension/test/browser_helpers.test.js   (plain asserts, no dependencies; exit code 0 = all passed)
const assert = require("assert");
const path = require("path");
const h = require(path.join(__dirname, "..", "browser_helpers.js"));

let n = 0;
const t = (name, fn) => { fn(); n++; console.log("ok -", name); };

t("tab titles that are addresses lose secret queries", () => {
  assert.strictEqual(h.brRedactTitle("auth.example.com/cb?code=abc&state=1"), "auth.example.com/cb?REDACTED");
  assert.strictEqual(h.brRedactTitle("Why? Because code = life"), "Why? Because code = life");
  assert.strictEqual(h.brRedactTitle("site.com/search?q=shoes"), "site.com/search?q=shoes");
});

t("target parser: refs", () => {
  assert.deepStrictEqual(h.brParseTarget("e12"), { kind: "ref", frame: 0, ref: "e12" });
  assert.deepStrictEqual(h.brParseTarget("f3e5"), { kind: "ref", frame: 3, ref: "e5" });
  assert.deepStrictEqual(h.brParseTarget(" e7 "), { kind: "ref", frame: 0, ref: "e7" });
});
t("target parser: css, text, role, bare css", () => {
  assert.deepStrictEqual(h.brParseTarget("css=#login > button"), { kind: "css", sel: "#login > button" });
  assert.deepStrictEqual(h.brParseTarget("text=Sign in"), { kind: "text", text: "Sign in" });
  assert.deepStrictEqual(h.brParseTarget('text="Sign in"'), { kind: "text", text: "Sign in" });
  assert.deepStrictEqual(h.brParseTarget("role=button[name=Save]"), { kind: "role", role: "button", name: "Save" });
  assert.deepStrictEqual(h.brParseTarget('role=link[name="Read more"]'), { kind: "role", role: "link", name: "Read more" });
  assert.deepStrictEqual(h.brParseTarget("role=textbox"), { kind: "role", role: "textbox", name: "" });
  assert.deepStrictEqual(h.brParseTarget("button.primary"), { kind: "css", sel: "button.primary" });
  assert.deepStrictEqual(h.brParseTarget("e12x"), { kind: "css", sel: "e12x" });
});
t("target parser: points and errors", () => {
  assert.deepStrictEqual(h.brParseTarget({ x: 10, y: "20" }), { kind: "xy", x: 10, y: 20 });
  assert.throws(() => h.brParseTarget({ x: "a", y: 1 }), /point target/);
  assert.throws(() => h.brParseTarget(""), /empty target/);
  assert.throws(() => h.brParseTarget(null), /empty target/);
  assert.throws(() => h.brParseTarget("role=button[name=Save"), /bad role target/);
});

t("key parser: named keys", () => {
  const e = h.brParseKey("Enter");
  assert.strictEqual(e.key, "Enter"); assert.strictEqual(e.code, "Enter"); assert.strictEqual(e.keyCode, 13);
  assert.strictEqual(e.text, "\r"); assert.strictEqual(e.modifiers, 0);
  assert.strictEqual(h.brParseKey("esc").key, "Escape");
  assert.strictEqual(h.brParseKey("ArrowDown").keyCode, 40);
  assert.strictEqual(h.brParseKey("PageDown").code, "PageDown");
  assert.strictEqual(h.brParseKey("F5").keyCode, 116);
  assert.strictEqual(h.brParseKey("Space").key, " ");
  assert.strictEqual(h.brParseKey("Tab").text, undefined);
});
t("key parser: combos", () => {
  const a = h.brParseKey("ctrl+a");
  assert.strictEqual(a.key, "a"); assert.strictEqual(a.code, "KeyA"); assert.strictEqual(a.keyCode, 65);
  assert.strictEqual(a.modifiers, 2); assert.strictEqual(a.text, undefined);
  assert.deepStrictEqual(a.mods.map((m) => m.key), ["Control"]);
  const t3 = h.brParseKey("ctrl+shift+t");
  assert.strictEqual(t3.modifiers, 10); assert.strictEqual(t3.key, "T");
  assert.deepStrictEqual(t3.mods.map((m) => m.code), ["ControlLeft", "ShiftLeft"]);
  const al = h.brParseKey("alt+Left");
  assert.strictEqual(al.key, "ArrowLeft"); assert.strictEqual(al.modifiers, 1);
  const sa = h.brParseKey("shift+a");
  assert.strictEqual(sa.key, "A"); assert.strictEqual(sa.text, "A");
  assert.strictEqual(h.brParseKey("cmd+c").modifiers, 4);
  assert.strictEqual(h.brParseKey("ctrl++").key, "+");
  assert.strictEqual(h.brParseKey("7").code, "Digit7");
  assert.strictEqual(h.brParseKey("/").keyCode, 191);
});
t("key parser: unknown", () => {
  assert.strictEqual(h.brParseKey("hyper+a"), null);
  assert.strictEqual(h.brParseKey("NotAKey"), null);
  assert.strictEqual(h.brParseKey(""), null);
});
t("modifiers", () => {
  assert.strictEqual(h.brModifiers("ctrl|shift"), 10);
  assert.strictEqual(h.brModifiers(["alt", "meta"]), 5);
  assert.strictEqual(h.brModifiers(undefined), 0);
});

t("diff: ignores ref numbers and indentation", () => {
  const d = h.brDiffLines('[e1] button "A"\n[e2] link "B"', '  [e7] button "A"\n[e9] link "B"');
  assert.deepStrictEqual(d.added, []); assert.deepStrictEqual(d.removed, []); assert.strictEqual(d.ratio, 0);
});
t("diff: added and removed lines", () => {
  const d = h.brDiffLines('[e1] button "A"\n[e2] link "B"\n[e3] link "C"', '[e1] button "A"\n[e2] link "B"\n[e4] textbox "D"');
  assert.deepStrictEqual(d.added, ['[e4] textbox "D"']);
  assert.deepStrictEqual(d.removed, ['link "C"']);
  assert.ok(Math.abs(d.ratio - 2 / 6) < 1e-9);
});
t("diff: duplicates counted, full change ratio 1", () => {
  const d = h.brDiffLines("[e1] x\n[e2] x", "[e1] x");
  assert.deepStrictEqual(d.removed, ["x"]);
  assert.strictEqual(h.brDiffLines("a", "b").ratio, 1);
  assert.strictEqual(h.brDiffLines("", "").ratio, 0);
});
t("prefix refs for sub frames", () => {
  assert.strictEqual(h.brPrefixRefs('[e1] button "A"\n  [e2] link "B -> [e3]"', 3), '[f3e1] button "A"\n  [f3e2] link "B -> [e3]"');
  assert.strictEqual(h.brPrefixRefs("[e1] a", 0), "[e1] a");
  assert.strictEqual(h.brRefName(0, "e4"), "e4");
  assert.strictEqual(h.brRefName(2, "e4"), "f2e4");
});

t("redaction: secret params", () => {
  const r = h.brRedactUrl("https://api.x.com/v1?q=shoes&access_token=abc123&apiKey=zzz&page=2");
  assert.ok(!r.includes("abc123") && !r.includes("zzz"), r);
  assert.ok(r.includes("access_token=REDACTED") && r.includes("apiKey=REDACTED") && r.includes("q=shoes") && r.includes("page=2"), r);
  const s = h.brRedactUrl("https://x.com/a?X-Amz-Signature=deadbeef&password=p");
  assert.ok(!s.includes("deadbeef") && !s.includes("=p&") && !s.endsWith("=p"), s);
});
t("redaction: userinfo, fragment, untouched urls, data urls", () => {
  const u = h.brRedactUrl("https://bob:hunter2@x.com/");
  assert.ok(!u.includes("hunter2") && !u.includes("bob"), u);
  const f = h.brRedactUrl("https://x.com/cb#access_token=tok&state=1");
  assert.ok(!f.includes("tok&") && f.includes("state=1"), f);
  assert.strictEqual(h.brRedactUrl("https://x.com/a?b=c%20d"), "https://x.com/a?b=c%20d");
  assert.strictEqual(h.brRedactUrl("data:image/png;base64,AAAA"), "data:image/png;base64,...");
  assert.ok(h.brRedactUrl("https://x.com/" + "a".repeat(400)).length <= 303);
});

t("sensitive fields", () => {
  assert.strictEqual(h.brIsSensitive({ type: "password" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "text", autocomplete: "cc-number" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "text", autocomplete: "one-time-code" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "tel", name: "cardNumber" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "text", id: "cvv2" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "text", label: "Security code" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "text", name: "otp" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "email", name: "email", autocomplete: "email" }), false);
  assert.strictEqual(h.brIsSensitive({ type: "text", name: "password" }), true);   // after a "show password" toggle
  assert.strictEqual(h.brIsSensitive({ type: "text", id: "user_pwd" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "text", label: "Your PIN" }), true);
  assert.strictEqual(h.brIsSensitive({ type: "text", name: "pinterest" }), false);
  assert.strictEqual(h.brIsSensitive({ type: "text", name: "q" }), false);
  assert.strictEqual(h.brIsSensitive(null), false);
});

t("jpeg size from SOF header", () => {
  const app0 = [0xFF, 0xE0, 0x00, 0x10, 0x4A, 0x46, 0x49, 0x46, 0x00, 0x01, 0x01, 0x00, 0x00, 0x01, 0x00, 0x01, 0x00, 0x00];
  const sof = [0xFF, 0xC0, 0x00, 0x11, 0x08, 0x00, 0x64, 0x00, 0xC8, 0x03, 1, 0x22, 0, 2, 0x11, 1, 3, 0x11, 1];
  const b64 = Buffer.from([0xFF, 0xD8, ...app0, ...sof, 0xFF, 0xD9]).toString("base64");
  assert.deepStrictEqual(h.brJpegSize(b64), { height: 100, width: 200 });
  assert.deepStrictEqual(h.brJpegSize("not base64!!"), { width: null, height: null });
  assert.deepStrictEqual(h.brJpegSize(Buffer.from("PNG").toString("base64")), { width: null, height: null });
});

t("url check, basename, clamp, cut", () => {
  assert.strictEqual(h.brIsHttpUrl("https://example.com/a?b"), true);
  assert.strictEqual(h.brIsHttpUrl("ftp://example.com"), false);
  assert.strictEqual(h.brIsHttpUrl("javascript:alert(1)"), false);
  assert.strictEqual(h.brIsHttpUrl("https://exa mple.com"), false);
  assert.strictEqual(h.brBaseName("C:\\Users\\me\\resume.pdf"), "resume.pdf");
  assert.strictEqual(h.brBaseName("/home/me/a.png"), "a.png");
  assert.strictEqual(h.brClamp(undefined, 5, 1, 10), 5);
  assert.strictEqual(h.brClamp(50, 5, 1, 10), 10);
  assert.strictEqual(h.brClamp("x", 5, 1, 10), 5);
  assert.strictEqual(h.brCut("abcdef", 4), "abc...");
});

console.log(`\n${n} groups passed`);
