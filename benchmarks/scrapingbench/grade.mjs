// Grade run.py's output with scrapingbench's own model-free check ("answer in response").
//   node --experimental-strip-types benchmarks/scrapingbench/grade.mjs <scraping-bench dir> <out.json>
import { readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [bench, file] = process.argv.slice(2).map((p) => resolve(p));
const { gradeRetrieval } = await import(pathToFileURL(join(bench, "measure/retrieval.ts")));
const tracks = {};
for (const { task, data, error, ms } of JSON.parse(readFileSync(file, "utf8"))) {
  // WEB_ONLY=1 drops the official-source lookups, to report what the search engines alone returned
  if (process.env.WEB_ONLY && data?.hits) data.hits = data.hits.filter((h) => !h.lookup);
  const g = gradeRetrieval(task, data ? [{ kind: "ok", data, ms }] : [{ kind: "error" }]);
  const t = (tracks[task.input.track] ??= { pass: 0, graded: 0, ms: [], failed: [] });
  t.ms.push(ms);
  if (g.kind !== "graded") continue;
  t.graded += 1;
  if (g.pass) t.pass += 1;
  else t.failed.push(`${task.id}${error ? " | " + error : ""}`);
}
for (const [name, t] of Object.entries(tracks)) {
  t.ms.sort((a, b) => a - b);
  console.log(`${name}: ${t.pass}/${t.graded}, median ${(t.ms[Math.floor(t.ms.length / 2)] / 1000).toFixed(1)} s`);
  for (const f of t.failed) console.log("  failed " + f);
}
