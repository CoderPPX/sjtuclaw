import MarkdownIt from "markdown-it";
import { katex as markdownItKatex } from "@mdit/plugin-katex";
import hljs from "highlight.js/lib/core";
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
const markdown = new MarkdownIt({
  html: false,
  breaks: true,
  linkify: true,
  highlight: highlightCode,
}).use(markdownItKatex, {
  delimiters: "all",
  throwOnError: false,
  // Keep semantic MathML while providing KaTeX's HTML fallback for Qt
  // WebEngine and other browsers without complete MathML rendering support.
  output: "htmlAndMathml",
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
  if (cache.has(source)) return cache.get(source);
  const html = markdown.render(source);
  cache.set(source, html);
  if (cache.size > limit) cache.delete(cache.keys().next().value);
  return html;
}

export function renderAssistantMarkdown(content, { streaming = false } = {}) {
  const source = boundedSource(content, MAX_ASSISTANT_SOURCE);
  return streaming ? markdown.render(source) : renderWithCache(source, assistantCache, ASSISTANT_CACHE_LIMIT);
}

export function renderPreviewMarkdown(content) {
  return renderWithCache(boundedSource(content, MAX_PREVIEW_SOURCE), previewCache, PREVIEW_CACHE_LIMIT);
}

export function clearMarkdownCaches() {
  assistantCache.clear();
  previewCache.clear();
}
