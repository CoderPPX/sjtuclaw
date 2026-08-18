import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import { katex as markdownItKatex } from "@mdit/plugin-katex";

import {
  contextId,
  ownerKey,
  ownerQuery,
  selectedContextForMode,
  localDateTimeToIso,
} from "../app/webgui/lib/context.js";
import { ApiError, parseSSE } from "../app/webgui/lib/api.js";
import { activateMathWithModule, clearMarkdownCaches, renderAssistantMarkdown, renderPreviewMarkdown } from "../app/webgui/lib/markdown.js";
import { groupToolRuns, msgReducer } from "../app/webgui/lib/messages.js";
import { COMPOSER_LIMITS, resizeComposerTextarea } from "../app/webgui/lib/composer.js";
import { EFFORT_LEVELS, effectiveSelection, findModel, modelEntries, modelLabel, selectionForModel, validateCatalogDraft } from "../app/webgui/lib/models.js";

// KaTeX is now a lazily-loaded chunk (Phase 1). Unit tests run in Node where
// the browser chunk URL cannot resolve, so activate the real plugin module
// directly before any math assertions.
test.before(() => {
  activateMathWithModule({ markdownItKatex });
});

test("context helpers keep Chat and Session namespaces separate", () => {
  assert.equal(contextId({ chat_id: "c1", session_id: "s1" }, "chat"), "c1");
  assert.equal(contextId({ chat_id: "c1", session_id: "s1" }, "session"), "s1");
  assert.equal(ownerKey("chat", "c1"), "chat:c1");
  assert.equal(ownerKey("session", "s1"), "session:s1");
  assert.equal(ownerQuery("chat", "a/b"), "chat_id=a%2Fb");
  assert.equal(selectedContextForMode({ chat: "c1", session: "" }, "chat"), "c1");
  assert.equal(selectedContextForMode({ chat: "c1", session: "" }, "session"), "");
  assert.equal(selectedContextForMode({}, "session"), "");
});

test("stream abort controllers are owner-scoped", async () => {
  const source = await readFile("app/webgui/hooks/useConversationState.js", "utf8");
  assert.match(source, /streamAbortControllersRef/);
  assert.match(source, /useRef\(new Map\(\)\)/);
  assert.doesNotMatch(source, /streamAbortRef/);
});

test("context switching guards stale owner-bound async responses", async () => {
  const source = await readFile("app/webgui/app.jsx", "utf8");
  assert.match(source, /contextSwitchSeqRef/);
  assert.match(source, /requestSeq !== contextSwitchSeqRef\.current/);
  assert.match(source, /const uploadKey = ownerKey\(uploadMode, uploadOwnerId\)/);
  assert.match(source, /refreshAbortRef = useRef\(new Map\(\)\)/);
});

test("task date conversion rejects past dates and preserves local offset", () => {
  const result = localDateTimeToIso("2099-01-02", "03:04");
  assert.match(result.iso, /^2099-01-02T03:04:00[+-]\d{2}:\d{2}$/);
  assert.match(localDateTimeToIso("2000-01-02", "03:04").error, /future/);
});

test("SSE parser handles split frames, CRLF and a final unterminated frame", async () => {
  const chunks = ["data: {\"type\":\"text\",\"text\":\"a\"}\r\n\r\n", "data: {\"type\":\"done\"}"];
  const reader = {
    async read() {
      if (!chunks.length) return { done: true, value: undefined };
      return { done: false, value: new TextEncoder().encode(chunks.shift()) };
    },
  };
  const events = [];
  for await (const event of parseSSE(reader)) events.push(event);
  assert.deepEqual(events, [{ type: "text", text: "a" }, { type: "done" }]);
});

test("Markdown output rejects raw HTML and unsafe links, and preview cache is independent", () => {
  const assistant = renderAssistantMarkdown("<script>alert(1)</script>\n\n```js\nconst x = 1;\n```");
  assert.doesNotMatch(assistant, /<script/i);
  assert.match(assistant, /&lt;script&gt;/i);
  assert.match(assistant, /code-block/);
  assert.doesNotMatch(renderAssistantMarkdown("[unsafe](javascript:alert(1))"), /href=["']javascript:/i);
  const preview = renderPreviewMarkdown("# attachment preview");
  assert.match(preview, /attachment preview/);
  assert.notEqual(preview, assistant);
});

test("Markdown renders inline and display math as local MathML", () => {
  const rendered = renderAssistantMarkdown(
    "Inline $E=mc^2$.\n\n$$\\int_0^1 x^2 \\, dx = \\frac{1}{3}$$",
  );
  assert.match(rendered, /<math/i);
  assert.match(rendered, /class="katex-mathml"/i);
  assert.match(rendered, /class="katex-html"/i);
  assert.match(rendered, /<math[^>]+display="block"/i);
  assert.match(rendered, /<msup|<mfrac/i);
  assert.doesNotMatch(rendered, /\$\$/);

  const code = renderAssistantMarkdown("`$not_math$`");
  assert.doesNotMatch(code, /<math/i);
});

test("Markdown renders model-style LaTeX delimiters without touching code", () => {
  const rendered = renderAssistantMarkdown(
    "Inline \\(u_x/c\\).\n\n\\[\n\\boxed{u'_x = \\frac{u_x-v}{1-vu_x/c^2}}\n\\]",
  );
  assert.equal((rendered.match(/<math/gi) || []).length, 2);
  assert.match(rendered, /<math[^>]+display="block"/i);
  assert.doesNotMatch(rendered, /\\\(|\\\[/);

  const code = renderAssistantMarkdown(
    "`\\(not_math\\)`\n\n```txt\n\\[not_math\\]\n```",
  );
  assert.doesNotMatch(code, /<math/i);
});

test("Markdown renders display math after a single newline", () => {
  const source = Array.from(
    {length: 15},
    (_, index) => `Formula ${index + 1}:\n$$\nx_${index + 1}^2\n$$`,
  ).join("\n\n");
  const rendered = renderAssistantMarkdown(source);

  assert.equal((rendered.match(/<math[^>]+display="block"/gi) || []).length, 15);
  assert.doesNotMatch(rendered, /\$\$/);
  assert.doesNotMatch(rendered, /katex-error/);
});

test("unfinished display math renders as raw latex without a KaTeX error (spec §19.1)", () => {
  const partial = renderAssistantMarkdown("Working…\n$$\n\\frac{1}{", {streaming: true});
  assert.match(partial, /Working/);
  assert.doesNotMatch(partial, /katex-error/); // no KaTeX parse -> no error fallback
  assert.match(partial, /frac/);               // raw latex still visible
});

test("KaTeX result cache returns identical HTML across renders", () => {
  const src = "a $x^2$\n\n$$\\int x\\,dx$$\n\nend";
  clearMarkdownCaches();
  const first = renderAssistantMarkdown(src, { streaming: true });
  const second = renderAssistantMarkdown(src, { streaming: true });
  assert.equal(first, second);
});

test("scanMath is fence-aware and detects unclosed block math", async () => {
  const { scanMath, createKatexCache } = await import("../app/webgui/lib/math-cache.js");
  assert.equal(scanMath("a $x$ b").hasMath, true);
  assert.equal(scanMath("a $x$ b").incompleteBlock, false);
  assert.equal(scanMath("$$\n\\frac{x").incompleteBlock, true);
  assert.equal(scanMath("```js\nconst d = 100;\n```\n\nno math").hasMath, false);
  assert.equal(scanMath("```\n$$\nnot math\n```\n\nok").incompleteBlock, false);
  // LRU evicts beyond limit
  const cache = createKatexCache(3);
  cache.set("a", "1"); cache.set("b", "2"); cache.set("c", "3");
  assert.equal(cache.size(), 3);
  cache.get("a");                       // touch a -> MRU
  cache.set("d", "4");                  // evicts b (oldest after a touched)
  assert.equal(cache.get("b"), undefined);
  assert.equal(cache.get("a"), "1");
});

test("API errors expose stable code and retryability", () => {
  const error = new ApiError("busy", { code: "http_503", status: 503, retryable: true });
  assert.equal(error.code, "http_503");
  assert.equal(error.status, 503);
  assert.equal(error.retryable, true);
});

test("message reducer and tool grouping preserve tool-call/result pairing", () => {
  let messages = msgReducer([], { type: "add", msg: { type: "assistant", content: "" } });
  messages = msgReducer(messages, { type: "add-tool", tool_call_id: "t1", tool_name: "read_file", arguments: { path: "a" } });
  messages = msgReducer(messages, { type: "add-result", tool_call_id: "t1", tool_name: "read_file", result: "ok" });
  const grouped = groupToolRuns(messages);
  assert.equal(grouped.length, 1);
  assert.equal(grouped[0].type, "tool_group");
  assert.equal(grouped[0].steps[0].result.result, "ok");
});

test("message reducer finalizes streamed assistant text from the terminal event", () => {
  let messages = msgReducer([], { type: "add", msg: { type: "assistant", content: "partial" } });
  messages = msgReducer(messages, { type: "finalize", text: "authoritative final text" });
  assert.deepEqual(messages, [{ type: "assistant", content: "authoritative final text" }]);

  messages = msgReducer([{ type: "tool_result", result: "ok" }], { type: "finalize", text: "after tool" });
  assert.equal(messages.at(-1).content, "after tool");
});

test("message reducer keeps an intermediate tool call visible before its result", () => {
  const messages = msgReducer([], {
    type: "add-tool",
    tool_call_id: "call-1",
    tool_name: "read_file",
    arguments: {path: "README.md"},
  });
  assert.deepEqual(messages, [{
    type: "tool_call",
    tool_call_id: "call-1",
    tool_name: "read_file",
    arguments: {path: "README.md"},
  }]);
});

test("composer sizing grows, caps, and reports scrollbar state", () => {
  const classes = new Set();
  const rowClasses = new Set();
  const textarea = {
    scrollHeight: 220,
    style: {},
    classList: {
      toggle(name, enabled) { enabled ? classes.add(name) : classes.delete(name); },
      contains(name) { return classes.has(name); },
    },
    closest() {
      return { classList: { toggle(name, enabled) { enabled ? rowClasses.add(name) : rowClasses.delete(name); } } };
    },
  };
  const chat = resizeComposerTextarea(textarea, "chat");
  assert.deepEqual(chat, {height: COMPOSER_LIMITS.chat.max, expanded: true, scrollable: true});
  assert.equal(textarea.style.height, `${COMPOSER_LIMITS.chat.max}px`);
  assert.ok(classes.has("is-scrollable"));
  assert.ok(rowClasses.has("is-expanded"));

  textarea.scrollHeight = 20;
  const session = resizeComposerTextarea(textarea, "session");
  assert.deepEqual(session, {height: COMPOSER_LIMITS.session.min, expanded: true, scrollable: false});
  assert.ok(!classes.has("is-scrollable"));
});

test("composer resizing does not reset height while text is only growing", () => {
  const textarea = {
    scrollHeight: 42,
    style: {height:"42px"},
    classList: {toggle() {}},
    closest() { return {classList:{toggle() {}}}; },
  };

  resizeComposerTextarea(textarea, "chat");
  assert.equal(textarea.style.height, "42px");

  textarea.scrollHeight = 64;
  resizeComposerTextarea(textarea, "chat");
  assert.equal(textarea.style.height, "64px");

  // A delete requests a measurement from `auto`, allowing the box to shrink.
  textarea.scrollHeight = 42;
  resizeComposerTextarea(textarea, "chat", {allowShrink:true});
  assert.equal(textarea.style.height, "42px");
});

test("Chat measures compact width before toggling expanded layout while deleting long text", () => {
  const rowClasses = new Set();
  let compactHeight = 64;
  const textarea = {
    style: {},
    get scrollHeight() {
      // Expanded layout has more input width and would report one line. The
      // implementation must deliberately measure the compact layout instead.
      return rowClasses.has("is-expanded") ? 42 : compactHeight;
    },
    classList: {
      toggle(name, enabled) {
        enabled ? rowClasses.add(name) : rowClasses.delete(name);
      },
      contains(name) { return rowClasses.has(name); },
      add(name) { rowClasses.add(name); },
      remove(name) { rowClasses.delete(name); },
    },
    closest() {
      return {classList: {toggle(name, enabled) {
        enabled ? rowClasses.add(name) : rowClasses.delete(name);
      }, contains(name) { return rowClasses.has(name); },
      remove(name) { rowClasses.delete(name); },
      add(name) { rowClasses.add(name); }}};
    },
  };

  resizeComposerTextarea(textarea, "chat");
  assert.equal(textarea.style.height, "64px");
  assert.ok(rowClasses.has("is-expanded"));

  resizeComposerTextarea(textarea, "chat", {allowShrink:true});
  assert.equal(textarea.style.height, "64px");
  assert.ok(rowClasses.has("is-expanded"));

  compactHeight = 42;
  resizeComposerTextarea(textarea, "chat", {allowShrink:true});
  assert.equal(textarea.style.height, "42px");
  assert.ok(!rowClasses.has("is-expanded"));
});

test("composer policy keeps IME composition visible and uses the PC size contract", async () => {
  const source = await readFile("app/webgui/app.jsx", "utf8");
  const css = await readFile("app/webgui/chatgpt.css", "utf8");
  const desktop = await readFile("app/webgui/__main__.py", "utf8");

  assert.match(source, /classList\.add\("is-composing"\)/);
  assert.match(source, /classList\.remove\("is-composing"\)/);
  assert.equal(COMPOSER_LIMITS.chat.max, 176);
  assert.equal(COMPOSER_LIMITS.session.min, 112);
  assert.match(css, /\.chat-composer textarea\.is-composing\s*\{\s*overflow-y:\s*auto;/);
  assert.match(css, /--sidebar-width:\s*260px/);
  assert.match(css, /--content-width:\s*768px/);
  assert.match(css, /grid-template-columns:\s*var\(--sidebar-width\) minmax\(0, 1fr\)/);
  assert.match(css, /--sidebar-width:\s*240px/);
  assert.match(css, /min-width:\s*var\(--desktop-min-width\)/);
  assert.match(desktop, /setMinimumSize\(1024, 640\)/);
});

test("provider catalog helpers preserve provider-scoped model identity", () => {
  const catalog = {
    default:{provider_id:"a",model_name:"same"},
    providers:{
      a:{name:"Provider A",models:{same:{reasoning:{wire_format:"none"}}}},
      b:{name:"Provider B",models:{same:{reasoning:{wire_format:"none"}}}},
    },
  };
  const entries = modelEntries(catalog);
  assert.equal(entries.length, 2);
  assert.equal(selectionForModel(entries[1]).provider_id, "b");
  assert.equal(selectionForModel(entries[1], "high").effort, "high");
  assert.equal(modelLabel(catalog, effectiveSelection(catalog, null)), "same");
  assert.deepEqual(EFFORT_LEVELS, ["low","medium","high","xhigh"]);
  assert.equal(findModel(catalog,{provider_id:"missing",model_name:"same",effort:"medium"}), null);
});

test("provider catalog validation catches invalid defaults and reasoning budgets", () => {
  const catalog = {
    version:3,
    default:{provider_id:"p",model_name:"m"},
    providers:{p:{name:"Provider",base_url:"https://example.invalid/v1",models:{m:{
      max_tokens:8192,
      reasoning:{wire_format:"anthropic_thinking",budgets:{low:1024,medium:2048,high:4096,xhigh:8192}},
    }}}},
  };
  assert.equal(validateCatalogDraft(catalog), "");
  catalog.providers.p.models.m.reasoning.budgets.high = 0;
  assert.match(validateCatalogDraft(catalog), /token budget for high/);
  catalog.providers.p.models.m.reasoning.budgets.high = 4096;
  catalog.default.model_name = "missing";
  assert.match(validateCatalogDraft(catalog), /available default/);
});
