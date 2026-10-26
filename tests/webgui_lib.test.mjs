import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

import { katex as markdownItKatex } from "@mdit/plugin-katex";

import {
  approvalImageIds,
  contextId,
  ownerKey,
  ownerQuery,
  selectedContextForMode,
  selectionAfterDelete,
  localDateTimeToIso,
  literalGlob, WEEKDAYS,
} from "../app/webgui/lib/context.js";
import { ApiError, errorMessage, parseSSE } from "../app/webgui/lib/api.js";
import { clearPending, restorePending } from "../app/webgui/lib/runs.js";
import { activateMathWithModule, clearMarkdownCaches, MAX_ASSISTANT_SOURCE, renderAssistantMarkdown } from "../app/webgui/lib/markdown.js";
import { groupToolRuns, msgReducer } from "../app/webgui/lib/messages.js";
import { COMPOSER_LIMITS, resizeComposerTextarea } from "../app/webgui/lib/composer.js";
import {
  addDraftAttachment, consumeDraft, DRAFT_STORAGE_KEY, draftKey, loadDrafts, migrateDraft,
  reconcileDraft, removeDraftAttachment, removeDraftKey, saveDrafts, setDraftText,
} from "../app/webgui/lib/drafts.js";
import { EFFORT_LEVELS, effectiveSelection, findModel, modelEntries, modelLabel, selectionForModel, validateCatalogDraft } from "../app/webgui/lib/models.js";
import { DEFAULT_LOCALE, LOCALES, LOCALE_LABELS, currentLocale, normalizeLocale, setLocale, t, tOr } from "../app/webgui/lib/i18n.js";

// KaTeX is now a lazily-loaded chunk (Phase 1). Unit tests run in Node where
// the browser chunk URL cannot resolve, so activate the real plugin module
// directly before any math assertions.
test.before(() => {
  activateMathWithModule({ markdownItKatex });
});

test("approvalImageIds normalizes model-supplied attachment id lists", () => {
  assert.deepEqual(approvalImageIds({ attachment_ids: [" a ", "b", "", 3] }), ["a", "b", "3"]);
  assert.deepEqual(approvalImageIds({ attachment_ids: "not-an-array" }), []);
  assert.deepEqual(approvalImageIds({}), []);
  assert.deepEqual(approvalImageIds(null), []);
  assert.deepEqual(approvalImageIds({ attachment_ids: ["1", "2", "3", "4", "5", "6"] }), ["1", "2", "3", "4"]);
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

function memoryStorage() {
  const data = new Map();
  return { data, getItem: key => data.get(key) ?? null, setItem: (key, value) => data.set(key, value) };
}

test("composer drafts persist text and ids per owner without file bytes", () => {
  const storage = memoryStorage();
  const drafts = {};
  assert.equal(draftKey("chat", "c1"), "chat:c1");
  assert.equal(draftKey("chat", ""), "chat:new");
  setDraftText(drafts, "chat:c1", "first");
  addDraftAttachment(drafts, "chat:c1", { attachment_id: "a1", filename: "a.txt" });
  setDraftText(drafts, "session:s1", "second");
  saveDrafts(drafts, storage);
  const loaded = loadDrafts(storage);
  assert.equal(loaded["chat:c1"].text, "first");
  assert.deepEqual(loaded["chat:c1"].attachmentIds, ["a1"]);
  assert.deepEqual(loaded["chat:c1"].attachments, []);
  assert.equal(loaded["session:s1"].text, "second");
});

test("composer draft lifecycle consumes only the submitted snapshot", () => {
  const drafts = {};
  setDraftText(drafts, "chat:c1", "sent");
  addDraftAttachment(drafts, "chat:c1", { attachment_id: "a1", filename: "a.txt" });
  consumeDraft(drafts, "chat:c1", "sent", ["a1"]);
  assert.equal(drafts["chat:c1"], undefined);

  setDraftText(drafts, "chat:c1", "sent");
  setDraftText(drafts, "chat:c1", "sent plus more");
  addDraftAttachment(drafts, "chat:c1", { attachment_id: "a1", filename: "a.txt" });
  addDraftAttachment(drafts, "chat:c1", { attachment_id: "a2", filename: "b.txt" });
  consumeDraft(drafts, "chat:c1", "sent", ["a1"]);
  assert.equal(drafts["chat:c1"].text, "sent plus more");
  assert.deepEqual(drafts["chat:c1"].attachmentIds, ["a2"]);
});

test("composer draft migration and reconciliation drop dead attachments", () => {
  const drafts = {};
  setDraftText(drafts, "chat:new", "new chat");
  addDraftAttachment(drafts, "chat:new", { attachment_id: "a1", filename: "a.txt" });
  addDraftAttachment(drafts, "chat:new", { attachment_id: "a2", filename: "b.txt" });
  migrateDraft(drafts, "chat:new", "chat:c1");
  assert.equal(drafts["chat:new"], undefined);
  const staged = reconcileDraft(drafts, "chat:c1", [{ attachment_id: "a2", filename: "b.txt" }]);
  assert.deepEqual(staged.map(att => att.attachment_id), ["a2"]);
  assert.deepEqual(drafts["chat:c1"].attachmentIds, ["a2"]);
  removeDraftAttachment(drafts, "chat:c1", "a2");
  assert.equal(drafts["chat:c1"].text, "new chat");
  removeDraftKey(drafts, "chat:c1");
  assert.equal(drafts["chat:c1"], undefined);
});

test("composer draft storage tolerates corruption and empty values", () => {
  const storage = memoryStorage();
  storage.setItem(DRAFT_STORAGE_KEY, "{not json");
  assert.deepEqual(loadDrafts(storage), {});
  storage.setItem(DRAFT_STORAGE_KEY, JSON.stringify({ version: 9, drafts: { "chat:c1": { text: "x" } } }));
  assert.deepEqual(loadDrafts(storage), {});
  const drafts = {};
  setDraftText(drafts, "chat:c1", "   ");
  assert.equal(drafts["chat:c1"], undefined);
});

test("GUI exact rules quote glob syntax and schedules use named weekdays", () => {
  assert.equal(literalGlob('echo "*"'), 'echo "[*]"');
  assert.equal(literalGlob('a[b]*?.txt'), 'a[[]b[]][*][?].txt');
  assert.deepEqual(WEEKDAYS.map(day => day.value), ['mon','tue','wed','thu','fri','sat','sun']);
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

test("Markdown output rejects raw HTML and unsafe links", () => {
  const assistant = renderAssistantMarkdown("<script>alert(1)</script>\n\n```js\nconst x = 1;\n```");
  assert.doesNotMatch(assistant, /<script/i);
  assert.match(assistant, /&lt;script&gt;/i);
  assert.match(assistant, /code-block/);
  assert.doesNotMatch(renderAssistantMarkdown("[unsafe](javascript:alert(1))"), /href=["']javascript:/i);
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
  assert.deepEqual(session, {height: COMPOSER_LIMITS.session.min, expanded: false, scrollable: false});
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
  assert.equal(COMPOSER_LIMITS.session.min, COMPOSER_LIMITS.chat.min);
  assert.match(css, /\.composer textarea\.is-composing\s*\{\s*overflow-y:\s*auto;/);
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

test("locale helper normalizes tags and falls back like the Python catalog", () => {
  assert.deepEqual(LOCALES, ["en", "zh_CN", "zh_TW"]);
  assert.equal(DEFAULT_LOCALE, "en");
  assert.deepEqual(Object.keys(LOCALE_LABELS), LOCALES);
  for (const [tag, expected] of [
    ["zh-TW", "zh_TW"], ["zh-HK", "zh_TW"], ["zh-Hant", "zh_TW"],
    ["zh", "zh_CN"], ["zh_CN", "zh_CN"], ["en-GB", "en"],
    ["fr", "en"], ["", "en"], [undefined, "en"], [null, "en"], [42, "en"],
  ]) {
    assert.equal(normalizeLocale(tag), expected, String(tag));
  }
  assert.equal(setLocale("zh_TW"), "zh_TW");
  assert.equal(currentLocale(), "zh_TW");
  assert.equal(t("nav.newChat"), "新對話");
  // An unknown key surfaces as itself rather than blanking the screen, and a
  // placeholder is only substituted when the caller actually supplies it.
  assert.equal(t("no.such.key"), "no.such.key");
  assert.ok(t("tray.unavailable").includes("{backend}"));
  assert.ok(t("tray.unavailable", { backend: "Fake" }).includes("Fake"));
  assert.ok(!t("tray.unavailable", { backend: "Fake" }).includes("{backend}"));
  // Config-supplied ids get a translation when the catalog carries one and keep
  // the author's own label otherwise.
  setLocale("zh_CN");
  assert.equal(tOr("settings.accent.rose", "Rose"), "玫红");
  assert.equal(tOr("settings.accent.chartreuse", "Chartreuse"), "Chartreuse");
  assert.equal(setLocale("en"), "en");
  assert.equal(t("nav.newChat"), "New chat");
  assert.equal(tOr("settings.theme.dark", "Nocturne"), "Dark");
});

test("pending cards round-trip only for the request they belong to", () => {
  const approval = { approval_id: "a1", tool_name: "shell" };
  const ask = { ask_id: "q1", question: "which one?" };
  const parked = { "chat:c1": { status: "approval", pendingApproval: approval } };

  assert.deepEqual(clearPending(parked, "chat:c1", "approval", "a1")["chat:c1"],
    { status: "streaming", pendingApproval: null });
  // A decision about a request the run has already moved past must not hide the
  // newer one, and an unknown owner changes nothing.
  assert.equal(clearPending(parked, "chat:c1", "approval", "stale"), parked);
  assert.equal(clearPending(parked, "chat:other", "approval", "a1"), parked);

  // The run is still parked server-side, so a failed submit returns the card -
  // with the status that kind of card parks in.
  const cleared = clearPending(parked, "chat:c1", "approval", "a1");
  assert.deepEqual(restorePending(cleared, "chat:c1", "approval", approval)["chat:c1"],
    { status: "approval", pendingApproval: approval });
  const asked = restorePending(cleared, "chat:c1", "ask", ask);
  assert.equal(asked["chat:c1"].status, "ask");
  assert.equal(asked["chat:c1"].pendingAsk, ask);
  // ...unless a newer request took its place in the meantime.
  assert.equal(restorePending(asked, "chat:c1", "approval", approval), asked);
});

test("deleting a context drops only the selection that still points at it", () => {
  const selected = { chat: "c1", session: "s1" };
  assert.deepEqual(selectionAfterDelete(selected, "chat", "c1"), { chat: "", session: "s1" });
  // The user opened another chat while the DELETE was in flight: their choice
  // survives, and the state object is not replaced at all.
  const moved = { chat: "c2", session: "s1" };
  assert.equal(selectionAfterDelete(moved, "chat", "c1"), moved);
  assert.equal(selectionAfterDelete(null, "chat", "c1"), null);
});

test("clearing a conversation always names the owner it belongs to", async () => {
  // Both context-switch wipes this session fixed were a view-level "set" landing
  // on whichever owner the view had moved to by the time an await resolved. An
  // empty set must say whose conversation it is clearing.
  const source = await readFile(new URL("../app/webgui/app.jsx", import.meta.url), "utf8");
  const offenders = source.match(/dispatchMsg\(\s*\{\s*type:\s*"set"/g) || [];
  assert.deepEqual(offenders, [], "use dispatchOwnerMsg(ownerKey(mode, id), ...)");
});

test("errors translate known codes and show unknown failure reasons", () => {
  const rejected = new ApiError("A Chat with this title already exists",
    { code: "errors.titleUsed", status: 409 });
  assert.equal(errorMessage(rejected, "Couldn't save."), "Title is already in use.");
  assert.equal(errorMessage(new ApiError("upstream failure",{code:"unknown_server_code",status:500}),"Couldn't save."),"upstream failure");
  // Browser/network failures also preserve the actual exception message.
  const offline = new ApiError("Failed to fetch", { code: "network_error", status: 0 });
  assert.equal(errorMessage(offline, "Couldn't save."), "Failed to fetch");
  assert.equal(errorMessage(new Error("boom"), "Couldn't save."), "boom");
  assert.equal(errorMessage(undefined, "Couldn't save."), "Couldn't save.");
});

test("attachment highlighting uses explicit languages and escapes source", async () => {
  const {highlightAttachment} = await import('../app/webgui/lib/markdown.js');
  assert.match(highlightAttachment('const x = 1;', 'test.js'), /hljs-keyword/);
  assert.equal(highlightAttachment('<script>alert(1)</script>', 'test.txt'), '&lt;script&gt;alert(1)&lt;/script&gt;');
  assert.equal(highlightAttachment('<script>', 'test.unknown'), '&lt;script&gt;');
  assert.equal(highlightAttachment('x'.repeat(50001), 'test.js'), 'x'.repeat(50001));
});

test("preview eligibility excludes Office binaries and includes source files", async () => {
  const {isNativePreview, isRasterAttachment, isTextAttachment} = await import('../app/webgui/lib/context.js');
  const svg = {filename:'drawing.svg', mime_type:'image/svg+xml'};
  assert.equal(isNativePreview(svg), true);
  assert.equal(isTextAttachment(svg), true);
  assert.equal(isRasterAttachment(svg), false);
  assert.equal(isNativePreview({filename:'drawing.bmp', mime_type:'image/bmp'}), false);
  assert.equal(isNativePreview({filename:'doc.docx', mime_type:'application/vnd.openxmlformats-officedocument.wordprocessingml.document'}), false);
  assert.equal(isNativePreview({filename:'table.xlsx', mime_type:'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'}), false);
  assert.equal(isNativePreview({filename:'source.py', mime_type:'application/octet-stream'}), true);
  assert.equal(isNativePreview({filename:'scan.pdf', mime_type:'application/octet-stream'}), true);
});

test('run duration uses two adjacent units and localized labels', async () => {
  const {formatRunDuration} = await import('../app/webgui/lib/context.js');
  for (const [ms, expected] of [[0,'<1s'],[30000,'30s'],[60000,'1min'],[90000,'1min 30s'],[4800000,'1h 20min'],[3630000,'1h'],[91200000,'1d 1h']]) assert.equal(formatRunDuration(ms),expected);
  assert.equal(formatRunDuration(90000,'zh_CN'),'1分30秒');
  assert.equal(formatRunDuration(4800000,'zh_TW'),'1小時20分');
});

test('run grouping collapses process without hiding final answers, errors or images', async () => {
  const {groupRunMessages} = await import('../app/webgui/lib/messages.js');
  const run={run_id:'one',status:'completed',duration_ms:90000};
  const rows=[{type:'user',content:'question'},...[
    {type:'thinking',content:''}, {type:'assistant',content:'checking',phase:'process'},
    {type:'tool_call',tool_call_id:'a',tool_name:'read'}, {type:'tool_result',tool_call_id:'a',result:'ok'},
    {type:'image',attachment_id:'image'}, {type:'assistant',content:'answer',phase:'final'},
    {type:'error',content:'visible error'},
  ].map(m=>({...m,run_id:run.run_id,run}))];
  const grouped=groupRunMessages(rows);
  assert.equal(grouped[0].type,'user');
  assert.deepEqual(grouped[1].process.map(m=>m.type),['thinking','assistant','tool_group']);
  assert.deepEqual(grouped[1].visible.map(m=>m.type),['image','assistant','error']);
  assert.equal(grouped[1].run.duration_ms,90000);
});

test('stream lifecycle preserves commentary and assigns final output to its run', async () => {
  const {msgReducer,groupRunMessages}=await import('../app/webgui/lib/messages.js');
  let rows=[{type:'user',content:'question'}];
  const run={run_id:'one',started_at:'2026-10-17T00:00:00Z',status:'running',duration_ms:0};
  for(const action of [{type:'run-start',run},{type:'run-response'}, {type:'widen',text:'checking'},
    {type:'add-tool',tool_call_id:'a',tool_name:'read',arguments:{}},
    {type:'add-result',tool_call_id:'a',result:'ok'}, {type:'run-response'},
    {type:'widen',text:'answer'}, {type:'finalize',text:'answer'},
    {type:'run-end',run:{...run,status:'completed',duration_ms:90000}}]) rows=msgReducer(rows,action);
  const group=groupRunMessages(rows)[1];
  assert.equal(group.process[0].content,'checking');
  assert.deepEqual(group.visible.map(m=>m.content),['answer']);
  assert.equal(group.run.status,'completed');
  rows=msgReducer(rows,{type:'run-start',run:{...run,run_id:'two'}});
  rows=msgReducer(rows,{type:'widen',text:'next'});
  assert.equal(groupRunMessages(rows).at(-1).run_id,'two');
  assert.equal(groupRunMessages(rows)[1].visible[0].content,'answer');
});

test('a tool call immediately moves its preamble into the process', async () => {
  const {msgReducer,groupRunMessages}=await import('../app/webgui/lib/messages.js');
  const run={run_id:'one',started_at:'2026-10-17T00:00:00Z',status:'running',duration_ms:0};
  let rows=msgReducer([],{type:'run-start',run});
  rows=msgReducer(rows,{type:'widen',text:'I will check'});
  assert.equal(groupRunMessages(rows)[0].visible.length,1);
  rows=msgReducer(rows,{type:'add-tool',tool_name:'read',tool_call_id:'a',arguments:{}});
  assert.equal(groupRunMessages(rows)[0].visible.length,0);
  assert.equal(groupRunMessages(rows)[0].process[0].content,'I will check');
});

test('command outcomes survive owner refresh but explicit clear removes them', () => {
  let messages=msgReducer([],{type:'add-cmd',result:{title:'Compacted',lines:['done']},local_command:true});
  messages=msgReducer(messages,{type:'set',msgs:[{type:'assistant',content:'answer'}],preserve_commands:true});
  assert.deepEqual(messages.map(message=>message.type),['assistant','cmd']);
  messages=msgReducer(messages,{type:'set',msgs:[{type:'assistant',content:'answer'}],preserve_commands:true});
  assert.equal(messages.filter(message=>message.type==='cmd').length,1);
  assert.deepEqual(msgReducer(messages,{type:'set',msgs:[]}),[]);
});


test("long assistant content can be expanded without enabling raw HTML", () => {
  const source = "A".repeat(MAX_ASSISTANT_SOURCE) + "\n<script>synthetic_tail</script>";
  assert.doesNotMatch(renderAssistantMarkdown(source), /synthetic_tail/);
  const expanded = renderAssistantMarkdown(source, {maxChars:source.length});
  assert.match(expanded, /synthetic_tail/);
  assert.doesNotMatch(expanded, /<script>/);
  assert.match(expanded, /&lt;script&gt;/);
});


test("model output budgets accept decimal K input and reserve context space", () => {
  const config={version:3,default:{provider_id:"p",model_name:"synthetic"},providers:{p:{name:"Synthetic",base_url:"https://invalid.example",models:{synthetic:{context_size:"1M",compaction_threshold:"900K",max_tokens:"50K"}}}}};
  assert.equal(validateCatalogDraft(config), "");
  config.providers.p.models.synthetic.max_tokens="1M";
  assert.match(validateCatalogDraft(config), /leave space for input/);
  for(const value of ["", "0", "invalid", true]) {
    config.providers.p.models.synthetic.max_tokens=value;
    assert.match(validateCatalogDraft(config), /max output token count/);
  }
});

test("web links open separately while anchors and controlled downloads keep their flows", () => {
  const html=renderAssistantMarkdown('[external](https://example.invalid/path) [anchor](#section) [download](/downloads/id) [preview](/attachments/id?inline=true) [mail](mailto:test@example.invalid)');
  assert.match(html, /href="https:\/\/example.invalid\/path"[^>]*target="_blank"[^>]*rel="noopener noreferrer"/);
  assert.match(html, /<a href="#section">anchor<\/a>/);
  assert.match(html, /<a href="\/downloads\/id">download<\/a>/);
  assert.match(html, /href="\/attachments\/id\?inline=true"[^>]*target="_blank"/);
  assert.doesNotMatch(html, /href="mailto:/);
  assert.match(html, /<span>mail<\/span>/);
  assert.doesNotMatch(renderAssistantMarkdown('[local](file:///tmp/file)'), /href="file:/);
  assert.match(renderAssistantMarkdown('![pixel](data:image/png;base64,iVBORw0KGgo=)'), /<img/);
});

test('display descriptors translate in each window locale without changing user strings', async()=>{
  const {messageText,intlLocale}=await import('../app/webgui/lib/i18n.js');
  const {fmtTaskTime,formatRunDuration}=await import('../app/webgui/lib/context.js');
  const message={code:'validation.positive',params:{field:{code:'runtime.maxRequests',params:{}}}};
  try {
    setLocale('zh_CN');
    assert.equal(messageText(message),'每轮模型请求上限必须为正整数。');
    assert.equal(messageText('errors.titleUsed','Original data'),'Original data');
    assert.equal(intlLocale(),'zh-CN');
    assert.equal(WEEKDAYS[0].short,'周一');
    assert.match(fmtTaskTime('2027-01-11T09:00:00Z'),/1月/);
    assert.equal(formatRunDuration(90000),'1分30秒');
    setLocale('zh_TW');
    assert.equal(WEEKDAYS[0].short,'週一');
    assert.equal(t('permissions.accept_edits'),'允許編輯');
    setLocale('en');
    assert.equal(messageText(message),'Max model requests per run must be a positive integer.');
    assert.equal(WEEKDAYS[0].short,'Mon');
    assert.equal(t('tasks.schedule.everyMinute'),'Every minute');
    assert.equal(t('tasks.schedule.everyMinutes',{count:2}),'Every 2 minutes');
    assert.equal(t('tasks.schedule.everyHour'),'Every hour');
    assert.equal(t('tasks.schedule.everyHours',{count:2}),'Every 2 hours');
  } finally {setLocale(DEFAULT_LOCALE);}
});

test('run sections have distinct identities across user-message boundaries',async()=>{
 const {groupRunMessages}=await import('../app/webgui/lib/messages.js');
 const run={run_id:'same',status:'completed',started_at:'2026-10-19T00:00:00Z',duration_ms:1};
 const groups=groupRunMessages([
   {type:'tool_result',tool_call_id:'old',result:'interrupted',run_id:'same',run},
   {type:'user',content:'continue'},
   {type:'assistant',content:'answer',phase:'final',run_id:'same',run}
 ]).filter(row=>row.type==='run_group');
 assert.equal(groups.length,2);assert.notEqual(groups[0].section_id,groups[1].section_id);
});

test('old interaction failure cannot restore a card into a newer run generation',()=>{
 const runs={'chat:a':{generation:2,status:'streaming'}};
 const old={approval_id:'old',tool_call_id:'old-call'};
 assert.equal(restorePending(runs,'chat:a','approval',old,1),runs);
 const current=restorePending(runs,'chat:a','approval',old,2);
 assert.equal(current['chat:a'].pendingApproval.approval_id,'old');
});

test("unknown SSE and legacy history error descriptors preserve reasons across locales", async () => {
  const {messageText} = await import('../app/webgui/lib/i18n.js');
  const {responseError} = await import('../app/webgui/lib/api.js');
  const reason = 'HTTP 502 · synthetic <script> failure';
  for (const locale of LOCALES) {
    setLocale(locale);
    assert.equal(messageText({code:'errors.agentFailed', message:reason, detail:'full SDK reason'}, 'Run failed.'),reason);
    assert.equal(messageText({code:'errors.agentFailed'},reason),reason);
    assert.equal(messageText({detail:reason},'Run failed.'),reason);
    assert.equal(messageText({code:'new.unknown',message:reason},'Run failed.'),reason);
    const error = await responseError(new Response(JSON.stringify({code:'errors.requestFailed',message:reason,detail:'full SDK reason'}),{status:502,headers:{'content-type':'application/json'}}));
    assert.equal(errorMessage(error),reason);
    assert.equal(error.detail,'full SDK reason');
    assert.equal(errorMessage(new ApiError('402 detail',{status:402})),t('errors.modelBalance'));
  }
  setLocale('en');
});

test('tool arguments render and copy literally in all locales, including grouped calls',async()=>{
 const {default:React}=await import('react');
 const {renderToStaticMarkup}=await import('react-dom/server');
 const {transform}=await import('esbuild');
 const {asCopyText,isLongToolText}=await import('../app/webgui/lib/messages.js');
 const source=await readFile(new URL('../app/webgui/app.jsx',import.meta.url),'utf8');
 // Exercise the actual JSX components without mounting the full application.
 const componentSource=source.slice(source.indexOf('function CopyButton('),source.indexOf('\nfunction ConversationAttachment('))
   +source.slice(source.indexOf('function Step('),source.indexOf('\nfunction StreamingCursor('));
 const {code}=await transform(componentSource+'\nreturn {Step,ToolGroup,CopyButton};',{loader:'jsx',format:'cjs'});
 let copied;
 const {Step,ToolGroup,CopyButton}=new Function('React','tr','asCopyText','isLongToolText','useState','navigator','setTimeout','Icon',code)(
   React,t,asCopyText,isLongToolText,()=>[false,()=>{}],{clipboard:{writeText:async value=>{copied=value;}}},()=>{},()=>null);
 const escape=value=>renderToStaticMarkup(React.createElement('span',null,value)).slice(6,-7);
 const shortArgs={query:'<b>low</b> 水源',page:1};
 const groupedArgs={command:'echo "models.effort.low"'};
 const longArgs={content:'synthetic '.repeat(25)};
 const previous=currentLocale();
 try {
  for(const locale of LOCALES){
   setLocale(locale);
   for(const args of [shortArgs,longArgs]){
    const element=Step({msg:{type:'tool_call',tool_name:'search_shuiyuan',arguments:args}});
    const html=renderToStaticMarkup(element);
    const expected=asCopyText(args);
    assert.ok(html.includes(escape(expected)));
    assert.ok(!html.includes('models.effort.{'));
    assert.ok(!html.includes('<b>'));
    assert.equal(element.props.copyText,expected);
    await CopyButton({text:element.props.copyText}).props.onClick();
    assert.equal(copied,expected);
   }
   const html=renderToStaticMarkup(React.createElement(ToolGroup,{group:{steps:[{id:'synthetic',
     call:{tool_name:'run_command',arguments:groupedArgs},result:{result:'models.effort.low'}}]}}));
   assert.ok(html.includes(escape(asCopyText(groupedArgs))));
   assert.ok(html.includes('models.effort.low'));
   assert.ok(!html.includes('models.effort.{'));
   const result=Step({msg:{type:'tool_result',tool_name:'probe',result:'models.effort.low'}});
   assert.ok(renderToStaticMarkup(result).includes('models.effort.low'));
   await CopyButton({text:result.props.copyText}).props.onClick();
   assert.equal(copied,'models.effort.low');
  }
 }finally{setLocale(previous);}
});
