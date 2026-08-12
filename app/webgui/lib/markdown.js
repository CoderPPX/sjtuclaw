import MarkdownIt from "markdown-it";
import hljs from "highlight.js/lib/core";
import {
  createKatexCache,
  installMathRendererWrappers,
  neutralizeIncompleteMath,
  scanMath,
} from "./math-cache.js";
import javascript from "highlight.js/lib/languages/javascript";
import typescript from "highlight.js/lib/languages/typescript";
import python from "highlight.js/lib/languages/python";
import bash from "highlight.js/lib/languages/bash";
import json from "highlight.js/lib/languages/json";
import xml from "highlight.js/lib/languages/xml";
import css from "highlight.js/lib/languages/css";
import markdownLanguage from "highlight.js/lib/languages/markdown";
import sql from "highlight.js/lib/languages/sql";
import cpp from "highlight.js/lib/languages/cpp";

[
  ["javascript", javascript], ["typescript", typescript], ["python", python],
  ["bash", bash], ["json", json], ["xml", xml], ["css", css],
  ["markdown", markdownLanguage], ["sql", sql], ["cpp", cpp],
].forEach(([name, language]) => hljs.registerLanguage(name, language));

function highlightCode(sourceValue, languageValue) {
  const source = String(sourceValue || "");
  const requestedLanguage = String(languageValue || "").trim().split(/[\s,]+/)[0].toLowerCase();
  const hasLanguage = requestedLanguage && hljs.getLanguage(requestedLanguage);
  let highlighted = markdown.utils.escapeHtml(source);
  if (hasLanguage) {
    highlighted = hljs.highlight(source, { language: requestedLanguage, ignoreIllegals: true }).value;
  } else if (!requestedLanguage && source.length <= 20000) {
    highlighted = hljs.highlightAuto(source).value;
  }
  const safeLanguage = markdown.utils.escapeHtml(requestedLanguage);
  const languageClass = hasLanguage ? ` language-${safeLanguage}` : "";
  const languageAttr = hasLanguage ? ` data-language="${safeLanguage}"` : "";
  return `<pre class="code-block"${languageAttr}><code class="hljs${languageClass}">${highlighted}</code></pre>`;
}

// Markdown and every supported math delimiter are parsed by maintained
// libraries. Raw HTML stays disabled, so model output cannot inject executable
// markup; markdown-it also rejects unsafe link schemes by default.
//
// The KaTeX plugin is deliberately NOT applied here: KaTeX (JS ~270KB + CSS with
// embedded fonts) is split into app/webgui/katex-chunk.js and installed lazily
// the first time math content is detected (see installMathPlugin below), so
// no-math users never fetch it. Until it loads, math delimiters render as
// literal text; the next streaming flush or the whenMathReady re-render shows
// the real math.
// Optional benchmark override read once at module load: the perf harness sets
// window.__MD_BENCH__.linkify before the bundle executes to measure §12 rule
// trimming. Defaults to production behavior (linkify on).
const benchOptions =
  typeof window !== "undefined" && window.__MD_BENCH__ && typeof window.__MD_BENCH__.linkify === "boolean"
    ? { linkify: window.__MD_BENCH__.linkify }
    : {};
const markdown = new MarkdownIt({
  html: false,
  breaks: true,
  linkify: true,
  highlight: highlightCode,
  ...benchOptions,
});

const ASSISTANT_CACHE_LIMIT = 160;
const PREVIEW_CACHE_LIMIT = 24;
const MAX_ASSISTANT_SOURCE = 600_000;
const MAX_PREVIEW_SOURCE = 250_000;
const assistantCache = new Map();
const previewCache = new Map();

function boundedSource(content, max) {
  const source = String(content || "");
  return source.length > max ? source.slice(0, max) + "\n\n[内容过长，已截断显示]" : source;
}

function renderWithCache(source, cache, limit) {
  if (cache.has(source)) {
    if (perfHooks.onCacheHit) perfHooks.onCacheHit();
    return cache.get(source);
  }
  const start = performance.now();
  const html = markdown.render(source);
  const ms = performance.now() - start;
  if (perfHooks.onMarkdownRender) perfHooks.onMarkdownRender(source.length, ms, "cache-miss");
  cache.set(source, html);
  if (cache.size > limit) cache.delete(cache.keys().next().value);
  return html;
}

export function renderAssistantMarkdown(content, { streaming = false } = {}) {
  const source = boundedSource(content, MAX_ASSISTANT_SOURCE);
  const scan = scanMath(source);
  if (scan.incompleteBlock) {
    // Never feed an unclosed $$...$$ to KaTeX (spec §19.1): neutralize the
    // opening delimiter so the raw latex renders as text this frame. Not
    // cached, so the next flush (once the block closes) renders real math.
    return renderNeutralized(source, scan);
  }
  if (!mathReady && scan.hasMath) {
    // Math present but the chunk is not loaded yet: kick off the fetch and
    // render the literals this frame. Never cached, so the whenMathReady
    // re-render (or the next streaming flush) shows real math.
    void activateMathPlugin();
    const start = performance.now();
    const html = markdown.render(source);
    const ms = performance.now() - start;
    if (perfHooks.onMarkdownRender) perfHooks.onMarkdownRender(source.length, ms, "cache-miss");
    return html;
  }
  if (streaming) {
    const start = performance.now();
    const html = markdown.render(source);
    const ms = performance.now() - start;
    if (perfHooks.onMarkdownRender) perfHooks.onMarkdownRender(source.length, ms, "stream");
    return html;
  }
  return renderWithCache(source, assistantCache, ASSISTANT_CACHE_LIMIT);
}

export function renderPreviewMarkdown(content) {
  const source = boundedSource(content, MAX_PREVIEW_SOURCE);
  const scan = scanMath(source);
  if (scan.incompleteBlock) return renderNeutralized(source, scan);
  if (!mathReady && scan.hasMath) {
    void activateMathPlugin();
    return markdown.render(source);
  }
  return renderWithCache(source, previewCache, PREVIEW_CACHE_LIMIT);
}

export function clearMarkdownCaches() {
  assistantCache.clear();
  previewCache.clear();
  if (katexCache) katexCache.clear();
}

// ── Lazy KaTeX activation (Phase 1) + cache (Phase 3) ───────────────
let mathReady = false;
let katexCssInjected = false;
let katexCache = null; // created on first activation by installMathPlugin
const mathReadyCallbacks = [];

function assetVersion() {
  // Server.py stamps /static assets with ?v=... cache-busters. Reuse the
  // version on the app.js script tag for the lazily-injected katex assets so
  // they stay cache-consistent with the HTML-served ones.
  const script = typeof document === "undefined" ? null : document.querySelector('script[src*="app.js"]');
  if (script) {
    const m = /[?&]v=([^&]+)/.exec(script.src);
    if (m) return m[1];
  }
  return "";
}

function katexChunkUrl() {
  return "/static/katex-chunk.js?v=" + assetVersion();
}

function katexCssUrl() {
  return "/static/katex.css?v=" + assetVersion();
}

function injectKatexCss() {
  if (katexCssInjected || typeof document === "undefined") return;
  katexCssInjected = true;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = katexCssUrl();
  document.head.appendChild(link);
}

function installMathPlugin(mod) {
  if (mathReady) return;
  // @mdit/plugin-katex hooks markdown-it's token pipeline directly (no DOM
  // auto-render). Keep semantic MathML while providing KaTeX's HTML fallback
  // for Qt WebEngine and other browsers without complete MathML support.
  markdown.use(mod.markdownItKatex, {
    delimiters: "all",
    throwOnError: false,
    output: "htmlAndMathml",
  });
  // Phase 3: wrap the plugin's renderer rules with a bounded LRU cache
  // (spec §21) and per-call hooks. Installed AFTER .use() so it wraps the
  // plugin's own math_block/math_inline rules.
  katexCache = createKatexCache();
  installMathRendererWrappers(markdown, perfHooks, katexCache);
  mathReady = true;
  if (perfHooks.onMathReady) perfHooks.onMathReady();
  for (const callback of mathReadyCallbacks) callback();
}

/**
 * Register a callback that fires once KaTeX is active (immediately if it
 * already is). Used by the WebGUI to re-render completed math messages.
 * @param {() => void} callback
 */
export function whenMathReady(callback) {
  if (mathReady) callback();
  else mathReadyCallbacks.push(callback);
}

/**
 * Lazily fetch and install the KaTeX plugin chunk (browser path). The chunk
 * URL is derived at runtime so esbuild leaves the dynamic import in place.
 * @returns {Promise<void>}
 */
export function activateMathPlugin() {
  if (mathReady) return Promise.resolve();
  injectKatexCss();
  return import(katexChunkUrl()).then(installMathPlugin);
}

/**
 * Install the KaTeX plugin from an already-imported module. Node/test path:
 * the browser chunk URL cannot resolve outside the bundle, so tests and the
 * perf harness pass the real @mdit/plugin-katex module directly.
 * @param {{ markdownItKatex: object }} mod
 */
export function activateMathWithModule(mod) {
  injectKatexCss();
  installMathPlugin(mod);
}

// Math detection delegates to math-cache.js's fence-aware state machine
// (Phase 3 §19.1): scanMath is conservative — false positives only trigger an
// unnecessary chunk fetch / neutralization, never incorrect math output.

/**
 * Render a source whose UNCLOSED block math ($$...$$ at EOF) is neutralized so
 * KaTeX is never called on it (no parse-error fallback per flush, §19.1).
 * @returns {string}
 */
function renderNeutralized(source, scan) {
  if (perfHooks.onIncompleteMath) perfHooks.onIncompleteMath(source);
  const start = performance.now();
  const html = markdown.render(neutralizeIncompleteMath(source, scan.blockOpenIdx));
  const ms = performance.now() - start;
  if (perfHooks.onMarkdownRender) perfHooks.onMarkdownRender(source.length, ms, "cache-miss");
  return html;
}

// ── Performance instrumentation ─────────────────────────────────────
// Null-by-default hooks let the perf harness (perf/browser/perf-entry.js)
// measure render counts, parse amplification and KaTeX behavior without any
// production cost: each call site is a single truthy check.
/**
 * Perf hooks object. Callbacks default to null (no-op in production).
 * @typedef {object} PerfHooks
 * @property {((sourceLen: number, ms: number, mode: "stream"|"cache-miss") => void)|null} onMarkdownRender
 * @property {(() => void)|null} onCacheHit
 * @property {((latex: string, ms: number, displayMode: boolean) => void)|null} onKatex
 * @property {((latex: string) => void)|null} onIncompleteMath
 * @property {(() => void)|null} onMathReady
 * @property {(() => void)|null} onMathCacheHit
 * @property {(() => void)|null} onMathCacheMiss
 */
export const perfHooks = {
  onMarkdownRender: null,
  onCacheHit: null,
  onKatex: null,
  onIncompleteMath: null,
  onMathReady: null,
  onMathCacheHit: null,
  onMathCacheMiss: null,
};

/**
 * Install perf callbacks (overwrites only the provided keys).
 * @param {Partial<PerfHooks>} hooks
 */
export function setPerfHooks(hooks) {
  Object.assign(perfHooks, hooks);
}
