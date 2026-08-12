// perf/runner/report.mjs
//
// Print the §35 performance dashboard: Before (baseline) / After (latest)
// columns for the headline metrics. Reads perf/baseline/baseline.json and
// perf/latest.json.
import { existsSync, readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const BASELINE = join(ROOT, "perf", "baseline", "baseline.json");
const LATEST = join(ROOT, "perf", "latest.json");

const fmt = (v) => (v === null || v === undefined ? "—" : v);
const fmtMs = (v) => (v === null || v === undefined ? "—" : `${Number(v).toFixed(1)}ms`);
const fmtBytes = (v) => (v === null || v === undefined ? "—" : `${Math.round(v / 1024)} KB`);

function agg(streams, key) {
  const vals = Object.values(streams || {}).map((s) => s.stream_update_ms?.[key]).filter((v) => typeof v === "number");
  return vals.length ? Math.max(...vals) : null;
}

function main() {
  const hasBase = existsSync(BASELINE);
  const hasLatest = existsSync(LATEST);
  if (!hasLatest) {
    console.error("perf/latest.json missing — run `npm run perf` first");
    process.exit(1);
  }
  const base = hasBase ? JSON.parse(readFileSync(BASELINE, "utf-8")) : null;
  const latest = JSON.parse(readFileSync(LATEST, "utf-8"));

  const bLoad = base?.load?.cold || null;
  const lLoad = latest.load?.cold || null;
  const bStreamP50 = base ? agg(base.streams, "p50") : null;
  const lStreamP50 = agg(latest.streams, "p50");
  const bStreamP95 = base ? agg(base.streams, "p95") : null;
  const lStreamP95 = agg(latest.streams, "p95");
  const bStreamP99 = base ? agg(base.streams, "p99") : null;
  const lStreamP99 = agg(latest.streams, "p99");
  const bAmp = base ? Math.max(...Object.values(base.streams || {}).map((s) => s.parse_amplification)) : null;
  const lAmp = Math.max(...Object.values(latest.streams || {}).map((s) => s.parse_amplification));
  const bRender = base ? Math.max(...Object.values(base.streams || {}).map((s) => s.render_count)) : null;
  const lRender = Math.max(...Object.values(latest.streams || {}).map((s) => s.render_count));
  const bMathP95 = base ? base.fixtures?.["math-heavy"]?.single?.markdown_render_ms?.p95 : null;
  const lMathP95 = latest.fixtures?.["math-heavy"]?.single?.markdown_render_ms?.p95 ?? null;

  const line = (label, before, after) =>
    `  ${label.padEnd(24)} ${String(before).padEnd(16)} → ${after}`;

  console.log("Renderer Performance");
  console.log("────────────────────────────────────────────");
  console.log("");
  console.log("Bundle");
  console.log(line("Initial JS", bLoad ? fmtBytes(bLoad.initial_js_bytes) : "—", fmtBytes(lLoad?.initial_js_bytes)));
  console.log(line("Initial CSS", bLoad ? fmtBytes(bLoad.initial_css_bytes) : "—", fmtBytes(lLoad?.initial_css_bytes)));
  console.log(line("KaTeX CSS", bLoad ? fmtBytes(bLoad.katex_css_bytes) : "—", fmtBytes(lLoad?.katex_css_bytes)));
  console.log(line("KaTeX font requests", bLoad ? String(bLoad.katex_font_requests) : "—", String(lLoad?.katex_font_requests ?? "—")));
  console.log(line("First UI render", bLoad ? fmtMs(bLoad.first_ui_render_ms) : "—", fmtMs(lLoad?.first_ui_render_ms)));
  console.log("");
  console.log("Streaming");
  console.log(line("Render count (max)", bRender === null ? "—" : String(bRender), String(lRender)));
  console.log(line("Parse amplification (max)", bAmp === null ? "—" : `${bAmp.toFixed(1)}x`, `${lAmp.toFixed(1)}x`));
  console.log("");
  console.log("Latency");
  console.log(line("Update p50", bStreamP50 === null ? "—" : fmtMs(bStreamP50), fmtMs(lStreamP50)));
  console.log(line("Update p95", bStreamP95 === null ? "—" : fmtMs(bStreamP95), fmtMs(lStreamP95)));
  console.log(line("Update p99", bStreamP99 === null ? "—" : fmtMs(bStreamP99), fmtMs(lStreamP99)));
  console.log("");
  console.log("Markdown");
  console.log(line("Math-heavy p95", bMathP95 === null ? "—" : fmtMs(bMathP95), fmtMs(lMathP95)));
  // KaTeX (§22): warm-cache streaming behavior — repeated formulas hit the LRU
  const aggKatex = (key) => {
    const vals = Object.values(latest.streams || {}).map((s) => s[key]).filter((v) => typeof v === "number");
    return vals.length ? Math.max(...vals) : null;
  };
  console.log("");
  console.log("KaTeX");
  console.log(line("Cache hit rate (stream)", "—", `${Math.round((aggKatex("math_cache_hit_rate") ?? 0) * 100)}%`));
  console.log(line("Incomplete math renders", "—", String(aggKatex("incomplete_math_render_count") ?? 0)));
  console.log(line("Katex p95 (stream)", "—", fmtMs(aggKatex("katex_p95"))));
  console.log("");
  console.log("Main Thread");
  const lLong = Math.max(...Object.values(latest.streams || {}).map((s) => s.long_task_count), 0);
  const bLong = base ? Math.max(...Object.values(base.streams || {}).map((s) => s.long_task_count), 0) : null;
  console.log(line("Long tasks (max)", bLong === null ? "—" : String(bLong), String(lLong)));
  console.log("");
  console.log("Correctness");
  const lPass = Object.values(latest.fixtures || {}).every((f) => f.correctness?.final_html_sha256);
  const lMal = latest.fixtures?.["malformed-stream"]?.correctness?.streaming_steps_pass;
  console.log(`  Final snapshots           ${lPass ? "PASS" : "FAIL"} (sha256 of ${Object.keys(latest.fixtures || {}).length} fixtures)`);
  console.log(`  Streaming fixtures        ${lMal ? "PASS" : "—"}`);
  console.log("");
  console.log(`baseline: ${base ? base.generated_at : "(none)"}  latest: ${latest.generated_at}`);
}

main();
