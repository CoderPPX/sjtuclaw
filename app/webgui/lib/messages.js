// Message-domain helpers. No React or DOM dependency: reducers and tool-run
// grouping can be exercised independently of the conversation view.

export function msgReducer(msgs, action) {
  switch (action.type) {
    case "set": return Array.isArray(action.msgs) ? action.msgs.filter(m => m && m.type) : [];
    case "add": return action.msg ? [...msgs, action.msg] : msgs;
    case "widen": {
      const next = [...msgs];
      if (next.length && next[next.length - 1].type === "assistant") {
        next[next.length - 1] = { ...next[next.length - 1], content: next[next.length - 1].content + (action.text || "") };
      } else {
        next.push({ type: "assistant", content: action.text || "" });
      }
      return next;
    }
    case "finalize": {
      const content = String(action.text || "");
      const next = [...msgs];
      if (next.length && next[next.length - 1].type === "assistant") {
        next[next.length - 1] = { ...next[next.length - 1], content };
      } else {
        next.push({ type: "assistant", content });
      }
      return next;
    }
    case "add-tool": {
      const next = [...msgs];
      if (next.length && next[next.length - 1].type === "assistant" && !(next[next.length - 1].content || "").trim()) next.pop();
      next.push({ type: "tool_call", tool_call_id: action.tool_call_id, tool_name: action.tool_name, arguments: action.arguments });
      return next;
    }
    case "add-result": return [...msgs, { type: "tool_result", tool_call_id: action.tool_call_id, tool_name: action.tool_name, result: action.result, is_error: !!action.is_error }];
    case "add-image": return [...msgs, { type: "image", attachment_id: action.attachment_id, filename: action.filename, mime_type: action.mime_type }];
    case "add-error": return [...msgs, { type: "error", content: action.content }];
    case "add-cmd": return [...msgs, { type: "cmd", result: action.result }];
    case "add-uploaded": return [...msgs, {
      type: "uploaded",
      filename: action.filename || (action.attachment && action.attachment.filename) || "",
      attachment: action.attachment || null,
    }];
    default: return msgs;
  }
}

export function asCopyText(value) {
  if (typeof value === "string") return value;
  try { return JSON.stringify(value == null ? "" : value, null, 2); }
  catch (e) { return String(value == null ? "" : value); }
}

export function isLongToolText(text, threshold = 320, lineThreshold = 7) {
  const value = asCopyText(text);
  return value.length > threshold || value.split("\n").length > lineThreshold;
}

export function isToolMessage(msg) { return msg && (msg.type === "tool_call" || msg.type === "tool_result"); }

export function buildToolSteps(events) {
  const steps = [];
  const byId = new Map();
  for (const ev of events) {
    const id = ev.tool_call_id || "";
    if (ev.type === "tool_call") {
      const step = { id: id || `tool-${steps.length}`, call: ev, result: null };
      steps.push(step);
      if (id) byId.set(id, step);
      continue;
    }
    let step = id ? byId.get(id) : null;
    if (!step) step = steps.find(item => item.call && !item.result);
    if (!step) {
      step = { id: id || `result-${steps.length}`, call: null, result: ev };
      steps.push(step);
      if (id) byId.set(id, step);
    } else step.result = ev;
  }
  return steps;
}

export function groupToolRuns(messages) {
  const out = [];
  let buffer = [];
  const flush = () => {
    if (!buffer.length) return;
    if (buffer.length >= 2) out.push({ type: "tool_group", steps: buildToolSteps(buffer), raw: buffer });
    else out.push(buffer[0]);
    buffer = [];
  };
  for (const msg of messages) {
    if (isToolMessage(msg)) buffer.push(msg);
    else { flush(); out.push(msg); }
  }
  flush();
  return out;
}

// A tool that generated images owns a card per image. ContextBuilder also
// injects an `[Attachment id=...]` chip for the same file on the next turn, so
// the chip is dropped once the conversation already carries its card.
const CHIP_ATTACHMENT_ID = /^\[Attachment id=([^\]]+)\]/;

export function dropRedundantAttachmentChips(messages) {
  const carded = new Set();
  for (const msg of messages) {
    if (msg.type === "image" && msg.attachment_id) carded.add(msg.attachment_id);
  }
  if (!carded.size) return messages;
  return messages.filter(msg => {
    if (msg.type !== "system") return true;
    const match = CHIP_ATTACHMENT_ID.exec(String(msg.content || ""));
    return !(match && carded.has(match[1]));
  });
}

export function groupImageRuns(messages) {
  const out = [];
  let buffer = [];
  const flush = () => {
    if (!buffer.length) return;
    if (buffer.length >= 2) out.push({ type: "image_group", images: buffer });
    else out.push(buffer[0]);
    buffer = [];
  };
  for (const msg of messages) {
    if (msg.type === "image") buffer.push(msg);
    else { flush(); out.push(msg); }
  }
  flush();
  return out;
}

export function toolGroupCopyText(group) {  return JSON.stringify((group.steps || []).map(step => ({
    tool_name: (step.call && step.call.tool_name) || (step.result && step.result.tool_name) || "",
    tool_call_id: (step.call && step.call.tool_call_id) || (step.result && step.result.tool_call_id) || "",
    arguments: step.call ? step.call.arguments : null,
    result: step.result ? step.result.result : null,
    is_error: !!(step.result && step.result.is_error),
  })), null, 2);
}
