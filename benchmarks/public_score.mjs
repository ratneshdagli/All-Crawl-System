// Score an ACS run with the published harness's own functions, next to its published per-URL results.
//   git clone https://github.com/WebCrawlerAPI/scraping-benchmark <dir> && (cd <dir> && npm install)
//   node benchmarks/public_score.mjs <dir> <run folder>
import { readFileSync, readdirSync, writeFileSync } from "node:fs";
import { gunzipSync } from "node:zlib";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [harness, run] = process.argv.slice(2).map((p) => resolve(p));
const { loadRows, scoreRow } = await import(pathToFileURL(join(harness, "benchmark.mjs")));
const rows = new Map(loadRows(readFileSync(join(harness, "dataset-1-0-0.csv"), "utf8")).map((r) => [String(r.id), r]));

// their runs. A URL that any tool got a 404 for is dead and leaves every tool's numbers (export-site-data.mjs)
const published = new Map();
for (const dir of readdirSync(join(harness, "results")).sort()) {
  const d = JSON.parse(readFileSync(join(harness, "results", dir, "results.json"), "utf8"));
  const name = dir.replace(/-\d{4}-.*/, "") + (d.opts.mainContentOnly ? " (main content only)" : "");
  published.set(name, d.results);      // the latest run of each setting
}
const dead = new Set();
const isNotFound = (r) => r.status === "scrape_error" && /status code:? 404|HTTP 404|origin-error:404/.test(r.error || "");
for (const rs of published.values()) for (const r of rs) if (isNotFound(r)) dead.add(String(r.id));
const counted = [...rows.values()].slice(0, 1000).filter((r) => !r.datasetError && !dead.has(String(r.id)));

const mine = (engine, field) => {
  const log = readFileSync(join(run, `${engine}.jsonl`), "utf8").split("\n").filter(Boolean).map(JSON.parse);
  return log.filter((x) => x.pass === 1).map((x) => {
    const page = JSON.parse(gunzipSync(readFileSync(join(run, "raw", engine, `${x.i}.json.gz`))).toString("utf8"));
    const md = page[field] || "";
    const row = rows.get(String(x.id));
    return md && !x.error
      ? { id: x.id, status: "ok", ...scoreRow(md, row), responseTimeMs: x.latency_ms, errorPage: x.status >= 400 }
      : { id: x.id, status: "scrape_error", responseTimeMs: x.latency_ms };
  });
};

const summary = (results) => {
  const by = new Map(results.map((r) => [String(r.id), r]));
  const all = counted.map((r) => by.get(String(r.id))).filter(Boolean);
  const ok = all.filter((r) => r.status === "ok");
  const avg = (k) => ok.reduce((a, r) => a + r[k], 0) / ok.length;
  const times = all.map((r) => r.responseTimeMs).sort((a, b) => a - b);
  // published runs carry no HTTP status, so this can only be told for runs made here
  const real = all.some((r) => "errorPage" in r) ? ok.filter((r) => r.covered && !r.errorPage).length / all.length : null;
  return { urls: all.length, real, success: ok.filter((r) => r.covered).length / all.length, recall: avg("recall"), f1: avg("f1"),
    noiseFree: ok.filter((r) => !r.lieFound).length / ok.length, errors: all.length - ok.length,
    median: times[Math.floor(times.length / 2)] / 1000, p95: times[Math.floor(times.length * 0.95)] / 1000 };
};

const table = [...published].map(([name, rs]) => [name, summary(rs)]);
for (const file of readdirSync(run).filter((f) => f.endsWith(".jsonl"))) {
  const engine = file.slice(0, -6);
  table.push([`${{ acs: "ACS", acs_full: "ACS, whole page" }[engine] || engine} (run here)`, summary(mine(engine, "markdown"))]);
}
table.sort((a, b) => b[1].success - a[1].success);
const pct = (x) => (100 * x).toFixed(1) + " %";
// say so when failed pages were run a second time (records carry first_try), with the score before that
const notes = readdirSync(run).filter((f) => f.endsWith(".jsonl")).map((f) => {
  const again = new Set(readFileSync(join(run, f), "utf8").split("\n").filter(Boolean).map(JSON.parse).filter((x) => x.first_try).map((x) => String(x.id)));
  if (!again.size) return "";
  const before = summary(mine(f.slice(0, -6), "markdown").map((r) => (again.has(String(r.id)) ? { ...r, status: "scrape_error" } : r)));
  return `\n${f.slice(0, -6)}: ${again.size} pages that failed were fetched a second time (longer timeout); without that success is ${pct(before.success)}. Their times include both tries.`;
}).join("");
const md = `# Firecrawl dataset, first 1,000 rows, published harness\n\n${counted.length} URLs counted. Other tools' rows are the harness's published runs (their cloud, their dates); only rows marked "run here" were run here. A page the server answered with 404 or 500 can still match a snippet in its menu and count as a success; the second success column leaves those out.\n\n` +
  "| Tool | URLs | Success | Success, error pages not counted | Recall | F1 | Noise-free | Errors | Median | p95 |\n|---|---|---|---|---|---|---|---|---|---|\n" +
  table.map(([n, s]) => `| ${n} | ${s.urls} | ${pct(s.success)} | ${s.real === null ? "not recorded" : pct(s.real)} | ${pct(s.recall)} | ${s.f1.toFixed(3)} | ${pct(s.noiseFree)} | ${s.errors} | ${s.median.toFixed(1)} s | ${s.p95.toFixed(1)} s |`).join("\n") + "\n" + notes + "\n";
writeFileSync(join(run, "public_report.md"), md);
console.log(md);
