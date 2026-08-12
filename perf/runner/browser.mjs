// perf/runner/browser.mjs
//
// Playwright + system-Chrome runner for the markdown renderer performance
// harness (prompts/markdown.md §3-§10, §37). Drives perf/browser/perf-page.html
// (a bundle of the REAL app/webgui/lib/markdown.js) via page.evaluate().
//
// Usage:
//   node perf/runner/browser.mjs            # run benchmarks -> perf/latest.json
//   node perf/runner/browser.mjs --baseline # run and write perf/baseline/baseline.json
//   node perf/runner/browser.mjs --load     # also measure cold/warm page load (spawns webserver)
//
// Metrics: markdown_render_ms, stream_update_ms (p50/p95/p99/max), render_count,
// parse_amplification, long-task / LoAF counts, and per-fixture correctness hashes.
import { chromium } from "playwright";
import { createHash } from "node:crypto";
import { execFileSync, spawn } from "node:child_process";
import { existsSync, mkdirSync, readFileSync, readdirSync, statSync, writeFileSync } from "node:fs";
import { join, dirname, basename, extname } from "node:path";
import { fileURLToPath } from "node:url";
import { setTimeout as sleep } from "node:timers/promises";

const ROOT = join(dirname(fileURLToPath(import.meta.url)), "..", "..");
const PERF_DIR = join(ROOT, "perf");
const FIXTURES_DIR = join(PERF_DIR, "fixtures");
const STREAM_DIR = join(PERF_DIR, "stream");
const BUNDLE = join(PERF_DIR, "browser", "perf-bundle.js");
const ENTRY = join(PERF_DIR, "browser", "perf-entry.js");
const PAGE = join(PERF_DIR, "browser", "perf-page.html");
const LATEST = join(PERF_DIR, "latest.json");
const BASELINE = join(PERF_DIR, "baseline", "baseline.json");
const CHROME = process.env.PERF_CHROME || "/usr/bin/google-chrome";
const args = process.argv.slice(2);
const IS_BASELINE = args.includes("--baseline");
const WITH_LOAD = args.includes("--load");
const LINKIFY_TEST = args.includes("--linkify");
const BATCH_TEST = args.includes("--batch");
const CONV_TEST = args.includes("--conversation");

function sha256(text) {
  return createHash("sha256").update(text).digest("hex");
}

function readJson(path) {
  return JSON.parse(readFileSync(path, "utf-8"));
}

function bundleStale() {
  if (!existsSync(BUNDLE)) return true;
  // The perf bundle imports the production renderer; any of its source files
  // being newer than the bundle means it must be rebuilt.
  const deps = [
    ENTRY,
    join(ROOT, "app", "webgui", "lib", "markdown.js"),
    join(ROOT, "app", "webgui", "lib", "math-cache.js"),
  ];
  return deps.some((p) => statSync(p).mtimeMs > statSync(BUNDLE).mtimeMs);
}

async function ensureBundle() {
  if (!bundleStale()) return;
  console.log("[perf] rebuilding perf-bundle.js…");
  execFileSync("bash", [join(ROOT, "scripts", "build-perf.sh")], { stdio: "inherit" });
}

function launchConfig() {
  return {
    executablePath: CHROME,
    headless: true,
    args: ["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
  };
}

// ── correctness helpers ──────────────────────────────────────────────
function chunkByWords(text, size = 6) {
  const parts = text.split(/(?<=\s)/);
  const chunks = [];
  for (let i = 0; i < parts.length; i += size) {
    chunks.push({ chunk: parts.slice(i, i + size).join("") });
  }
  return chunks;
}

// ── load metrics (--load) ────────────────────────────────────────────
async function measureLoad(page, url) {
  await page.goto(url, { waitUntil: "load", timeout: 30000 });
  // wait for React to mount (adds a performance.mark("app-mounted"))
  await page.waitForFunction(() => performance.getEntriesByName("app-mounted").length > 0, null, { timeout: 15000 }).catch(() => {});
  const timing = await page.evaluate(() => {
    const nav = performance.getEntriesByType("navigation")[0] || {};
    const resources = performance.getEntriesByType("resource").map((r) => ({
      name: r.name,
      transferSize: r.transferSize,
      encodedBodySize: r.encodedBodySize,
      decodedBodySize: r.decodedBodySize,
      duration: r.duration,
    }));
    const firstUi = performance.getEntriesByName("app-mounted")[0];
    return {
      loadEventEnd: nav.loadEventEnd || 0,
      domContentLoaded: nav.domContentLoadedEventEnd || 0,
      first_ui_render_ms: firstUi ? firstUi.startTime : (nav.loadEventEnd || 0),
      resources,
    };
  });
  const js = timing.resources.find((r) => r.name.includes("app.js"));
  const katexCss = timing.resources.find((r) => r.name.includes("katex.css"));
  const fonts = timing.resources.filter((r) => r.name.includes("fonts.css") || /\.woff2?($|\?)/.test(r.name));
  return {
    initial_js_bytes: js ? (js.transferSize || js.encodedBodySize || 0) : null,
    initial_css_bytes: timing.resources.filter((r) => r.name.includes(".css")).reduce((a, r) => a + (r.transferSize || r.encodedBodySize || 0), 0),
    katex_css_bytes: katexCss ? (katexCss.transferSize || katexCss.encodedBodySize || 0) : null,
    katex_font_requests: fonts.length,
    initial_request_count: timing.resources.length,
    load_event_ms: timing.loadEventEnd || null,
    dom_content_loaded_ms: timing.domContentLoaded || null,
    first_ui_render_ms: timing.first_ui_render_ms || null,
  };
}

async function runLoadBenchmark() {
  const port = 8183 + Math.floor(Math.random() * 500);
  const url = `http://127.0.0.1:${port}/`;
  const proc = spawn("python3", ["-m", "app.webserver", "--port", String(port)], {
    cwd: ROOT,
    stdio: ["ignore", "pipe", "pipe"],
  });
  try {
    // wait for the server to become reachable
    let ready = false;
    for (let i = 0; i < 60; i++) {
      try {
        const res = await fetch(url + "health", { signal: AbortSignal.timeout(1000) });
        if (res.ok) { ready = true; break; }
      } catch (_e) { /* not up yet */ }
      await sleep(500);
    }
    if (!ready) {
      console.error("[perf] webserver did not become ready; skipping load benchmark");
      return { cold: null, warm: null, error: "server not ready" };
    }
    const cold = await chromium.launch(launchConfig());
    try {
      const coldPage = await cold.newPage();
      const coldResult = await measureLoad(coldPage, url);
      // warm: same context, second navigation hits the disk/http cache
      const warmResult = await measureLoad(coldPage, url);
      // a truly cold context for the third measurement would need a fresh profile;
      // treat second-navigation as "warm" per spec §8
      return { cold: coldResult, warm: warmResult, error: null };
    } finally {
      await cold.close();
    }
  } finally {
    proc.kill("SIGTERM");
  }
}

// §12 linkify on/off comparison. Returns rows + a keep/revert verdict based on
// whether disabling linkify improves links-heavy parse time by >15%.
async function runLinkifyTest(browser) {
  const fixtures = {
    "links-heavy": readFileSync(join(FIXTURES_DIR, "links-heavy.md"), "utf-8"),
    "markdown-medium": readFileSync(join(FIXTURES_DIR, "markdown-medium.md"), "utf-8"),
  };
  const measure = async (query) => {
    const page = await browser.newPage();
    await page.goto("file://" + PAGE + query, { waitUntil: "load" });
    const out = {};
    for (const [name, content] of Object.entries(fixtures)) {
      const r = await page.evaluate((src) => window.perfHarness.runSingle(src), content);
      out[name] = r.markdown_render_ms.p95;
    }
    await page.close();
    return out;
  };
  const on = await measure("");
  const off = await measure("?linkify=0");
  console.log("\n[linkify §12] links-heavy + markdown-medium single-pass p95:");
  for (const name of Object.keys(fixtures)) {
    const delta = ((off[name] - on[name]) / on[name]) * 100;
    console.log(`  ${name}: linkify=on ${on[name].toFixed(2)}ms  linkify=off ${off[name].toFixed(2)}ms  (${delta >= 0 ? "+" : ""}${delta.toFixed(1)}%)`);
  }
  const improvement = ((on["links-heavy"] - off["links-heavy"]) / on["links-heavy"]) * 100;
  const keep = improvement <= 15;
  const dir = improvement >= 0 ? "improves" : "hurts";
  console.log(`\n  Verdict: ${keep ? "KEEP linkify:true" : "DISABLE linkify"} (disabling ${dir} links-heavy parse by ${Math.abs(improvement).toFixed(1)}%, improvement threshold 15%)`);
  return { on, off, keep };
}

// §16 render-interval sweep: model the app.jsx batching at 0/16/32/50ms and
// report render_count + parse_amplification so the default interval is
// data-driven ("let the harness decide", not assumed).
async function runBatchTest(browser) {
  const page = await browser.newPage();
  await page.goto("file://" + PAGE, { waitUntil: "load" });
  const streams = {};
  for (const f of readdirSync(STREAM_DIR).filter((x) => x.endsWith(".json"))) {
    streams[basename(f, ".json")] = readJson(join(STREAM_DIR, f));
  }
  const intervals = [0, 16, 32, 50];
  console.log("\n[stream batching §16] render_count / parse_amplification by interval (per workload):");
  console.log("  interval | " + Object.keys(streams).map((s) => s.padEnd(30)).join(" | "));
  const results = {};
  for (const iv of intervals) {
    const cells = [];
    results[iv] = {};
    for (const [name, chunks] of Object.entries(streams)) {
      const r = await page.evaluate(([c, iv2]) => window.perfHarness.runStream(c, { renderIntervalMs: iv2 }), [chunks, iv]);
      results[iv][name] = r;
      cells.push(`rc=${r.render_count} amp=${r.parse_amplification.toFixed(1)}x p95=${r.stream_update_ms.p95.toFixed(2)}ms`.padEnd(30));
    }
    console.log(`  ${String(iv).padStart(8)} | ` + cells.join(" | "));
  }
  // Recommendation: smallest interval that cuts render_count by >=50% on the
  // burst workload (the CPU-heavy case; token-paced streams coalesce less).
  const base = results[0].burst.render_count;
  let pick = intervals[intervals.length - 1];
  for (const iv of [16, 32, 50]) {
    if (results[iv].burst.render_count <= base / 2) { pick = iv; break; }
  }
  console.log(`\n  Default STREAM_RENDER_INTERVAL_MS => ${pick}ms (burst render_count ${base} -> ${results[pick].burst.render_count}, amplification ${results[0].burst.parse_amplification.toFixed(1)}x -> ${results[pick].burst.parse_amplification.toFixed(1)}x)`);
  return { results, pick };
}

// §32 Phase-6 gate: does a 100+ message conversation drop frames when
// scrolling? Verdict on scroll p95 frame duration (budget 16ms).
async function runConversationTest(browser) {
  const page = await browser.newPage();
  await page.goto("file://" + PAGE, { waitUntil: "load" });
  const messages = readJson(join(FIXTURES_DIR, "conversation.json")).messages;
  console.log("\n[conversation §32] long-conversation DOM scroll benchmark:");
  console.log("  budget: scroll frame p95 < 16ms (60fps), long task ≈ 0\n");
  const results = [];
  for (const repeat of [1, 2, 4]) {
    const r = await page.evaluate(([m, rep]) => window.perfHarness.runConversation(m, { repeat: rep }), [messages, repeat]);
    results.push(r);
    console.log(
      `  ${String(r.message_count).padStart(4)} msgs | render ${String(r.render_ms).padStart(5)}ms mount ${String(r.mount_ms).padStart(5)}ms ` +
      `| scroll p50 ${r.scroll_frame_ms.p50.toFixed(2)}ms p95 ${r.scroll_frame_ms.p95.toFixed(2)}ms ` +
      `p99 ${r.scroll_frame_ms.p99.toFixed(2)}ms max ${r.scroll_frame_ms.max.toFixed(2)}ms ` +
      `| init longtask ${r.init_long_task_count} (max ${r.init_max_long_task_ms.toFixed(0)}ms) ` +
      `| scroll longtask ${r.scroll_long_task_count} ` +
      `| DOM nodes ${r.dom_node_count}`,
    );
  }
  // §32 gate: virtualization is warranted only when frame health DEGRADES with
  // conversation size. A single fixed initial-layout long task at every size
  // (240..960) is a one-time cost, not a scaling bottleneck.
  const worst = results.reduce((a, b) => (b.scroll_p95 > a.scroll_p95 ? b : a));
  const largest = results[results.length - 1];
  const framesOk = worst.scroll_p95 < 16;
  const noScaling = largest.scroll_p95 <= worst.scroll_p95 * 1.5;
  const tasksFlat = largest.scroll_long_task_count <= results[0].scroll_long_task_count + 1;
  const verdict = framesOk && noScaling && tasksFlat ? "KEEP" : "CONSIDER";
  console.log(
    `\n  Verdict: ${verdict} — scroll p95 ${worst.scroll_p95.toFixed(2)}ms (${framesOk ? "<16ms" : "drops frames"}), ` +
    `scaling ${noScaling ? "flat" : "worse with size"} (${results[0].scroll_p95.toFixed(2)} -> ${largest.scroll_p95.toFixed(2)}ms), ` +
    `scroll long tasks ${results[0].scroll_long_task_count} -> ${largest.scroll_long_task_count} (${tasksFlat ? "fixed/one-time" : "growing"})`,
  );
  return { results, verdict };
}

// ── main ─────────────────────────────────────────────────────────────
async function main() {
  await ensureBundle();

  if (LINKIFY_TEST) {
    const browser = await chromium.launch(launchConfig());
    await runLinkifyTest(browser);
    await browser.close();
    return;
  }

  if (CONV_TEST) {
    const browser = await chromium.launch(launchConfig());
    await runConversationTest(browser);
    await browser.close();
    return;
  }

  if (BATCH_TEST) {
    const browser = await chromium.launch(launchConfig());
    await runBatchTest(browser);
    await browser.close();
    return;
  }

  const browser = await chromium.launch(launchConfig());
  const page = await browser.newPage();
  await page.goto("file://" + PAGE, { waitUntil: "load" });
  const harnessReady = await page.evaluate(() => typeof window.perfHarness === "object");
  if (!harnessReady) {
    console.error("[perf] perfHarness not present on perf-page.html — bundle broken?");
    await browser.close();
    process.exit(1);
  }

  const fixtures = readdirSync(FIXTURES_DIR)
    .filter((f) => f.endsWith(".md"))
    .sort()
    .map((f) => ({ name: basename(f, ".md"), content: readFileSync(join(FIXTURES_DIR, f), "utf-8") }));

  const result = {
    generated_at: new Date().toISOString(),
    git_commit: execFileSync("git", ["rev-parse", "--short", "HEAD"], { cwd: ROOT }).toString().trim(),
    environment: {
      node: process.version,
      chrome: CHROME,
      playwright: "installed",
    },
    fixtures: {},
    streams: {},
  };

  // 1. single-pass + correctness for each markdown fixture
  for (const fix of fixtures) {
    const single = await page.evaluate((src) => window.perfHarness.runSingle(src), fix.content);
    const html = await page.evaluate((src) => window.perfHarness.render(src), fix.content);
    const entry = {
      single,
      correctness: { final_html_sha256: sha256(html) },
    };
    // streaming correctness: malformed states must not throw, final == snapshot
    if (fix.name === "malformed-stream") {
      const steps = await page.evaluate((chunks) => window.perfHarness.renderStreamSteps(chunks), chunkByWords(fix.content));
      entry.correctness.streaming_steps_pass = true;
      entry.correctness.streaming_step_count = steps.steps.length;
      entry.correctness.streaming_final_matches = sha256(steps.final) === entry.correctness.final_html_sha256;
    }
    result.fixtures[fix.name] = entry;
    console.log(`  · ${fix.name}: single p50=${single.markdown_render_ms.p50.toFixed(2)}ms p95=${single.markdown_render_ms.p95.toFixed(2)}ms`);
  }

  // 2. stream workloads
  const streamFiles = readdirSync(STREAM_DIR).filter((f) => f.endsWith(".json")).sort();
  for (const f of streamFiles) {
    const chunks = readJson(join(STREAM_DIR, f));
    const s = await page.evaluate((c) => window.perfHarness.runStream(c), chunks);
    result.streams[basename(f, ".json")] = s;
    console.log(`  · stream ${basename(f, ".json")}: p95=${s.stream_update_ms.p95.toFixed(2)}ms render_count=${s.render_count} amplification=${s.parse_amplification.toFixed(1)}x`);
  }

  await browser.close();

  // 3. optional load benchmark
  if (WITH_LOAD) {
    console.log("[perf] measuring cold/warm page load…");
    result.load = await runLoadBenchmark();
  }

  const outPath = IS_BASELINE ? BASELINE : LATEST;
  mkdirSync(dirname(outPath), { recursive: true });
  writeFileSync(outPath, JSON.stringify(result, null, 2));
  console.log(`[perf] wrote ${outPath}`);
}

main().catch((err) => {
  console.error("[perf] failed:", err);
  process.exit(1);
});
