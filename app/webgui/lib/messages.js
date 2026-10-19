// Lifecycle markers attach run identity to optimistic SSE messages.
export function msgReducer(msgs, action) {
  if (action.type === "run-start") {
    return [...msgs, {type:"run_activity", run_id:action.run.run_id, run:action.run}];
  }
  const marker = [...msgs].reverse().find(message => message.type === "run_activity");
  const run = marker?.run;
  if (action.type === "run-response") {
    return msgs.map(message => message.run_id === run?.run_id
      ? {...message, run:{...message.run, retrying:false}, ...(message.type === "assistant" ? {phase:"process"} : {})} : message);
  }
  if (action.type === "run-retry") {
    return msgs.map(message => message.run_id === action.run_id
      ? {...message, run:{...message.run, retrying:true}} : message);
  }
  if (action.type === "run-end") {
    return msgs.map(message => message.run_id === action.run.run_id
      ? {...message, run:action.run, ...(message.type === "assistant" && message.phase !== "final" ? {phase:"process"} : {})} : message);
  }
  if (action.type === "add-tool" && run?.status === "running") {
    msgs = msgs.map(message => message.run_id === run.run_id && message.type === "assistant"
      ? {...message, phase:"process"} : message);
  }
  const next = reduceMessages(msgs, action);
  if (!run || run.status !== "running" || action.type === "set") return next;
  return next.map((message, index) => {
    if (message === msgs[index]) return message;
    return {...message, run_id:run.run_id, run,
      ...(action.type === "finalize" && message.type === "assistant" ? {phase:"final"} : {})};
  });
}

// Message-domain helpers. No React or DOM dependency: reducers and tool-run
// grouping can be exercised independently of the conversation view.

function reduceMessages(msgs, action) {
  switch (action.type) {
    case "set": {
      const incoming = Array.isArray(action.msgs) ? action.msgs.filter(m => m && m.type) : [];
      return action.preserve_commands ? [...incoming, ...msgs.filter(message => message.local_command)] : incoming;
    }
    case "add": return action.msg ? [...msgs, action.msg] : msgs;
    case "widen": {
      const next = [...msgs];
      if (next.length && next[next.length - 1].type === "assistant" && next[next.length - 1].phase !== "process") {
        next[next.length - 1] = { ...next[next.length - 1], content: next[next.length - 1].content + (action.text || "") };
      } else {
        next.push({ type: "assistant", content: action.text || "" });
      }
      return next;
    }
    case "finalize": {
      const content = String(action.text || "");
      const next = [...msgs];
      if (next.length && next[next.length - 1].type === "assistant" && next[next.length - 1].phase !== "process") {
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
    case "add-error": return [...msgs, { type: "error", content: action.content, ...(action.ui_message ? {ui_message:action.ui_message} : {}), ...(action.local_command ? {local_command:true} : {}) }];
    case "add-cmd": return [...msgs, { type: "cmd", result: action.result, ...(action.local_command ? {local_command:true} : {}) }];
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

// A run is the presentation boundary, independent of the selected owner type.
export function groupRunMessages(messages) {
  const output = [];
  let buffer = [];
  let id = null;
  const sections = new Map();
  const flush = () => {
    if (!buffer.length) return;
    const run = buffer[buffer.length - 1].run || buffer[0].run;
    const completed = run.status !== 'running';
    const visible = [];
    const process = [];
    for (const message of buffer) {
      if (message.type === 'run_activity') continue;
      if (message.type === 'error' || message.type === 'image' || message.type === 'image_group'
          || (message.type === 'assistant' && (message.phase === 'final' || (!completed && message.phase !== 'process')))) visible.push(message);
      else process.push(message);
    }
    const section = sections.get(id) || 0;
    sections.set(id, section + 1);
    output.push({type:'run_group', run_id:id, section_id:`${id}:${section}`, run, process:groupToolRuns(process), visible});
    buffer = [];
  };
  for (const message of messages) {
    if (!message.run_id || message.type === 'user' || message.type === 'uploaded' || message.type === 'system') {
      flush(); id = null; output.push(message); continue;
    }
    if (id !== message.run_id) { flush(); id = message.run_id; }
    buffer.push(message);
  }
  flush();
  return output;
}
