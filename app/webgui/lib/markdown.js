import MarkdownIt from "markdown-it";
import { API } from "./api.js";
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
const markdown = new MarkdownIt({
  html: false,
  breaks: true,
  linkify: true,
  highlight: highlightCode,
});

// Links are ordinary web navigation, never executable/custom protocols.
// The desktop shell delegates user clicks to the OS browser. WebServer uses
// a new tab; in-app downloads and same-document anchors retain their behavior.
const renderLinkOpen = markdown.renderer.rules.link_open
  || ((tokens, index, options, env, renderer) => renderer.renderToken(tokens, index, options));
markdown.renderer.rules.link_open = (tokens, index, options, env, renderer) => {
  const token = tokens[index], href = token.attrGet("href") || "";
  if (/^[a-z][a-z0-9+.-]*:/i.test(href) && !/^https?:/i.test(href)) {
    token.tag = "span";
    token.attrs = null;
    let depth = 1;
    for (let next = index + 1; next < tokens.length; next++) {
      depth += tokens[next].nesting;
      if (!depth) { tokens[next].tag = "span"; break; }
    }
    return renderer.renderToken(tokens, index, options);
  }
  const file = /^\/(?:downloads|attachments)\/[^/?#]+(?:[?#]|$)/.test(href)
    && !/[?&]inline=true(?:&|#|$)/i.test(href);
  if (!href.startsWith("#") && !file) {
    token.attrSet("target", "_blank");
    token.attrSet("rel", "noopener noreferrer");
  }
  return renderLinkOpen(tokens, index, options, env, renderer);
};

const ASSISTANT_CACHE_LIMIT = 160;
export const MAX_ASSISTANT_SOURCE = 600_000;
const assistantCache = new Map();

function boundedSource(content, max) {
  const source = String(content || "");
  return source.length > max ? source.slice(0, max) : source;
}

function renderWithCache(source, cache, limit) {
  if (cache.has(source)) return cache.get(source);
  const html = markdown.render(source);
  cache.set(source, html);
  if (cache.size > limit) cache.delete(cache.keys().next().value);
  return html;
}

// The model can name an attachment but cannot address one: `/attachments/<id>`
// is owner-scoped, and only the browser knows which chat or session is open. So
// it writes `![图](attachment:UUID)`, which no browser can load. Resolving before
// render also keeps the cache key owner-specific across context switches.
const ATTACHMENT_IMAGE = /\]\(attachment:([0-9A-Za-z_-]+)\)/g;

function resolveAttachmentImages(source, query) {
  if (!query) return source;
  return source.replace(
    ATTACHMENT_IMAGE,
    (_match, id) => `](${API}/attachments/${id}?${query}&inline=true)`,
  );
}

export function renderAssistantMarkdown(content, { streaming = false, attachmentQuery = "", maxChars = MAX_ASSISTANT_SOURCE } = {}) {
  const source = resolveAttachmentImages(
    boundedSource(content, maxChars), attachmentQuery,
  );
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
    return markdown.render(source);
  }
  if (streaming) return markdown.render(source);
  return renderWithCache(source, assistantCache, ASSISTANT_CACHE_LIMIT);
}

export function clearMarkdownCaches() {
  assistantCache.clear();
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
  // (spec §21). Installed AFTER .use() so it wraps the plugin's own
  // math_block/math_inline rules.
  katexCache = createKatexCache();
  installMathRendererWrappers(markdown, katexCache);
  mathReady = true;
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
 * the browser chunk URL cannot resolve outside the bundle, so tests pass the
 * real @mdit/plugin-katex module directly.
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
  return markdown.render(neutralizeIncompleteMath(source, scan.blockOpenIdx));
}

// Attachment previews never guess a language or interpret source as markup.
export function highlightAttachment(source, filename) {
  const aliases = {js:"javascript",mjs:"javascript",jsx:"javascript",ts:"typescript",tsx:"typescript",py:"python",sh:"bash",bash:"bash",json:"json",xml:"xml",svg:"xml",html:"xml",htm:"xml",css:"css",md:"markdown",markdown:"markdown",sql:"sql",c:"cpp",cpp:"cpp",h:"cpp",hpp:"cpp"};
  const language = aliases[String(filename || "").split(".").pop().toLowerCase()];
  if (source.length > 50000 || !language) return markdown.utils.escapeHtml(source);
  try { return hljs.highlight(source, {language, ignoreIllegals:true}).value; }
  catch { return markdown.utils.escapeHtml(source); }
}
