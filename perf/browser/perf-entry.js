// perf/browser/perf-entry.js
//
// esbuild entry for the renderer performance harness. Bundles the REAL
// app/webgui/lib/markdown.js (so benchmarks measure production code) and
// exposes window.perfHarness for the Playwright runner to drive via
// page.evaluate().
//
// Metrics follow prompts/markdown.md §6-§9: markdown_render_ms,
// stream_update_ms (p50/p95/p99/max), render_count, parse_amplification,
// long-task / long-animation-frame counts, and per-fixture correctness HTML.
import { katex as markdownItKatex } from "@mdit/plugin-katex";
import {
  renderAssistantMarkdown,
  setPerfHooks,
  clearMarkdownCaches,
  activateMathWithModule,
} from "../../app/webgui/lib/markdown.js";

// KaTeX is a lazily-loaded chunk in the browser app (Phase 1); the perf bundle
// is dev-only so we activate the real plugin module directly to measure full
// math rendering.
activateMathWithModule({ markdownItKatex });

const WARMUP = 5;
const MEASURE = 30;

// ── counters fed by markdown.js perfHooks ─────────────────────────────
const counters = {
  renderCount: 0,
  parsedChars: 0,
  cacheHits: 0,
  katexCalls: 0,
  katexMs: 0,
  incompleteMath: 0,
  mathCacheHits: 0,
  mathCacheMisses: 0,
  katexTimes: [],
};

function resetCounters() {
  counters.renderCount = 0;
  counters.parsedChars = 0;
  counters.cacheHits = 0;
  counters.katexCalls = 0;
  counters.katexMs = 0;
  counters.incompleteMath = 0;
  counters.mathCacheHits = 0;
  counters.mathCacheMisses = 0;
  counters.katexTimes = [];
}

setPerfHooks({
  onMarkdownRender(sourceLen, _ms, _mode) {
    counters.renderCount += 1;
    counters.parsedChars += sourceLen;
  },
  onCacheHit() {
    counters.cacheHits += 1;
  },
  onKatex(_latex, ms, _displayMode) {
    counters.katexCalls += 1;
    counters.katexMs += ms;
    counters.katexTimes.push(ms);
  },
  onIncompleteMath() {
    counters.incompleteMath += 1;
  },
  onMathCacheHit() {
    counters.mathCacheHits += 1;
  },
  onMathCacheMiss() {
    counters.mathCacheMisses += 1;
  },
});

// ── observers for main-thread blocking ────────────────────────────────
function createObservers() {
  const state = { longTasks: [], longFrames: [], observers: [] };
  try {
    const obs = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) state.longTasks.push(entry.duration);
    });
    obs.observe({ type: "longtask", buffered: false });
    state.observers.push(obs);
  } catch (_e) { /* longtask unsupported */ }
  try {
    const obs = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) state.longFrames.push(entry.duration);
    });
    obs.observe({ type: "long-animation-frame", buffered: false });
    state.observers.push(obs);
  } catch (_e) { /* LoAF unsupported */ }
  return state;
}

function teardownObservers(state) {
  for (const obs of state.observers) {
    try { obs.disconnect(); } catch (_e) { /* ignore */ }
  }
}

// ── statistics ────────────────────────────────────────────────────────
function percentile(sorted, p) {
  if (!sorted.length) return 0;
  const idx = Math.min(sorted.length - 1, Math.max(0, Math.round((p / 100) * (sorted.length - 1))));
  return sorted[idx];
}

function summarize(samples) {
  const sorted = [...samples].sort((a, b) => a - b);
  const sum = sorted.reduce((a, b) => a + b, 0);
  return {
    count: sorted.length,
    mean: sorted.length ? sum / sorted.length : 0,
    p50: percentile(sorted, 50),
    p95: percentile(sorted, 95),
    p99: percentile(sorted, 99),
    max: sorted.length ? sorted[sorted.length - 1] : 0,
  };
}

function roundAvg(arr) {
  if (!arr.length) return 0;
  return Math.round(arr.reduce((a, b) => a + b, 0) / arr.length);
}

// ── public harness API ────────────────────────────────────────────────
const perfHarness = {
  version: 1,

  /** Reset both markdown caches so iterations start cold. */
  reset() {
    clearMarkdownCaches();
    resetCounters();
  },

  /**
   * Single-pass render benchmark: warmup × WARMUP then measure × MEASURE of
   * renderAssistantMarkdown(source) (non-streaming, cached path).
   * @param {string} source markdown source to render
   * @returns {object} metrics JSON
   */
  runSingle(source) {
    const state = createObservers();
    const times = [];
    for (let i = 0; i < WARMUP + MEASURE; i++) {
      // Clear caches before every iteration so each sample measures the raw
      // markdown render cost (spec §6.1) rather than a cache hit (~0ms).
      clearMarkdownCaches();
      resetCounters();
      const t0 = performance.now();
      renderAssistantMarkdown(source);
      times.push(performance.now() - t0);
    }
    const longTasks = state.longTasks;
    const longFrames = state.longFrames;
    teardownObservers(state);
    return {
      fixture: undefined, // filled by runner
      markdown_render_ms: summarize(times.slice(WARMUP)),
      input_chars: source.length,
      long_task_count: longTasks.length,
      max_long_task_ms: longTasks.length ? Math.max(...longTasks) : 0,
      long_animation_frame_count: longFrames.length,
      max_frame_duration_ms: longFrames.length ? Math.max(...longFrames) : 0,
    };
  },

  /**
   * Streaming render benchmark: replay the chunk array, accumulating a buffer
   * and calling renderAssistantMarkdown(buffer, {streaming:true}) per scheduled
   * render (mirrors app.jsx's RAF+interval batching). warmup × WARMUP then
   * measure × MEASURE of the whole replay.
   *
   * With renderIntervalMs = 0 every chunk renders (the worst-case no-batching
   * baseline); with a positive interval renders are coalesced at most once per
   * interval of the simulated clock (spec §16 "let the harness decide").
   * @param {Array<{chunk: string, delayMs?: number}>} chunks
   * @param {{renderIntervalMs?: number}} [opts]
   * @returns {object} metrics JSON incl. parse_amplification
   */
  runStream(chunks, { renderIntervalMs = 0 } = {}) {
    const state = createObservers();
    const inputChars = chunks.reduce((sum, c) => sum + String(c.chunk).length, 0);
    const iterations = [];
    for (let i = 0; i < WARMUP + MEASURE; i++) {
      resetCounters();
      const stepTimes = [];
      let buffer = "";
      let clock = 0;
      let lastRenderAt = -Infinity;
      for (const { chunk, delayMs = 0 } of chunks) {
        clock += delayMs;
        buffer += chunk;
        if (clock - lastRenderAt >= renderIntervalMs) {
          const t0 = performance.now();
          renderAssistantMarkdown(buffer, { streaming: true });
          stepTimes.push(performance.now() - t0);
          lastRenderAt = clock;
        }
      }
      // terminal flush (mirrors app.jsx's done/finally immediate flush)
      if (lastRenderAt !== clock) {
        const t0 = performance.now();
        renderAssistantMarkdown(buffer, { streaming: true });
        stepTimes.push(performance.now() - t0);
      }
      iterations.push({
        stepTimes,
        renderCount: counters.renderCount,
        parsedChars: counters.parsedChars,
        cacheHits: counters.cacheHits,
        katexCalls: counters.katexCalls,
        incompleteMath: counters.incompleteMath,
        mathCacheHits: counters.mathCacheHits,
        mathCacheMisses: counters.mathCacheMisses,
        katexTimes: counters.katexTimes,
      });
    }
    const longTasks = state.longTasks;
    const longFrames = state.longFrames;
    teardownObservers(state);
    const measured = iterations.slice(WARMUP);
    const allStepTimes = measured.flatMap((it) => it.stepTimes);
    const renderCounts = measured.map((it) => it.renderCount);
    const parsedChars = measured.map((it) => it.parsedChars);
    return {
      fixture: undefined,
      stream_update_ms: summarize(allStepTimes),
      render_count: roundAvg(renderCounts),
      parsed_chars: roundAvg(parsedChars),
      input_chars: inputChars,
      parse_amplification: inputChars ? roundAvg(parsedChars) / inputChars : 0,
      math_render_count: roundAvg(measured.map((it) => it.katexCalls)),
      incomplete_math_render_count: roundAvg(measured.map((it) => it.incompleteMath)),
      math_cache_hit_rate: roundAvg(measured.map((it) =>
        it.mathCacheHits + it.mathCacheMisses ? it.mathCacheHits / (it.mathCacheHits + it.mathCacheMisses) : 0)),
      katex_total_ms: roundAvg(measured.map((it) => it.katexTimes.reduce((a, b) => a + b, 0))),
      katex_p95: summarize(measured.flatMap((it) => it.katexTimes)).p95,
      long_task_count: longTasks.length,
      max_long_task_ms: longTasks.length ? Math.max(...longTasks) : 0,
      long_animation_frame_count: longFrames.length,
      max_frame_duration_ms: longFrames.length ? Math.max(...longFrames) : 0,
    };
  },

  /** Render a single source to HTML (for correctness snapshots). */
  render(source) {
    return renderAssistantMarkdown(source);
  },

  /**
   * Long-conversation DOM benchmark (spec §32 Phase-6 gate): render every
   * message of the conversation fixture, mount the HTML into a scrollable
   * container, then scroll through it measuring rAF frame durations. If
   * scrolling a 100+ message conversation drops frames (p95 > 16ms), the
   * bottleneck has moved from the markdown parser to DOM/layout/paint and
   * conversation virtualization is warranted.
   * @param {Array<{role: string, content: string}>} messages
   * @param {{repeat?: number}} [opts]
   * @returns {Promise<object>} metrics JSON
   */
  async runConversation(messages, { repeat = 1 } = {}) {
    // Long tasks are attributed to two phases: (A) render+mount and (B) scroll.
    const stateA = createObservers(); // render + mount
    clearMarkdownCaches();
    // 1. render all message HTML (renderer cost, isolated from DOM)
    const t0 = performance.now();
    const allHtml = [];
    for (let r = 0; r < repeat; r++) {
      for (const m of messages) allHtml.push(renderAssistantMarkdown(m.content || ""));
    }
    const renderMs = performance.now() - t0;
    // 2. mount into a scrollable container (DOM cost)
    const root = document.createElement("div");
    root.style.cssText = "height:100vh;overflow-y:auto;";
    const t1 = performance.now();
    for (const h of allHtml) {
      const div = document.createElement("div");
      div.className = "conv-msg";
      div.innerHTML = h;
      root.appendChild(div);
    }
    document.body.appendChild(root);
    const mountMs = performance.now() - t1;
    teardownObservers(stateA);
    const stateB = createObservers(); // scroll only
    // 3. scroll through the whole conversation, measuring rAF frame durations
    const frameTimes = [];
    const total = root.scrollHeight;
    const steps = Math.max(20, Math.min(200, Math.round(total / 400)));
    const step = total / steps;
    let pos = 0;
    await new Promise((resolve) => {
      const next = () => {
        const f0 = performance.now();
        root.scrollTop = Math.min(root.scrollTop + step, root.scrollHeight);
        frameTimes.push(performance.now() - f0);
        pos += step;
        if (pos < total) requestAnimationFrame(next);
        else resolve();
      };
      requestAnimationFrame(next);
    });
    const scrollLongTasks = stateB.longTasks;
    teardownObservers(stateB);
    let heap = null;
    try {
      if (performance.memory) heap = performance.memory.usedJSHeapSize;
    } catch (_e) { /* non-Chrome */ }
    const nodeCount = root.children.length;
    root.remove();
    const frames = summarize(frameTimes);
    return {
      message_count: allHtml.length,
      render_ms: Number(renderMs.toFixed(1)),
      mount_ms: Number(mountMs.toFixed(1)),
      scroll_frame_ms: frames,
      scroll_p95: Number(frames.p95.toFixed(2)),
      init_long_task_count: stateA.longTasks.length,
      init_max_long_task_ms: stateA.longTasks.length ? Math.max(...stateA.longTasks) : 0,
      scroll_long_task_count: scrollLongTasks.length,
      dom_node_count: nodeCount,
      js_heap_bytes: heap,
    };
  },

  /**
   * Replay streaming and return the per-step HTML list plus the final render.
   * Used by the correctness harness: asserts no throw on intermediate states
   * and final == renderAssistantMarkdown(full).
   * @param {Array<{chunk: string}>} chunks
   * @returns {{steps: string[], final: string}}
   */
  renderStreamSteps(chunks) {
    const steps = [];
    let buffer = "";
    for (const { chunk } of chunks) {
      buffer += chunk;
      steps.push(renderAssistantMarkdown(buffer, { streaming: true }));
    }
    return { steps, final: renderAssistantMarkdown(buffer) };
  },
};

// @ts-ignore - window assignment for the browser
globalThis.perfHarness = perfHarness;
