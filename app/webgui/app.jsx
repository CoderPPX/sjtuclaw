const { useState, useEffect, useRef, useCallback, useReducer } = React;
// Same-origin relative API base — works whether served by the DesktopApp
// gateway (port 8765) or the standalone WebServer (port 8000).
const API = "";
marked.setOptions({ breaks: true, gfm: true });

function fmtSize(n) { if(n<1024)return n+" B"; if(n<1048576)return (n/1024).toFixed(1)+" KB"; return (n/1048576).toFixed(1)+" MB"; }
function short(id) { return id ? id.slice(0,8) : ""; }
function contextId(item, mode) { return item ? (mode === "chat" ? item.chat_id : item.session_id) : ""; }
function ownerKey(mode, id) { return id ? `${mode}:${id}` : ""; }
function ownerQuery(mode, id) {
  return (mode === "chat" ? "chat_id=" : "session_id=") + encodeURIComponent(id || "");
}
function isNativePreview(att) {
  if (!att) return false;
  const mime = (att.mime_type || "").toLowerCase();
  const name = (att.filename || "").toLowerCase();
  return mime.startsWith("image/") || mime.includes("pdf") || name.endsWith(".pdf");
}

/* ── Streaming SSE parser ────────────────────────────────────────── */
async function* parseSSE(reader) {
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n");
    buf = lines.pop() || "";
    for (const line of lines) {
      if (line.startsWith("data: ")) {
        try { yield JSON.parse(line.slice(6)); } catch (e) { /* skip partial */ }
      }
    }
  }
}

/* ── Message types reducer ───────────────────────────────────────── */
function msgReducer(msgs, action) {
  switch (action.type) {
    case "set": return Array.isArray(action.msgs) ? action.msgs.filter(m => m && m.type) : [];
    case "add": return action.msg ? [...msgs, action.msg] : msgs;
    case "widen": { /* streaming: append to last assistant, or start a new one */
      const next = [...msgs];
      if (next.length && next[next.length - 1].type === "assistant") {
        next[next.length - 1] = { ...next[next.length - 1], content: next[next.length - 1].content + (action.text||"") };
      } else {
        next.push({ type:"assistant", content: action.text||"" });
      }
      return next;
    }
    case "add-tool": {
      const next = [...msgs];
      // Drop an empty assistant placeholder when the LLM calls a tool with no
      // preamble text (matches the backend, which stores no AssistantMessage
      // for an empty turn).
      if (next.length && next[next.length - 1].type === "assistant" && !(next[next.length - 1].content||"").trim()) {
        next.pop();
      }
      next.push({ type:"tool_call", tool_call_id:action.tool_call_id, tool_name:action.tool_name, arguments:action.arguments });
      return next;
    }
    case "add-result": return [...msgs, { type:"tool_result", tool_call_id:action.tool_call_id, tool_name:action.tool_name, result:action.result, is_error:!!action.is_error }];
    case "add-image": return [...msgs, { type:"image", attachment_id:action.attachment_id, filename:action.filename, mime_type:action.mime_type }];
    case "add-error": return [...msgs, { type:"error", content:action.content }];
    case "add-cmd": return [...msgs, { type:"cmd", result:action.result }];
    case "add-uploaded": return [...msgs, {
      type:"uploaded",
      filename:action.filename || (action.attachment && action.attachment.filename) || "",
      attachment:action.attachment || null,
    }];
    default: return msgs;
  }
}

function asCopyText(value) {
  if (typeof value === "string") return value;
  try { return JSON.stringify(value == null ? "" : value, null, 2); }
  catch (e) { return String(value == null ? "" : value); }
}

function isLongToolText(text, threshold=320, lineThreshold=7) {
  const value = asCopyText(text);
  return value.length > threshold || value.split("\n").length > lineThreshold;
}

function CopyButton({ text }) {
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    const value = asCopyText(text);
    try {
      await navigator.clipboard.writeText(value);
    } catch (e) {
      const el = document.createElement("textarea");
      el.value = value; el.style.position = "fixed"; el.style.opacity = "0";
      document.body.appendChild(el); el.select(); document.execCommand("copy"); el.remove();
    }
    setCopied(true);
    setTimeout(() => setCopied(false), 1400);
  };
  return <button type="button" className={"copy-btn"+(copied?" copied":"")} onClick={copy}
    title="Copy this message">{copied ? "Copied" : "Copy"}</button>;
}

function StepFrame({ kind, copyText, children, streaming=false }) {
  return (
    <div className={"step step-"+kind+(streaming?" step-streaming":"")}>
      <div className="gutter"><span className="node"></span></div>
      <div className="step-body">
        {children}
        <div className="message-actions"><CopyButton text={copyText}/></div>
      </div>
    </div>
  );
}

function ToolDisclosure({ kind, toolName, text, isError=false }) {
  const value = asCopyText(text);
  const isCall = kind === "call";
  const long = isLongToolText(value, isCall ? 140 : 300, isCall ? 4 : 7);
  if (!long) {
    return isCall
      ? <div className="tool-chip"><span className="tool-tag">use</span><span className="tool-name">{toolName}</span><span className="tool-args">{value}</span></div>
      : <><div className="observation-label">{isError?"tool error":"observation"}</div><div className={"observation"+(isError?" error":"")}>{value}</div></>;
  }
  const lines = value.split("\n").length;
  const summary = value.split("\n").find(line => line.trim()) || "No content";
  return (
    <details className={"tool-disclosure "+(isCall?"call":"result")+(isError?" error":"")}>
      <summary>
        <span className="tool-disclosure-kind">{isCall ? "USE" : isError ? "TOOL ERROR" : "OBSERVATION"}</span>
        {toolName && <span className="tool-disclosure-name">{toolName}</span>}
        <span className="tool-disclosure-preview">{summary}</span>
        <span className="tool-disclosure-size">{lines > 1 ? `${lines} lines` : `${value.length} chars`}</span>
        <span className="tool-disclosure-arrow">⌄</span>
      </summary>
      <pre>{value}</pre>
    </details>
  );
}

function isToolMessage(msg) {
  return msg && (msg.type === "tool_call" || msg.type === "tool_result");
}

function buildToolSteps(events) {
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
    } else {
      step.result = ev;
    }
  }
  return steps;
}

function groupToolRuns(messages) {
  const out = [];
  let buffer = [];
  const flush = () => {
    if (!buffer.length) return;
    if (buffer.length >= 2) {
      out.push({
        type: "tool_group",
        steps: buildToolSteps(buffer),
        raw: buffer,
      });
    } else {
      out.push(buffer[0]);
    }
    buffer = [];
  };
  for (const msg of messages) {
    if (isToolMessage(msg)) {
      buffer.push(msg);
    } else {
      flush();
      out.push(msg);
    }
  }
  flush();
  return out;
}

function toolGroupCopyText(group) {
  return JSON.stringify((group.steps||[]).map(step => ({
    tool_name: (step.call && step.call.tool_name) || (step.result && step.result.tool_name) || "",
    tool_call_id: (step.call && step.call.tool_call_id) || (step.result && step.result.tool_call_id) || "",
    arguments: step.call ? step.call.arguments : null,
    result: step.result ? step.result.result : null,
    is_error: !!(step.result && step.result.is_error),
  })), null, 2);
}

function ToolGroup({ group }) {
  const steps = group.steps || [];
  const errors = steps.filter(step => step.result && step.result.is_error).length;
  const stepCount = steps.length;
  return (
    <StepFrame kind="tool_group" copyText={toolGroupCopyText(group)}>
      <details className={"tool-chain"+(errors?" error":"")}>
        <summary>
          <span className="tool-chain-called">Called {stepCount} {stepCount===1?"tool":"tools"}</span>
          <span className="tool-chain-arrow">⌄</span>
        </summary>
        <div className="tool-chain-core">
          {steps.map((step, index) => {
            const call = step.call;
            const result = step.result;
            const toolName = (call && call.tool_name) || (result && result.tool_name) || "tool";
            const args = call ? asCopyText(call.arguments || {}) : "";
            const output = result ? asCopyText(result.result) : "Waiting for result...";
            return (
              <div className={"tool-chain-row"+(result && result.is_error ? " error" : "")} key={(step.id||toolName)+"-"+index}>
                <div className="tool-chain-index">{String(index + 1).padStart(2, "0")}</div>
                <div className="tool-chain-detail">
                  <div className="tool-chain-row-head">
                    <span>{toolName}</span>
                    {result && <small>{result.is_error ? "failed" : "returned"}</small>}
                    {!result && <small>pending</small>}
                  </div>
                  {call && <ToolDisclosure kind="call" toolName={toolName} text={args}/>}
                  <ToolDisclosure kind="result" toolName={toolName} text={output} isError={!!(result && result.is_error)}/>
                </div>
              </div>
            );
          })}
        </div>
      </details>
    </StepFrame>
  );
}

function ConversationAttachment({ att, meta, ownerId, ownerType, onPreview }) {
  const canPreview = att && att.attachment_id && isNativePreview(att);
  const downloadUrl = att && att.attachment_id
    ? API+"/attachments/"+att.attachment_id+"?"+ownerQuery(ownerType, ownerId)
    : "";
  return (
    <div className={"attach-record"+(canPreview?" previewable":"")}>
      <button type="button" className="attach-record-main" disabled={!canPreview}
        onClick={()=>canPreview && onPreview && onPreview(att)}>
        <span className="attach-record-name">📎 {att.filename}</span>
        {meta && <span className="attach-record-meta">{meta}</span>}
      </button>
      <div className="attach-record-actions">
        {canPreview && <button type="button" className="attach-record-open" onClick={()=>onPreview && onPreview(att)}>Preview ↗</button>}
        {downloadUrl && <a className="attach-download" href={downloadUrl} download={att.filename} title={"Download "+att.filename} aria-label={"Download "+att.filename}>↓</a>}
      </div>
    </div>
  );
}

/* ── Step component ──────────────────────────────────────────────── */
function Step({ msg, streaming, ownerId, ownerType, onPreviewImage }) {
  const t = msg.type;
  if (t === "user") return <StepFrame kind="user" copyText={msg.content}><div className="user-prompt">{msg.content}</div></StepFrame>;
  if (t === "assistant") return (
    <StepFrame kind="assistant" streaming={streaming} copyText={msg.content||""}>
      <div className="paper">
        <div className="paper-meta">SJTUClaw · reply{streaming ? " · streaming" : ""}</div>
        <div className="paper-body" dangerouslySetInnerHTML={{__html: marked.parse(msg.content||"")+(streaming?"<span class='streaming-cursor'></span>":"")}}/>
      </div>
    </StepFrame>);
  if (t === "tool_call") {
    const args = asCopyText(msg.arguments||{});
    return <StepFrame kind="tool_call" copyText={args}><ToolDisclosure kind="call" toolName={msg.tool_name} text={args}/></StepFrame>;
  }
  if (t === "tool_result") {
    const result = asCopyText(msg.result);
    return <StepFrame kind="tool_result" copyText={result}><ToolDisclosure kind="result" toolName={msg.tool_name} text={result} isError={msg.is_error}/></StepFrame>;
  }
  if (t === "image") {
    const att = {attachment_id:msg.attachment_id, filename:msg.filename||"generated", mime_type:msg.mime_type||"image/png"};
    const inlineUrl = API+"/attachments/"+msg.attachment_id+"?"+ownerQuery(ownerType, ownerId)+"&inline=true";
    const downloadUrl = API+"/attachments/"+msg.attachment_id+"?"+ownerQuery(ownerType, ownerId);
    return (
      <StepFrame kind="image" copyText={att.filename}>
        <div className="conversation-image">
          <button type="button" className="conversation-image-preview" onClick={()=>onPreviewImage && onPreviewImage(att)} title="Preview image">
            <img src={inlineUrl} alt={att.filename}/>
          </button>
          <a className="conversation-image-download" href={downloadUrl} download={att.filename} title={"Download "+att.filename}>↓</a>
        </div>
      </StepFrame>);
  }
  if (t === "error") return <StepFrame kind="error" copyText={msg.content}><div className="error-card"><span className="err-label">Something went wrong</span>{msg.content}</div></StepFrame>;
  if (t === "cmd") {
    const r = msg.result||{}; const lines = Array.isArray(r.lines)?r.lines:[];
    const text = [r.title||"Command result", ...lines].join("\n");
    return <StepFrame kind="cmd" copyText={text}><div className="cmd-result"><div className="cmd-result-title">{r.title||"Command result"}</div>{lines.map((l,i)=><div key={i} className="cmd-result-line">{l}</div>)}</div></StepFrame>;
  }
  if (t === "uploaded") {
    const att = msg.attachment || {filename:msg.filename};
    return <StepFrame kind="user" copyText={msg.filename}>{att.attachment_id
      ? <ConversationAttachment att={att} ownerId={ownerId} ownerType={ownerType} onPreview={onPreviewImage}/>
      : <div className="uploaded">{msg.filename}</div>}</StepFrame>;
  }
  if (t === "system") {
    const c = msg.content || "";
    if (!c.startsWith("[Attachment id=")) return null;
    const firstLine = c.split("\n")[0];
    const idMatch = firstLine.match(/^\[Attachment id=([^\]]+)\]/);
    const m = firstLine.match(/^\[Attachment id=[^\]]*\]\s+(.+?)\s+\((\d+)\s*bytes,\s*([^,]+),\s*(.+)\)$/);
    const filename = m ? m[1] : firstLine.replace(/^\[Attachment id=[^\]]*\]\s*/, "");
    const meta = m ? (m[2] + " bytes · " + m[3] + " · " + m[4]) : "";
    const att = {attachment_id:idMatch ? idMatch[1] : "", filename, mime_type:m ? m[3] : ""};
    return <StepFrame kind="user" copyText={filename}><ConversationAttachment att={att} meta={meta} ownerId={ownerId} ownerType={ownerType} onPreview={onPreviewImage}/></StepFrame>;
  }
  return null;
}

function Pending() { return (<div className="step step-pending"><div className="gutter"><span className="node"></span></div><div className="step-body"><div className="pending">working<span className="dots"><span>.</span><span>.</span><span>.</span></span></div></div></div>); }

// Truncate text to at most `maxLines` lines, appending an ellipsis if cut.
function truncateLines(text, maxLines) {
  if (!text) return "";
  const lines = String(text).split("\n");
  if (lines.length <= maxLines) return text;
  return lines.slice(0, maxLines).join("\n") + `\n… (${lines.length - maxLines} more lines)`;
}

function fmtTime(iso) {
  if (!iso) return "";
  try { const d = new Date(iso); return d.toLocaleString(undefined, {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit",second:"2-digit"}); }
  catch (e) { return iso; }
}

function fmtTaskTime(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString(undefined, {month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
  } catch (e) { return iso; }
}

const WEEKDAYS = [
  { value:"1", short:"Mon", long:"Monday" },
  { value:"2", short:"Tue", long:"Tuesday" },
  { value:"3", short:"Wed", long:"Wednesday" },
  { value:"4", short:"Thu", long:"Thursday" },
  { value:"5", short:"Fri", long:"Friday" },
  { value:"6", short:"Sat", long:"Saturday" },
  { value:"0", short:"Sun", long:"Sunday" },
];

function pad2(n) { return String(n).padStart(2, "0"); }

function localDateInputValue(d) {
  return `${d.getFullYear()}-${pad2(d.getMonth()+1)}-${pad2(d.getDate())}`;
}

function localTimeInputValue(d) {
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

function isoWithLocalOffset(d) {
  const offset = -d.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  const abs = Math.abs(offset);
  return `${d.getFullYear()}-${pad2(d.getMonth()+1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}:00${sign}${pad2(Math.floor(abs/60))}:${pad2(abs%60)}`;
}

function localDateTimeToIso(date, time) {
  const value = new Date(`${date}T${time || "00:00"}:00`);
  if (Number.isNaN(value.getTime())) return { error:"Choose a valid date and time." };
  if (value.getTime() <= Date.now()) return { error:"One-shot tasks must be scheduled in the future." };
  return { iso: isoWithLocalOffset(value) };
}

function defaultTaskDraft() {
  const nextHour = new Date(Date.now() + 60 * 60 * 1000);
  nextHour.setMinutes(0, 0, 0);
  return {
    name:"",
    prompt:"",
    kind:"once",
    once_date: localDateInputValue(nextHour),
    once_time: localTimeInputValue(nextHour),
    repeat_mode:"daily",
    interval:"15",
    daily_time:"09:00",
    weekly_days:["1"],
    weekly_time:"09:00",
    monthly_day:"1",
    monthly_time:"09:00",
    advanced_cron:"",
  };
}

function presetOnceTime(preset) {
  const d = new Date();
  if (preset === "hour") d.setHours(d.getHours() + 1, 0, 0, 0);
  if (preset === "today") d.setHours(18, 0, 0, 0);
  if (preset === "tonight") d.setHours(21, 0, 0, 0);
  if (preset === "tomorrow") { d.setDate(d.getDate() + 1); d.setHours(9, 0, 0, 0); }
  if (d.getTime() <= Date.now()) d.setDate(d.getDate() + 1);
  return { once_date: localDateInputValue(d), once_time: localTimeInputValue(d) };
}

function parseTaskTime(value) {
  const m = String(value || "").match(/^(\d{1,2}):(\d{2})$/);
  if (!m) return null;
  const hour = Number(m[1]);
  const minute = Number(m[2]);
  if (hour < 0 || hour > 23 || minute < 0 || minute > 59) return null;
  return { hour, minute };
}

function buildRecurringSchedule(d) {
  const mode = d.repeat_mode || "daily";
  if (mode === "minutes") {
    const n = Number(d.interval);
    if (!Number.isInteger(n) || n < 1 || n > 59) return { error:"Minute interval must be between 1 and 59." };
    return { cron: n === 1 ? "* * * * *" : `*/${n} * * * *`, label: n === 1 ? "Every minute" : `Every ${n} minutes` };
  }
  if (mode === "hours") {
    const n = Number(d.interval);
    if (!Number.isInteger(n) || n < 1 || n > 23) return { error:"Hour interval must be between 1 and 23." };
    return { cron: n === 1 ? "0 * * * *" : `0 */${n} * * *`, label: n === 1 ? "Every hour" : `Every ${n} hours` };
  }
  if (mode === "daily" || mode === "weekdays") {
    const t = parseTaskTime(d.daily_time);
    if (!t) return { error:"Choose a valid daily time." };
    return {
      cron: `${t.minute} ${t.hour} * * ${mode === "weekdays" ? "1-5" : "*"}`,
      label: mode === "weekdays" ? `Weekdays at ${d.daily_time}` : `Daily at ${d.daily_time}`,
    };
  }
  if (mode === "weekly") {
    const t = parseTaskTime(d.weekly_time);
    if (!t) return { error:"Choose a valid weekly time." };
    const days = Array.isArray(d.weekly_days) ? d.weekly_days : [];
    if (days.length === 0) return { error:"Pick at least one weekday." };
    const ordered = WEEKDAYS.filter(day => days.includes(day.value));
    const labelDays = ordered.map(day => day.short).join(", ");
    return { cron: `${t.minute} ${t.hour} * * ${ordered.map(day => day.value).join(",")}`, label: `Weekly on ${labelDays} at ${d.weekly_time}` };
  }
  if (mode === "monthly") {
    const t = parseTaskTime(d.monthly_time);
    const day = Number(d.monthly_day);
    if (!t) return { error:"Choose a valid monthly time." };
    if (!Number.isInteger(day) || day < 1 || day > 31) return { error:"Monthly day must be between 1 and 31." };
    return { cron: `${t.minute} ${t.hour} ${day} * *`, label: `Monthly on day ${day} at ${d.monthly_time}` };
  }
  const cron = String(d.advanced_cron || "").trim();
  if (!cron) return { error:"Advanced cron cannot be empty." };
  if (cron.split(/\s+/).length !== 5) return { error:"Cron must have five fields." };
  return { cron, label:`Cron · ${cron}` };
}

function taskPreview(d) {
  if (d.kind === "once") {
    if (!d.once_date || !d.once_time) return { text:"Pick a date and time for a one-time run.", muted:true };
    const out = localDateTimeToIso(d.once_date, d.once_time);
    if (out.error) return { text:out.error, error:true };
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || "local time";
    return { text:`Will run once on ${fmtTaskTime(out.iso)} (${tz}).` };
  }
  const out = buildRecurringSchedule(d);
  if (out.error) return { text:out.error, error:true };
  return { text:`${out.label} · cron ${out.cron}` };
}

function describeCron(expr) {
  const cron = String(expr || "").trim();
  const parts = cron.split(/\s+/);
  if (parts.length !== 5) return cron || "Cron";
  const [minute, hour, day, month, weekday] = parts;
  if (cron === "* * * * *") return "Every minute";
  if (/^\*\/\d+$/.test(minute) && hour === "*" && day === "*" && month === "*" && weekday === "*") return `Every ${minute.slice(2)} minutes`;
  if (minute === "0" && hour === "*" && day === "*" && month === "*" && weekday === "*") return "Every hour";
  if (minute === "0" && /^\*\/\d+$/.test(hour) && day === "*" && month === "*" && weekday === "*") return `Every ${hour.slice(2)} hours`;
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour) && day === "*" && month === "*" && weekday === "*") return `Daily at ${pad2(hour)}:${pad2(minute)}`;
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour) && day === "*" && month === "*" && weekday === "1-5") return `Weekdays at ${pad2(hour)}:${pad2(minute)}`;
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour) && day === "*" && month === "*" && /^[0-6](,[0-6])*$/.test(weekday)) {
    const labelDays = weekday.split(",").map(v => (WEEKDAYS.find(day => day.value === v) || {}).short || v).join(", ");
    return `Weekly on ${labelDays} at ${pad2(hour)}:${pad2(minute)}`;
  }
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour) && /^\d+$/.test(day) && month === "*" && weekday === "*") return `Monthly on day ${day} at ${pad2(hour)}:${pad2(minute)}`;
  return `Cron · ${cron}`;
}

function describeTaskSchedule(t) {
  if (t && t.one_shot) return `Once · ${fmtTaskTime(t.run_at)}`;
  return describeCron(t ? t.cron_expression : "");
}

function taskFilterQuery(targetMode, ownerId) {
  if (!ownerId) return "";
  return (targetMode === "chat" ? "?chat_id=" : "?session_id=") + encodeURIComponent(ownerId);
}

// Phase 3: rich per-tool rendering of what the approval will do (replaces the
// raw JSON dump). riskHint comes from the backend (agent.approval.RiskHint).
function ApprovalDetails({ tool_name, arguments: args, riskHint: hint }) {
  const a = args || {};
  if (tool_name === "run_command") {
    return (<div className="ad">
      <div className="ad-cmd">{a.command || ""}</div>
      {a.cwd && <div className="ad-meta">cwd: {a.cwd}</div>}
      {hint && <div className="ad-risk">⚠ {hint}</div>}
    </div>);
  }
  if (tool_name === "create_file" || tool_name === "overwrite_file") {
    return (<div className="ad">
      <div className="ad-path">{tool_name} → {a.path || "?"}</div>
      <pre className="ad-code">{truncateLines(a.content, 15)}</pre>
      {hint && <div className="ad-risk">⚠ {hint}</div>}
    </div>);
  }
  if (tool_name === "edit_file") {
    return (<div className="ad">
      <div className="ad-path">edit_file → {a.path || "?"}</div>
      <div className="ad-diff">
        {a.old_string !== undefined && <div className="ad-del">- {truncateLines(a.old_string, 6)}</div>}
        {a.new_string !== undefined && <div className="ad-add">+ {truncateLines(a.new_string, 6)}</div>}
      </div>
    </div>);
  }
  if (tool_name === "copy_attachment_to_workspace") {
    return (<div className="ad">
      <div className="ad-meta">attachment: {a.attachment_id || "?"}</div>
      <div className="ad-path">→ {a.target_path || "?"}</div>
    </div>);
  }
  if (tool_name === "new_shell") {
    return (<div className="ad"><div className="ad-meta">start a new shell (cwd: {a.cwd || "workspace"})</div></div>);
  }
  if (tool_name === "select_skill") {
    return (<div className="ad"><div className="ad-meta">reason: {a.reason || ""}</div></div>);
  }
  if (tool_name === "reply_shuiyuan") {
    const dice = a.dice_nums && a.dice_max;
    return (<div className="ad">
      <div className="ad-meta">reply to topic {a.topic_id || "?"}</div>
      {dice
        ? <div className="ad-meta">🎲 dice: {a.dice_nums}d{a.dice_max}</div>
        : <pre className="ad-code">{truncateLines(a.raw || "", 15)}</pre>}
      {hint && <div className="ad-meta">↳ {hint}</div>}
    </div>);
  }
  return (<div className="ad"><pre className="ad-code">{JSON.stringify(a, null, 2)}</pre></div>);
}

function Hero({ onStart }) { return (
  <div className="empty session-empty">
    <section className="hero-copy session-hero-copy">
      <div className="hero-mark"><span className="hero-mark-dot"></span>WORKSPACE READY · 01</div>
      <h1 className="hero-thesis">Begin with <em>a clear outcome.</em></h1>
      <p className="hero-sub">Open a workspace, describe what should change, and review every result in one focused session.</p>
      <div className="session-hero-actions">
        <button className="hero-primary" onClick={onStart}>
          <span>Start a Session</span>
          <span className="hero-primary-icon" aria-hidden="true">↗</span>
        </button>
        <span className="session-hero-note">Workspace-bound · approval-aware</span>
      </div>
    </section>
    <section className="session-signal" aria-label="Session readiness">
      <div className="session-signal-core">
        <div className="session-signal-index">01 / READY</div>
        <div className="session-signal-orbit" aria-hidden="true">
          <span></span><i></i>
        </div>
        <p>One workspace.<em>One objective.</em></p>
        <div className="session-signal-status"><span></span>Awaiting direction</div>
      </div>
    </section>
  </div>);}

function ChatHero() { return (
  <div className="empty chat-empty">
    <section className="hero-copy chat-hero-copy">
      <div className="hero-mark"><span className="hero-mark-dot"></span>PURE CONVERSATION · 02</div>
      <h1 className="hero-thesis">Talk freely. Keep the <em>workspace closed.</em></h1>
      <p className="hero-sub">Chat is a quiet conversation surface with attachments and Shuiyuan access. It cannot read project files, write to a workspace, or open a shell.</p>
      <div className="hero-proof" aria-label="Chat boundaries">
        <span>Persistent dialogue</span>
        <span>Attachments</span>
        <span>Shuiyuan</span>
      </div>
    </section>
    <section className="chat-boundary" aria-label="Chat security boundary">
      <div className="chat-boundary-index">CHAT / ZERO WORKSPACE</div>
      <div className="chat-boundary-orbit" aria-hidden="true"><span></span><i></i><i></i></div>
      <h2>Conversation without project authority.</h2>
      <p>Upload context when you choose. Files outside this chat remain unavailable.</p>
      <div className="chat-boundary-tags"><span>NO SHELL</span><span>NO FILE I/O</span><span>NO SKILLS</span></div>
    </section>
  </div>);}

/* ── Settings: Models tab ─────────────────────────────────────────── */
function ModelsTab() {
  const [cfg, setCfg] = useState({default:"", models:{}});
  const [saving, setSaving] = useState(false);
  const [flash, setFlash] = useState("");
  const [drafts, setDrafts] = useState({});        // key -> {type,base_url,api_key,model,max_tokens}
  const [reveal, setReveal] = useState({});         // key -> bool (show API key)
  const [errors, setErrors] = useState({});         // key -> validation message
  const [adding, setAdding] = useState(false);
  const [nd, setNd] = useState({type:"anthropic", model:"", base_url:"", api_key:"", max_tokens:8192});
  const [ndErr, setNdErr] = useState("");
  const [ndReveal, setNdReveal] = useState(false);

  const load = useCallback(async () => {
    try {
      const c = await fetch(API+"/config/models").then(r=>r.json());
      setCfg(c);
      const d = {}; for (const [k,m] of Object.entries(c.models||{})) d[k] = {...m, max_tokens: m.max_tokens!=null ? m.max_tokens : 8192};
      setDrafts(d);
    } catch(e) { setFlash("Couldn't load models."); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const save = async (newCfg) => {
    setSaving(true);
    try {
      await fetch(API+"/config/models", {method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(newCfg)});
      setCfg(newCfg);
      const d = {}; for (const [k,m] of Object.entries(newCfg.models||{})) d[k] = {...m};
      setDrafts(d);
      setFlash("Saved - models.json updated, active client rebuilt.");
      setTimeout(()=>setFlash(""), 3500);
    } catch(e) { setFlash("Save failed."); }
    setSaving(false);
  };

  const draftOf = (k) => drafts[k] || {type:"openai", base_url:"", api_key:"", model:k, max_tokens:8192};
  const isDirty = (k) => {
    const o = cfg.models[k], d = drafts[k];
    if (!o || !d) return false;
    return o.type!==d.type || o.base_url!==(d.base_url||"") || o.api_key!==(d.api_key||"") || (o.max_tokens||8192)!==(d.max_tokens||8192) || k!==(d.model||"").trim();
  };
  const setField = (k, f, v) => setDrafts(s => ({...s, [k]: {...s[k], [f]: v}}));

  const saveCard = (k) => {
    const d = drafts[k]; if (!d) return;
    const name = (d.model||"").trim();
    if (!name) { setErrors(s=>({...s,[k]:"Model name is required."})); return; }
    if (Object.keys(cfg.models).some(x => x!==k && x===name)) { setErrors(s=>({...s,[k]:"A model with this name already exists."})); return; }
    setErrors(s=>({...s,[k]:""}));
    const newModels = {};
    for (const [ok,om] of Object.entries(cfg.models)) {
      newModels[ok===k ? name : ok] = ok===k ? {type:d.type, base_url:d.base_url||"", api_key:d.api_key||"", model:name, max_tokens:(d.max_tokens||8192)} : om;
    }
    save({default: cfg.default===k ? name : cfg.default, models:newModels});
  };
  const revertCard = (k) => { setDrafts(s=>({...s,[k]:{...cfg.models[k]}})); setErrors(s=>({...s,[k]:""})); };
  const setDefault = (k) => save({...cfg, default:k});
  const deleteModel = (k) => {
    const newModels = {...cfg.models}; delete newModels[k];
    save({default: cfg.default===k ? (Object.keys(newModels)[0]||"") : cfg.default, models:newModels});
  };

  const addModel = () => {
    const name = (nd.model||"").trim();
    if (!name) { setNdErr("Model name is required."); return; }
    if (Object.keys(cfg.models).includes(name)) { setNdErr("A model with this name already exists."); return; }
    setNdErr("");
    save({...cfg, models:{...cfg.models, [name]: {type:nd.type, base_url:nd.base_url||"", api_key:nd.api_key||"", model:name, max_tokens:(nd.max_tokens||8192)}}, default: cfg.default || name});
    setNd({type:"anthropic", model:"", base_url:"", api_key:"", max_tokens:8192}); setAdding(false);
  };
  const cancelAdd = () => { setNd({type:"anthropic", model:"", base_url:"", api_key:"", max_tokens:8192}); setNdErr(""); setAdding(false); };

  const seg = (active, onPick) => (["anthropic","openai"].map(p =>
    <button key={p} className={"mc-seg-btn"+(active===p?" active":"")} onClick={()=>onPick(p)}>{p}</button>));

  const renderFields = (d, k, onName, onType, onUrl, onKey, onMax, revealOn, toggleReveal, err) => (
    <>
      <div className="mc-card-head">
        <span className={"mc-badge "+(d.type||"openai")}><span className="dot"></span>{d.type||"?"}</span>
        <input className="mc-input mc-name" value={d.model||""} onChange={e=>onName(e.target.value)} placeholder="model name"/>
        {k && (cfg.default===k
          ? <span className="mc-pill">★ default</span>
          : <button className="mc-icon-btn" onClick={()=>setDefault(k)}>Set default</button>)}
        {k && <button className="mc-icon-btn danger" onClick={()=>deleteModel(k)}>Delete</button>}
      </div>
      <div className="mc-body">
        <div className="mc-field"><label>Provider</label><div className="mc-seg">{seg(d.type||"openai", onType)}</div></div>
        <div className="mc-field"><label>Base URL</label>
          <input className="mc-input mono" value={d.base_url||""} onChange={e=>onUrl(e.target.value)} placeholder="https://api.example.com/v1"/></div>
        <div className="mc-field"><label>API key</label>
          <div className="mc-key-row">
            <input className="mc-input mono" type={revealOn?"text":"password"} value={d.api_key||""} onChange={e=>onKey(e.target.value)} placeholder="sk-..."/>
            <button className="mc-eye" onClick={toggleReveal} title={revealOn?"Hide":"Show"}>{revealOn?"🙈":"👁"}</button>
          </div></div>
        <div className="mc-field"><label>Max tokens</label>
          <input className="mc-input mono" type="number" min="256" max="131072" step="256"
            value={d.max_tokens||8192} onChange={e=>onMax(parseInt(e.target.value,10)||8192)}/></div>
      </div>
      {err && <div className="mc-error">{err}</div>}
    </>
  );

  return (
    <div className="mc-list">
      <div className="mc-head-label">
        <span className="settings-section-label" style={{marginBottom:0}}>Connected models</span>
        <span className="mc-count">{Object.keys(cfg.models).length}</span>
      </div>

      {Object.keys(cfg.models).length === 0 && !adding && (
        <div className="mc-empty">
          <div className="mc-empty-title">No models yet</div>
          <div className="mc-empty-sub">Add a model to start running sessions.</div>
          <button className="mc-add-btn" onClick={()=>setAdding(true)}>+ Add model</button>
        </div>
      )}

      {Object.entries(cfg.models).map(([key,_]) => {
        const d = draftOf(key); const dr = isDirty(key); const err = errors[key];
        return (
          <div key={key} className={"mc-card"+(cfg.default===key?" default":"")+(dr?" dirty":"")}>
            {renderFields(d, key, v=>setField(key,"model",v), p=>setField(key,"type",p), v=>setField(key,"base_url",v), v=>setField(key,"api_key",v), v=>setField(key,"max_tokens",v), !!reveal[key], ()=>setReveal(s=>({...s,[key]:!s[key]})), err)}
            {dr && (
              <div className="mc-footer">
                <button className="mc-icon-btn" onClick={()=>revertCard(key)}>Revert</button>
                <button className="dialog-confirm" onClick={()=>saveCard(key)} disabled={saving}>Save changes</button>
              </div>
            )}
          </div>
        );
      })}

      {adding && (
        <div className="mc-card add">
          {renderFields(nd, null, v=>setNd({...nd,model:v}), p=>setNd({...nd,type:p}), v=>setNd({...nd,base_url:v}), v=>setNd({...nd,api_key:v}), v=>setNd({...nd,max_tokens:v}), ndReveal, ()=>setNdReveal(v=>!v), ndErr)}
          <div className="mc-footer">
            <button className="mc-icon-btn" onClick={cancelAdd}>Cancel</button>
            <button className="dialog-confirm" onClick={addModel} disabled={saving||!(nd.model||"").trim()}>Add model</button>
          </div>
        </div>
      )}

      {!adding && Object.keys(cfg.models).length > 0 && (
        <button className="mc-add-btn" onClick={()=>setAdding(true)}>+ Add model</button>
      )}

      {flash && <div className="mc-flash">{flash}</div>}
      <div className="settings-note" style={{marginTop:"6px"}}>Changes write to config/models.json and rebuild the active LLM client immediately - no restart needed.</div>
    </div>
  );
}

/* ── Settings: Runtime tab ────────────────────────────────────────── */
const RUNTIME_NUMERIC_RULES = {
  context_compaction_threshold: {
    label:"Context Compaction Threshold", integer:true, min:1,
    requirement:"a positive integer",
  },
  keep_recent_turns: {
    label:"Keep Recent Turns", integer:true, min:1,
    requirement:"a positive integer",
  },
  compaction_target_ratio: {
    label:"Compaction Target Ratio", integer:false, min:0.5, maxExclusive:1,
    requirement:"a number from 0.5 (inclusive) to 1.0 (exclusive)",
  },
  max_tool_result_context_tokens: {
    label:"Tool Result Context Budget", integer:true, min:128,
    requirement:"an integer greater than or equal to 128",
  },
  max_tool_calls_per_turn: {
    label:"Max Tool Calls Per Turn", integer:true, min:1,
    requirement:"a positive integer",
  },
};

function runtimeDraft(config) {
  const draft = {...config};
  Object.keys(RUNTIME_NUMERIC_RULES).forEach(key => {
    draft[key] = config[key] == null ? "" : String(config[key]);
  });
  return draft;
}

function parseRuntimeDraft(draft) {
  const body = {...draft};
  for (const [key, rule] of Object.entries(RUNTIME_NUMERIC_RULES)) {
    const raw = String(draft[key] ?? "").trim();
    const value = raw === "" ? NaN : Number(raw);
    const invalid = !Number.isFinite(value)
      || (rule.integer && !Number.isInteger(value))
      || value < rule.min
      || (rule.maxExclusive != null && value >= rule.maxExclusive);
    if (invalid) {
      return {error:`${rule.label} must be ${rule.requirement}.`};
    }
    body[key] = value;
  }
  body.shell = draft.shell && String(draft.shell).trim()
    ? String(draft.shell).trim()
    : null;
  return {body};
}

function RuntimeNumberField({label, value, onValueChange, hint, step="1", min}) {
  return (
    <div className="settings-field"><label>{label}</label>
      <input type="number" step={step} min={min} value={value}
             onChange={e=>onValueChange(e.target.value)}/>
      {hint && <div className="settings-note">{hint}</div>}
    </div>
  );
}

function RuntimeTab() {
  const [vals, setVals] = useState(() => runtimeDraft({
    context_compaction_threshold:4000,
    keep_recent_turns:8,
    compaction_target_ratio:0.8,
    max_tool_result_context_tokens:8192,
    max_tool_calls_per_turn:5,
    shell:null,
  }));
  const [shells, setShells] = useState([]);
  const [flash, setFlash] = useState(""); const [saving, setSaving] = useState(false);
  useEffect(() => { fetch(API+"/config/runtime").then(r=>r.json()).then(c=>setVals(runtimeDraft(c))).catch(()=>{}); }, []);
  useEffect(() => { fetch(API+"/config/shells").then(r=>r.json()).then(setShells).catch(()=>{}); }, []);
  const save = async () => {
    const parsed = parseRuntimeDraft(vals);
    if (parsed.error) {
      setFlash(parsed.error);
      setTimeout(()=>setFlash(""), 5000);
      return;
    }
    setSaving(true);
    const body = parsed.body;
    try {
      const r = await fetch(API+"/config/runtime", {method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
      if (!r.ok) {
        let detail = ""; try { detail = (await r.json()).detail || ""; } catch(_) {}
        setFlash("Save failed" + (detail ? ": " + detail : "")); setTimeout(()=>setFlash(""), 5000);
      } else {
        setVals(runtimeDraft(body));
        setFlash("Saved — runtime.json updated (applied immediately)."); setTimeout(()=>setFlash(""), 3000);
      }
    } catch(e) { setFlash("Save failed"); } setSaving(false);
  };
  const setNumber = (key, value) => {
    setVals(current=>({...current, [key]:value}));
  };
  return (
    <div>
      <div className="settings-section-label">Runtime (config/runtime.json)</div>
      <RuntimeNumberField label="Context Compaction Threshold" value={vals.context_compaction_threshold}
        onValueChange={value=>setNumber("context_compaction_threshold", value)} min="1"
        hint="Token count above which old turns are summarized."/>
      <RuntimeNumberField label="Keep Recent Turns" value={vals.keep_recent_turns}
        onValueChange={value=>setNumber("keep_recent_turns", value)} min="1"
        hint="Number of complete turns kept verbatim during compaction."/>
      <RuntimeNumberField label="Compaction Target Ratio" value={vals.compaction_target_ratio}
        onValueChange={value=>setNumber("compaction_target_ratio", value)} step="0.05" min="0.5"
        hint="After compaction, target this fraction of the threshold (0.5–0.99)."/>
      <RuntimeNumberField label="Tool Result Context Budget" value={vals.max_tool_result_context_tokens}
        onValueChange={value=>setNumber("max_tool_result_context_tokens", value)} min="128"
        hint="Maximum combined tool-result tokens sent in one model request; full results stay in history."/>
      <RuntimeNumberField label="Max Tool Calls Per Turn" value={vals.max_tool_calls_per_turn}
        onValueChange={value=>setNumber("max_tool_calls_per_turn", value)} min="1"
        hint="Maximum tool calls accepted from one model response."/>
      <div className="settings-field">
        <label>Shell</label>
        <input list="shell-list" value={vals.shell || ""} placeholder="(auto - platform default)"
               onChange={e=>setVals({...vals, shell:e.target.value})}/>
        <datalist id="shell-list">
          {shells.map(s => <option key={s.name} value={s.name}>{s.name} - {s.path} [{s.family}]</option>)}
        </datalist>
        <div className="settings-note">Shell for run_command/new_shell (Session only). Empty = auto. Discovered: {shells.map(s=>s.name).join(", ") || "none"}.</div>
      </div>
      <div className="settings-save-row"><button className="dialog-confirm" onClick={save} disabled={saving}>Save</button></div>
      {flash && <div className="settings-note" style={{color:"var(--petrol)"}}>{flash}</div>}
    </div>
  );
}

/* ── Settings: Personalize tab ────────────────────────────────────── */
function PersonalizeTab() {
  const [data, setData] = useState({system_prompt:"", soul:""});
  const [flash, setFlash] = useState(""); const [saving, setSaving] = useState(false);
  useEffect(() => { fetch(API+"/config/personalize").then(r=>r.json()).then(setData).catch(()=>{}); }, []);
  const save = async () => {
    setSaving(true);
    try { await fetch(API+"/config/personalize", {method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)});
      setFlash("Saved — system_prompt.md & soul.md updated (applied immediately)."); setTimeout(()=>setFlash(""), 3500);
    } catch(e) { setFlash("Save failed"); } setSaving(false);
  };
  return (
    <div>
      <div className="settings-section-label">System Prompt (config/system_prompt.md)</div>
      <div className="settings-field"><textarea value={data.system_prompt} onChange={e=>setData({...data, system_prompt:e.target.value})}/></div>
      <div className="settings-section-label" style={{marginTop:"14px"}}>Soul (config/soul.md)</div>
      <div className="settings-field"><textarea value={data.soul} onChange={e=>setData({...data, soul:e.target.value})}/></div>
      <div className="settings-save-row"><button className="dialog-confirm" onClick={save} disabled={saving}>Save</button></div>
      {flash && <div className="settings-note" style={{color:"var(--petrol)"}}>{flash}</div>}
    </div>
  );
}

/* ── Settings: UI tab (themes) ────────────────────────────────────── */
// Fallback themes used when no config is injected (or config is null). Kept in
// sync with DEFAULT_THEMES in app/webgui/UiConfig.py.
const FALLBACK_THEMES = [
  {id:"linen", tone:"light", name:"Linen", desc:"Warm editorial paper with oxblood accents.", swatches:["#f2ede3","#fffdf8","#9c4b35","#20211e"]},
  {id:"gallery", tone:"light", name:"Gallery", desc:"Museum white, mineral grey, and quiet forest.", swatches:["#f3f4ef","#ffffff","#3f6558","#1c2420"]},
  {id:"frost", tone:"light", name:"Frost", desc:"Cool daylight with precise cobalt details.", swatches:["#edf2f6","#fbfdff","#315f91","#172431"]},
  {id:"nocturne", tone:"dark", name:"Nocturne", desc:"Deep ink, porcelain type, and mint signal.", swatches:["#090c0c","#121716","#a4e8cb","#ecf3ef"]},
  {id:"aubergine", tone:"dark", name:"Aubergine", desc:"Plum-black atmosphere with orchid light.", swatches:["#130e16","#1d1621","#d7a9ea","#f4ecf5"]},
  {id:"graphite", tone:"dark", name:"Graphite", desc:"Warm carbon with amber instrument light.", swatches:["#11110f","#1b1a17","#e8aa69","#f0ece4"]},
];
// The WebServer injects window.__UI_CONFIG__ per entry (config/webgui.json for
// the desktop, config/webserver.json for the browser) so each can default to a
// different theme. Falls back to FALLBACK_THEMES + nocturne when absent/null.
const UI_CONFIG = (typeof window !== "undefined" && window.__UI_CONFIG__) || null;
const THEMES = (UI_CONFIG && Array.isArray(UI_CONFIG.themes) && UI_CONFIG.themes.length)
  ? UI_CONFIG.themes : FALLBACK_THEMES;
const DEFAULT_THEME = (() => {
  const d = (UI_CONFIG && UI_CONFIG.default_theme) ? UI_CONFIG.default_theme : "nocturne";
  return THEMES.some(t => t.id === d) ? d : "nocturne";
})();

const LEGACY_THEME_MAP = {
  dark:"nocturne", light:"linen", "dark-plus":"graphite", monokai:"graphite",
  "one-dark":"nocturne", dracula:"aubergine", "tokyo-night":"aubergine",
  "github-dark":"nocturne", nord:"nocturne", "solarized-dark":"nocturne",
  catppuccin:"aubergine",
};
function normalizeTheme(value, themes) {
  const list = themes || THEMES;
  const mapped = LEGACY_THEME_MAP[value] || value;
  return list.some(t => t.id === mapped) ? mapped : DEFAULT_THEME;
}

function UITab({theme, setTheme}) {
  return (
    <div>
      {["light", "dark"].map(tone => (
        <section className="theme-group" key={tone}>
          <div className="settings-section-label">{tone === "light" ? "Light studios" : "Dark studios"}</div>
          <div className="theme-grid">
            {THEMES.filter(t => t.tone === tone).map(t => (
              <button key={t.id} type="button" aria-pressed={theme===t.id}
                className={"theme-card" + (theme===t.id?" active":"")} onClick={()=>setTheme(t.id)}>
                <span className="theme-swatch">{t.swatches.map((c,i)=><i key={i} style={{background:c}}></i>)}</span>
                <span className="tname">{t.name}<small>{theme===t.id ? "Selected" : tone}</small></span>
                <span className="tdesc">{t.desc}</span>
              </button>
            ))}
          </div>
        </section>
      ))}
      <div className="settings-note theme-note">Your selection is stored in this browser and applied instantly.</div>
    </div>
  );
}

/* ── Settings dialog (4 tabs) ─────────────────────────────────────── */
/* ── Attachment preview (image / PDF native + parsed paged preview) ─────── */
function ParsedPreview({ att, ownerId, ownerType }) {
  const [manifest, setManifest] = useState(null);
  const [page, setPage] = useState(1);
  const [pageData, setPageData] = useState(null);
  const [error, setError] = useState("");
  const base = API + "/attachments/" + att.attachment_id;
  const q = ownerQuery(ownerType, ownerId);

  useEffect(() => {
    let cancelled = false;
    setError(""); setManifest(null); setPageData(null); setPage(1);
    (async () => {
      try {
        let m = await fetch(base + "/preview?" + q).then(r => r.json());
        if (m.status === "pending") {
          await fetch(base + "/preview/prepare?" + q, {method: "POST"}).then(r => r.json());
        }
        let tries = 0;
        while (m.status === "pending" || m.status === "parsing") {
          if (cancelled) return;
          await new Promise(r => setTimeout(r, 700));
          m = await fetch(base + "/preview?" + q).then(r => r.json());
          if (++tries > 60) { setError("解析超时"); return; }
        }
        if (cancelled) return;
        if (m.status === "error") { setError(m.error || "解析失败"); return; }
        setManifest(m);
      } catch (e) { setError("加载预览失败: " + e); }
    })();
    return () => { cancelled = true; };
  }, [att.attachment_id, ownerId, ownerType]);

  useEffect(() => {
    if (!manifest || page < 1 || page > (manifest.page_count || 0)) { setPageData(null); return; }
    fetch(base + "/preview/pages/" + page + "?" + q).then(r => r.json())
      .then(d => setPageData(d)).catch(() => setPageData(null));
  }, [manifest, page, att.attachment_id, ownerId, ownerType]);

  if (error) return <div style={{color:"#d44", padding:"16px"}}>{error}</div>;
  if (!manifest) return <div style={{padding:"24px", color:"#888"}}>解析中…（扫描件多模态 OCR 可能需要一些时间）</div>;
  return (
    <div style={{textAlign:"left"}}>
      {manifest.warnings && manifest.warnings.length > 0 && (
        <div style={{background:"rgba(255,180,0,.12)", padding:"6px 10px", fontSize:"12px", marginBottom:"8px", borderRadius:"4px"}}>
          {manifest.warnings.map((w,i) => <div key={i}>⚠ {w}</div>)}
        </div>
      )}
      {(manifest.page_count || 0) > 1 && (
        <div style={{display:"flex", alignItems:"center", gap:"12px", justifyContent:"center", marginBottom:"8px"}}>
          <button onClick={() => setPage(Math.max(1, page-1))} disabled={page<=1} style={{cursor:"pointer"}}>‹</button>
          <span>{page} / {manifest.page_count}</span>
          <button onClick={() => setPage(Math.min(manifest.page_count, page+1))} disabled={page>=manifest.page_count} style={{cursor:"pointer"}}>›</button>
        </div>
      )}
      <div className="paper-body" style={{maxHeight:"70vh", overflow:"auto"}} dangerouslySetInnerHTML={{__html: marked.parse((pageData && pageData.markdown) || "(空)")}}/>
    </div>
  );
}

function AttachmentPreviewPanel({ att, attachments, ownerId, ownerType, onSelect, onClose }) {
  const rawUrl = API + "/attachments/" + att.attachment_id + "?" + ownerQuery(ownerType, ownerId) + "&inline=true";
  const downloadUrl = API + "/attachments/" + att.attachment_id + "?" + ownerQuery(ownerType, ownerId);
  const mime = att.mime_type || "";
  const isImg = mime.startsWith("image/");
  const isPdf = mime.includes("pdf") || /\.pdf$/i.test(att.filename || "");
  const hasParsed = /\.(pdf|docx|xlsx|txt|md|csv|json|xml|html)$/i.test(att.filename) || mime.startsWith("text/");
  const [tab, setTab] = useState("raw");
  const showTabs = isPdf && hasParsed;
  const previewable = attachments.filter(isNativePreview);
  useEffect(() => { setTab("raw"); }, [att.attachment_id]);
  return (
    <aside className="preview-panel" aria-label="Attachment preview">
      <header className="preview-head">
        <div className="preview-heading">
          <span className="preview-eyebrow">{isImg ? "IMAGE PREVIEW" : "PDF PREVIEW"}</span>
          <select className="preview-file-select" value={att.attachment_id}
            onChange={e => onSelect(previewable.find(a => a.attachment_id === e.target.value) || att)}
            title="Choose a file to preview">
            {previewable.map(a => <option value={a.attachment_id} key={a.attachment_id}>{a.filename}</option>)}
          </select>
        </div>
        <div className="preview-actions">
          <a className="preview-action" href={rawUrl} target="_blank" rel="noreferrer" title="Open in a new tab">↗</a>
          <a className="preview-action preview-download" href={downloadUrl} download={att.filename}
            title={"Download "+att.filename} aria-label={"Download "+att.filename}>↓</a>
          <button className="preview-action" type="button" onClick={onClose} title="Close preview">×</button>
        </div>
      </header>
      {showTabs && (
        <nav className="preview-tabs" aria-label="PDF preview mode">
          <button type="button" className={tab==="raw"?"active":""} onClick={()=>setTab("raw")}>原文件</button>
          <button type="button" className={tab==="parsed"?"active":""} onClick={()=>setTab("parsed")}>解析文本</button>
        </nav>
      )}
      <div className={"preview-body"+(isImg?" image":"")}>
        {isImg
          ? <img src={rawUrl} alt={att.filename}/>
          : isPdf
            ? (showTabs && tab === "parsed" ? <ParsedPreview att={att} ownerId={ownerId} ownerType={ownerType}/>
               : <iframe src={rawUrl+"#toolbar=1&navpanes=0"} title={att.filename}></iframe>)
            : hasParsed
              ? <ParsedPreview att={att} ownerId={ownerId} ownerType={ownerType}/>
              : <a href={rawUrl} target="_blank" rel="noreferrer">Download {att.filename}</a>}
      </div>
    </aside>
  );
}

function SettingsDialog({ onClose, theme, setTheme }) {
  const [tab, setTab] = useState("models");
  const tabs = [
    {id:"models", num:"01", label:"Models"},
    {id:"runtime", num:"02", label:"Runtime"},
    {id:"personalize", num:"03", label:"Personalize"},
    {id:"ui", num:"04", label:"UI"},
  ];
  return (
    <div className="overlay settings-overlay" onClick={e => { if (e.target===e.currentTarget) onClose(); }}>
      <div className="settings-dialog">
        <div className="settings-head">
          <div className="title">Settings</div>
          <button className="close" onClick={onClose}>×</button>
        </div>
        <div className="settings-body">
          <div className="settings-tabs">
            {tabs.map(t => (
              <button key={t.id} className={"settings-tab" + (tab===t.id?" active":"")} onClick={()=>setTab(t.id)}>
                <span className="tab-num">{t.num}</span>{t.label}
              </button>
            ))}
          </div>
          <div className="settings-content">
            {tab==="models" && <ModelsTab/>}
            {tab==="runtime" && <RuntimeTab/>}
            {tab==="personalize" && <PersonalizeTab/>}
            {tab==="ui" && <UITab theme={theme} setTheme={setTheme}/>}
          </div>
        </div>
      </div>
    </div>
  );
}
/* ── Conversation dialogs ────────────────────────────────────────── */
function RenameDialog({ item, mode, onRename, onClose }) {
  const [name, setName] = useState(item ? item.title : "");
  const ownerId = contextId(item, mode);
  const ref = useRef(null);
  useEffect(() => { if (ref.current) ref.current.focus(); }, []);
  return (
    <div className="overlay" onClick={e => { if (e.target===e.currentTarget) onClose(); }}>
      <div className="dialog">
        <div className="dialog-title">Rename {mode === "chat" ? "Chat" : "Session"}</div>
        <input ref={ref} value={name} onChange={e => setName(e.target.value)}
               onKeyDown={e => { if (e.key==="Enter" && name.trim()) { onRename(ownerId, name.trim()); onClose(); } }} />
        <div className="dialog-row">
          <button className="dialog-cancel" onClick={onClose}>Cancel</button>
          <button className="dialog-confirm" onClick={() => { onRename(ownerId, name.trim()); onClose(); }}
                  disabled={!name.trim() || name.trim() === item?.title}>Confirm</button>
        </div>
      </div>
    </div>);}

function NewChatDialog({ onCreate, onClose }) {
  const [name, setName] = useState("New Chat");
  const [creating, setCreating] = useState(false);
  const ref = useRef(null);
  useEffect(() => { if (ref.current) { ref.current.focus(); ref.current.select(); } }, []);
  const create = async () => {
    if (!name.trim() || creating) return;
    setCreating(true);
    try { await onCreate(name.trim()); onClose(); }
    finally { setCreating(false); }
  };
  return (
    <div className="overlay" onClick={e => { if (e.target===e.currentTarget) onClose(); }}>
      <div className="dialog chat-dialog">
        <div className="chat-dialog-kicker">ZERO WORKSPACE</div>
        <div className="dialog-title">Start a Chat</div>
        <p className="chat-dialog-copy">A persistent conversation with attachments and Shuiyuan access only.</p>
        <input ref={ref} value={name} onChange={e => setName(e.target.value)}
          onKeyDown={e => { if (e.key==="Enter") create(); }} />
        <div className="dialog-row">
          <button className="dialog-cancel" onClick={onClose}>Cancel</button>
          <button className="dialog-confirm" onClick={create} disabled={!name.trim() || creating}>
            {creating ? "Creating…" : "Create Chat"}
          </button>
        </div>
      </div>
    </div>);}

/* ── Workspace dialog (session creation requires a workspace) ─────── */
function WorkspaceDialog({ onClose, createSession, initialPath, initialTitle }) {
  const [path, setPath] = useState(initialPath || "");
  const [title, setTitle] = useState(initialTitle || "New Session");
  const [val, setVal] = useState(null);
  const [checking, setChecking] = useState(false);
  const [creating, setCreating] = useState(false);
  const [err, setErr] = useState("");
  const [completions, setCompletions] = useState([]);
  const [compIdx, setCompIdx] = useState(-1);
  const inputRef = useRef(null);
  const popupRef = useRef(null);
  const compTimer = useRef(null);
  useEffect(() => { if (inputRef.current) inputRef.current.focus(); }, []);
  useEffect(() => { if (initialPath) validate(initialPath); /* mount only */ }, []);

  /* Close popup on outside click */
  useEffect(() => {
    const h = (e) => {
      if (popupRef.current && !popupRef.current.contains(e.target)
          && inputRef.current && !inputRef.current.contains(e.target))
        setCompletions([]);
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);

  const validate = async (p) => {
    if (!p.trim()) { setVal(null); return; }
    setChecking(true);
    try {
      const r = await fetch(API+"/workspace/validate?path="+encodeURIComponent(p));
      setVal(await r.json());
    } catch(e) { setVal(null); }
    setChecking(false);
  };

  const fetchCompletions = async (v) => {
    if (!v.trim()) { setCompletions([]); return; }
    try {
      const r = await fetch(API+"/workspace/list?prefix="+encodeURIComponent(v));
      if (!r.ok) { setCompletions([]); return; }
      const data = await r.json();
      setCompletions(Array.isArray(data) ? data : []);
    } catch(e) { setCompletions([]); }
  };

  const scheduleComplete = (v) => {
    if (compTimer.current) clearTimeout(compTimer.current);
    setCompIdx(-1);
    compTimer.current = setTimeout(() => fetchCompletions(v), 150);
  };

  const pickCompletion = (item) => {
    setCompletions([]);
    setCompIdx(-1);
    setPath(item.path);
    setVal(null);
    setErr("");
    setTimeout(() => validate(item.path), 50);
  };

  const create = async () => {
    if (!val || !val.valid) { setErr("Choose an existing directory first."); return; }
    setCreating(true); setErr("");
    try {
      await createSession(val.resolved, title.trim()||"New Session");
      onClose();
    } catch(e) { setErr(e.message || "Couldn't create the session."); }
    setCreating(false);
  };

  return (
    <div className="overlay" onClick={e=>{if(e.target===e.currentTarget) onClose();}}>
      <div className="dialog ws-dialog">
        <div className="dialog-title">Select Workspace</div>
        <div className="ws-thesis">Where does this session live?</div>
        <div className="settings-field" style={{position:"relative"}}>
          <label>Workspace directory — absolute path</label>
          <input ref={inputRef} value={path} spellCheck={false}
                 onChange={e=>{setPath(e.target.value); setVal(null); setErr(""); scheduleComplete(e.target.value);}}
                 onBlur={()=>{ /* defer so pickCompletion (mousedown) runs first and updates path */ setTimeout(() => validate(path), 80); }}
                 onKeyDown={e=>{
                   if (completions.length) {
                     if (e.key === "ArrowDown") { e.preventDefault(); setCompIdx(i => Math.min(i+1, completions.length-1)); return; }
                     if (e.key === "ArrowUp") { e.preventDefault(); setCompIdx(i => Math.max(i-1, -1)); return; }
                     if (e.key === "Tab") { e.preventDefault(); pickCompletion(compIdx>=0 ? completions[compIdx] : completions[0]); return; }
                     if (e.key === "Escape") { setCompletions([]); setCompIdx(-1); return; }
                   }
                   if (e.key === "Enter") { if (val && val.valid) { create(); } else { validate(path); } }
                 }}
                 placeholder="/home/you/project/backend"
                 className={"ws-input"+(val?(val.valid?" ws-valid":" ws-invalid"):"")}/>
          {completions.length > 0 && (
            <div className="ws-complete" ref={popupRef}>
              {completions.map((c, i) => (
                <div key={i} className={"ws-comp-item"+(i===compIdx?" active":"")}
                     onMouseDown={e=>{e.preventDefault(); pickCompletion(c);}}>
                  <span className="ws-comp-icon">📁</span>
                  <span className="ws-comp-name">{c.name}</span>
                  <span className="ws-comp-path">{c.path}</span>
                </div>
              ))}
            </div>
          )}
        </div>
        <div className="ws-validation">
          {checking ? <span className="ws-checking">Checking…</span>
           : val && val.valid ? <span className="ws-ok">✓ exists · directory <span className="ws-resolved">{val.resolved}</span></span>
           : val ? <span className="ws-err">Not an existing directory. Pick a real folder on this machine.</span>
           : <span className="ws-hint">The agent reads and writes files in this folder. It can't be changed later.</span>}
        </div>
        <div className="settings-field">
          <label>Session title</label>
          <input value={title} onChange={e=>setTitle(e.target.value)} placeholder="New Session"/>
        </div>
        {err && <div className="ws-validation"><span className="ws-err">{err}</span></div>}
        <div className="dialog-row">
          <button className="dialog-cancel" onClick={onClose}>Cancel</button>
          <button className="dialog-confirm" onClick={create} disabled={creating || !(val && val.valid)}>{creating?"Creating…":"Create Session"}</button>
        </div>
      </div>
    </div>
  );
}

/* ── Slash command completion popup ─────────────────────────────── */
function CommandPopup({items, selected, onSelect, popupRef}) {
  if (!items || items.length === 0) return null;
  return (
    <div className="cmd-popup" ref={popupRef}>
      {items.map((it, i) => (
        <div key={i} className={"cmd-item"+(i===selected?" active":"")} onClick={()=>onSelect(i)}>
          <span className="cmd-label">{it.label}</span>
          {it.detail ? <span className="cmd-detail">{it.detail}</span> : null}
        </div>
      ))}
    </div>
  );
}

/* ── App ──────────────────────────────────────────────────────────── */
function App() {
  const [mode, setModeState] = useState(() => localStorage.getItem("sjtuclaw-context-mode") === "chat" ? "chat" : "session");
  const [sessions, setSessions] = useState([]);
  const [chats, setChats] = useState([]);
  const [currentByMode, setCurrentByMode] = useState({session:"", chat:""});
  const currentId = currentByMode[mode] || "";
  const currentKey = ownerKey(mode, currentId);
  const [runsByOwner, setRunsByOwner] = useState({});
  const currentRun = runsByOwner[currentKey] || null;
  const pendingApproval = currentRun?.pendingApproval || null;
  const loading = !!currentRun;
  const streaming = currentRun?.status === "streaming";
  const [messages, dispatchMsg] = useReducer(msgReducer, []);
  // Textarea is UNCONTROLLED: React must not own its value, otherwise during
  // IME composition a streaming/upload re-render triggers updateWrapper to
  // reset node.value back to stale state, killing the fcitx5 candidate.
  const [hasText, setHasText] = useState(false);
  const taRef = useRef(null);
  const [attachments, setAttachments] = useState([]);
  const [toast, setToast] = useState("");
  const [rejecting, setRejecting] = useState(false); // reject form expanded?
  const [rejectDraft, setRejectDraft] = useState(""); // user's reject reason
  const [permMode, setPermMode] = useState("ask"); // permission mode (Phase 2)
  const [notice, setNotice] = useState(""); // positive transient toast (auto-approved, rule added)
  const [permTimeout, setPermTimeout] = useState(300); // approval timeout (s), from /permissions (Phase 3)
  const [approvalCountdown, setApprovalCountdown] = useState(0); // live countdown for the pending banner
  const [showHistory, setShowHistory] = useState(false); // approval history panel (Phase 3)
  const [history, setHistory] = useState([]); // approvals from GET /approvals
  const [showTasks, setShowTasks] = useState(false); // scheduler task panel
  const [tasks, setTasks] = useState([]);
  const [taskDraft, setTaskDraft] = useState(defaultTaskDraft);
  const [taskRuns, setTaskRuns] = useState({}); // task_id -> runs[] (expanded)
  const [ctxMenu, setCtxMenu] = useState(null); // { ownerId, mode, x, y } or null
  const [renameTarget, setRenameTarget] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  const [showWorkspace, setShowWorkspace] = useState(false);
  const [showNewChat, setShowNewChat] = useState(false);
  const [previewAtt, setPreviewAtt] = useState(null);
  const [theme, setThemeState] = useState(() => normalizeTheme(localStorage.getItem("sjtuclaw-theme")));
  const [dropActive, setDropActive] = useState(false);
  const [uploading, setUploading] = useState(0); // 0=done, 0-100=percent
  const convRef = useRef(null);
  const composingRef = useRef(false);
  const menuRef = useRef(null);
  const dropCounter = useRef(0);
  const taskStatusRef = useRef({});
  const taskRefreshPendingRef = useRef(false);
  const currentKeyRef = useRef(currentKey);
  const [cmd, setCmd] = useState({open:false, items:[], replaceFrom:0, selected:0});
  const [wsInit, setWsInit] = useState(null); // {path, name} prefill for the WorkspaceDialog
  const cmdTimer = useRef(null);
  const cmdPopupRef = useRef(null);
  const dispatchingRef = useRef(false); // re-entry guard for slash dispatch (across the async boundary)

  useEffect(() => { loadSessions(); loadChats(); loadPermissions(); }, []);
  // On first load, auto-select the most recently updated session so the
  // previous conversation history is shown (and scrolled to the end).
  useEffect(() => {
    const items = mode === "chat" ? chats : sessions;
    if (currentId || items.length === 0) return;
    const last = items.slice().sort(
      (a, b) => String(b.updated_at || "").localeCompare(String(a.updated_at || "")),
    )[0];
    const id = contextId(last, mode);
    if (id) switchContext(id, mode);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessions, chats, currentId, mode]);
  // Apply theme on mount + persist to localStorage
  const setTheme = useCallback((t) => {
    const next = normalizeTheme(t);
    setThemeState(next);
    localStorage.setItem("sjtuclaw-theme", next);
    document.documentElement.setAttribute("data-theme", next);
  }, []);
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.style.colorScheme = THEMES.find(t => t.id === theme)?.tone || "dark";
  }, [theme]);
  useEffect(() => {
    const el = convRef.current;
    if (!el) return;
    if (!currentId && messages.length === 0) {
      el.scrollTop = 0;
      return;
    }
    // Defer one frame so newly loaded/streamed messages are laid out before
    // scrolling to the end of the last conversation.
    const raf = requestAnimationFrame(() => { el.scrollTop = el.scrollHeight; });
    return () => cancelAnimationFrame(raf);
  }, [messages, loading, streaming, currentId]);
  useEffect(() => {
    if (!ctxMenu) return;
    const h = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) setCtxMenu(null); };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [ctxMenu]);

  const flash = useCallback((msg) => { setToast(msg); setTimeout(() => setToast(""), 4500); }, []);
  const showNotice = useCallback((msg) => { setNotice(msg); setTimeout(() => setNotice(""), 4500); }, []);
  const setOwnerRun = useCallback((key, patch) => {
    if (!key) return;
    setRunsByOwner(prev => {
      const existing = prev[key] || {};
      return {...prev, [key]: {...existing, ...patch}};
    });
  }, []);
  const clearOwnerRun = useCallback((key) => {
    if (!key) return;
    setRunsByOwner(prev => {
      if (!prev[key]) return prev;
      const next = {...prev};
      delete next[key];
      return next;
    });
  }, []);

  useEffect(() => {
    currentKeyRef.current = currentKey;
  }, [currentKey]);

  // Phase 3: live countdown for the pending approval banner. At 0 the server
  // has expired the request (waitForDecision returns 'expired'), so clear the
  // stale banner and tell the user - otherwise they'd approve an approval the
  // runtime already gave up on.
  useEffect(() => {
    if (!pendingApproval) { setApprovalCountdown(0); return; }
    const approvalKey = currentKey;
    const approvalId = pendingApproval.approval_id;
    let remaining = permTimeout || 300;
    setApprovalCountdown(remaining);
    const id = setInterval(() => {
      remaining -= 1;
      setApprovalCountdown(remaining);
      if (remaining <= 0) {
        clearInterval(id);
        setRunsByOwner(prev => {
          const run = prev[approvalKey];
          if (!run || run.pendingApproval?.approval_id !== approvalId) return prev;
          return {...prev, [approvalKey]: {...run, pendingApproval:null, status:"streaming"}};
        });
        setRejecting(false);
        setRejectDraft("");
        showNotice("Approval timed out - claw was told it expired.");
      }
    }, 1000);
    return () => clearInterval(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [currentKey, pendingApproval, permTimeout, showNotice]);

  // Mirror of ApprovalManager._signature: the string an allow/deny rule pattern
  // is matched against (Phase 2 "always allow" derives an exact-match pattern).
  const signatureFor = (toolName, args) => {
    const a = args || {};
    if (toolName === "run_command") return a.command || "";
    if (toolName === "create_file" || toolName === "overwrite_file" || toolName === "edit_file") return a.path || "";
    if (toolName === "copy_attachment_to_workspace") return a.target_path || "";
    if (toolName === "new_shell") return a.cwd || "";
    if (toolName === "select_skill") return a.skill_name || "";
    return "";
  };

  // api must be declared before every useCallback that lists it as a dependency
  // (loadPermissions, openHistory, openTasks, createTask, ...). const is in TDZ
  // until its declaration, so a forward reference in a deps array throws at the
  // first render. It has no deps of its own, so it is safe to hoist here.
  const api = useCallback(async (path, opts) => {
    const r = await fetch(API + path, opts);
    if (!r.ok) throw new Error(`Request failed (${r.status})`);
    return r.json();
  }, []);

  const loadPermissions = useCallback(async () => {
    try {
      const d = await api("/permissions");
      if (d && typeof d.timeout_seconds === "number") setPermTimeout(d.timeout_seconds);
    } catch (e) { /* permissions optional; ignore */ }
  }, [api]);

  const restorePermissionMode = useCallback(async () => {
    if (!currentId) {
      setPermMode("ask");
      return;
    }
    const base = mode === "chat" ? "/chats/" : "/sessions/";
    try {
      const item = await api(base + currentId);
      setPermMode(item.approval_mode || "ask");
    } catch (e) {
      setPermMode("ask");
    }
  }, [api, currentId, mode]);

  const openHistory = useCallback(async () => {
    setShowHistory(true);
    try { const d = await api("/approvals"); setHistory(Array.isArray(d) ? d : []); }
    catch (e) { setHistory([]); }
  }, [api]);

  // ── Scheduled tasks (scheduler via Gateway /tasks) ──────────────────────
  const openTasks = useCallback(async () => {
    setShowTasks(true);
    const qs = taskFilterQuery(mode, currentId);
    try { const d = await api("/tasks"+qs); setTasks(Array.isArray(d) ? d : []); }
    catch (e) { setTasks([]); }
  }, [api, currentId, mode]);

  const createTask = useCallback(async () => {
    if (!currentId) { flash("Tasks require an active Session or Chat."); return; }
    const d = taskDraft;
    if (!d.name.trim()) { flash("Task name is required."); return; }
    const body = {
      name: d.name.trim(),
      prompt: d.prompt.trim() || d.name.trim(),
    };
    if (mode === "chat") body.chat_id = currentId;
    else body.session_id = currentId;
    if (d.kind === "once") {
      if (!d.once_date || !d.once_time) { flash("Choose a date and time."); return; }
      const out = localDateTimeToIso(d.once_date, d.once_time);
      if (out.error) { flash(out.error); return; }
      body.run_at = out.iso;
    } else {
      const out = buildRecurringSchedule(d);
      if (out.error) { flash(out.error); return; }
      body.cron_expression = out.cron;
    }
    try {
      const r = await fetch(API+"/tasks", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
      if (!r.ok) { const e = await r.json().catch(()=>({})); flash("Create failed: "+(e.detail||r.status)); return; }
      setTaskDraft(defaultTaskDraft());
      await openTasks();
    } catch (e) { flash("Couldn't create the task."); }
  }, [currentId, taskDraft, flash, mode, openTasks]);

  const cancelTask = useCallback(async (tid) => {
    try { await fetch(API+"/tasks/"+tid, {method:"DELETE"}); await openTasks(); }
    catch (e) { flash("Couldn't cancel the task."); }
  }, [flash, openTasks]);

  const triggerTaskNow = useCallback(async (tid) => {
    try { await fetch(API+"/tasks/"+tid+"/trigger", {method:"POST"}); showNotice("Task triggered - run will appear in its history shortly."); }
    catch (e) { flash("Couldn't trigger the task."); }
  }, [flash, showNotice]);

  const toggleTaskRuns = useCallback(async (tid) => {
    if (taskRuns[tid]) { setTaskRuns(r => { const n={...r}; delete n[tid]; return n; }); return; }
    try { const d = await api("/tasks/"+tid+"/runs"); setTaskRuns(r => ({...r, [tid]: Array.isArray(d)?d:[]})); }
    catch (e) { flash("Couldn't load run history."); }
  }, [api, taskRuns, flash]);

  const changeMode = useCallback(async (permMode) => {
    setPermMode(permMode);
    try {
      // Dispatch /approval <mode> so the backend command path is the single
      // source of truth (shared with the slash-command popup). Send the active
      // context (session_id + context_type) so the backend persists the mode
      // to the right session/chat (per-context approval mode).
      const r = await fetch(API+"/commands/dispatch", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({input:"/approval "+permMode, session_id:currentId||null, context_type:mode})});
      if (!r.ok) throw new Error("HTTP "+r.status);
      const outcome = await r.json();
      if (outcome.kind === "error") {
        flash(outcome.message || "Couldn't switch mode.");
        restorePermissionMode();
      }
    } catch(e) {
      flash("Couldn't switch permission mode.");
      restorePermissionMode();
    }
  }, [flash, restorePermissionMode, currentId, mode]);

  const alwaysAllow = async () => {
    if (!pendingApproval) return;
    const {approval_id, tool_name, arguments: args} = pendingApproval;
    const pattern = signatureFor(tool_name, args);
    if (!pattern) { resolveApproval("approve"); return; } // nothing to pin a rule to
    try {
      await fetch(API+"/approvals/rules", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({kind:"allow", tool:tool_name, pattern, scope:"persistent"}),
      });
      showNotice(`Rule added: ${tool_name} "${pattern}" will auto-approve next time.`);
    } catch (e) { /* still approve below */ }
    resolveApproval("approve");
  };

  const resolveApproval = async (decision, reason) => {
    if (!pendingApproval) return;
    const aid = pendingApproval.approval_id;
    const key = currentKey;
    setRunsByOwner(prev => {
      const run = prev[key];
      if (!run || run.pendingApproval?.approval_id !== aid) return prev;
      return {...prev, [key]: {...run, pendingApproval:null, status:"streaming"}};
    });
    setRejecting(false);
    setRejectDraft("");
    try {
      await fetch(API+"/approvals/"+aid+"/"+decision, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify(decision === "reject" ? {reason: (reason||"").trim() || "rejected by user"} : {}),
      });
    } catch(e) { flash("Couldn't submit the approval decision."); }
  };

  const loadSessions = useCallback(async () => {
    try { const d=await api("/sessions"); if (Array.isArray(d)) setSessions(d); } catch (e) { flash("Couldn't reach the gateway."); }
  }, [api, flash]);

  const loadChats = useCallback(async () => {
    try { const d=await api("/chats"); if (Array.isArray(d)) setChats(d); } catch (e) { flash("Couldn't load chats."); }
  }, [api, flash]);

  const refreshMessages = useCallback(async (id, targetMode=mode) => {
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    try {
      const item=await api(base+id);
      if (currentKeyRef.current === ownerKey(targetMode, id)) {
        dispatchMsg({type:"set", msgs:Array.isArray(item.messages)?item.messages:[]});
      }
    }
    catch(e){}
  }, [api, mode]);

  useEffect(() => {
    if (!currentId) {
      taskStatusRef.current = {};
      return;
    }
    let cancelled = false;
    const pollTasks = async () => {
      try {
        const d = await api("/tasks"+taskFilterQuery(mode, currentId));
        if (cancelled) return;
        const list = Array.isArray(d) ? d : [];
        if (showTasks) setTasks(list);

        const prev = taskStatusRef.current || {};
        const next = {};
        let shouldRefreshMessages = false;
        for (const task of list) {
          const tid = task.task_id;
          const status = task.status || "waiting";
          next[tid] = status;
          const old = prev[tid];
          if (!old || old === status) continue;
          if (status === "queued") {
            showNotice(`Task queued: ${task.name}`);
          } else if (status === "running") {
            showNotice(`Task started: ${task.name}`);
          } else if (status === "completed") {
            showNotice(`Task completed: ${task.name}`);
            shouldRefreshMessages = true;
          } else if (status === "failed") {
            flash(`Task failed: ${task.name}`);
            shouldRefreshMessages = true;
          }
        }
        taskStatusRef.current = next;

        if (shouldRefreshMessages) {
          if (!loading && !streaming && !pendingApproval) {
            await refreshMessages(currentId, mode);
            if (mode === "chat") await loadChats();
            else await loadSessions();
          } else {
            taskRefreshPendingRef.current = true;
          }
        }
      } catch (e) {
        /* task polling is a convenience layer; keep the chat UI quiet on loss */
      }
    };
    pollTasks();
    const id = setInterval(pollTasks, 4000);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [
    api, currentId, mode, showTasks, loading, streaming, pendingApproval,
    refreshMessages, loadChats, loadSessions, showNotice, flash,
  ]);

  useEffect(() => {
    if (!taskRefreshPendingRef.current || loading || streaming || pendingApproval || !currentId) return;
    taskRefreshPendingRef.current = false;
    refreshMessages(currentId, mode);
    if (mode === "chat") loadChats();
    else loadSessions();
  }, [loading, streaming, pendingApproval, currentId, mode, refreshMessages, loadChats, loadSessions]);

  const startContext = useCallback(() => {
    if (mode === "chat") setShowNewChat(true);
    else { setWsInit(null); setShowWorkspace(true); }
  }, [mode]);

  const onSessionCreated = async (s) => {
    setSessions(p => [...p, s]);
    await switchContext(s.session_id, "session");
  };

  const switchContext = async (id, targetMode=mode) => {
    setCtxMenu(null);
    if (id === currentByMode[targetMode] && targetMode === mode) return;
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    // Defer setCurrentId until the session validates; a 404 (typo / stale id)
    // must leave the UI on the previous session, not a phantom one.
    try {
      const item = await api(base+id);
      setPreviewAtt(null);
      setModeState(targetMode);
      localStorage.setItem("sjtuclaw-context-mode", targetMode);
      setCurrentByMode(prev => ({...prev, [targetMode]: id}));
      setPermMode(item.approval_mode || "ask");
      setRejecting(false);
      setRejectDraft("");
      dispatchMsg({type:"set", msgs:Array.isArray(item.messages)?item.messages:[]});
      loadAttachments(id, targetMode);
    } catch(e) { flash(`Couldn't load this ${targetMode}.`); }
  };

  const changeContextMode = async (targetMode) => {
    if (targetMode === mode) return;
    setShowTasks(false);
    setPreviewAtt(null);
    setAttachments([]);
    setModeState(targetMode);
    localStorage.setItem("sjtuclaw-context-mode", targetMode);
    const items = targetMode === "chat" ? chats : sessions;
    let id = currentByMode[targetMode];
    if (!id && items.length) {
      const last = items.slice().sort(
        (a,b) => String(b.updated_at||"").localeCompare(String(a.updated_at||"")),
      )[0];
      id = contextId(last, targetMode);
    }
    if (id) await switchContext(id, targetMode);
    else {
      setPermMode("ask");
      setRejecting(false);
      setRejectDraft("");
      dispatchMsg({type:"set", msgs:[]});
    }
  };

  const renameContext = async (ownerId, newName, targetMode=mode) => {
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    try {
      await api(base+ownerId, { method:"PATCH", headers:{"Content-Type":"application/json"}, body:JSON.stringify({title:newName}) });
      if (targetMode === "chat") setChats(p => p.map(c => c.chat_id===ownerId ? {...c, title:newName} : c));
      else setSessions(p => p.map(s => s.session_id===ownerId ? {...s, title:newName} : s));
      setCtxMenu(null);
    } catch(e) { flash("Couldn't rename. The name might be taken."); }
  };

  const deleteContext = async (ownerId, targetMode=mode, ev) => {
    ev && ev.stopPropagation();
    setCtxMenu(null);
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    try {
      await api(base+ownerId, { method:"DELETE" });
      if (targetMode === "chat") setChats(p => p.filter(c => c.chat_id!==ownerId));
      else setSessions(p => p.filter(s => s.session_id!==ownerId));
      if (currentByMode[targetMode]===ownerId) {
        setCurrentByMode(prev => ({...prev, [targetMode]:""}));
        setPreviewAtt(null);
        setAttachments([]);
        setPermMode("ask");
        dispatchMsg({type:"set", msgs:[]});
      }
    } catch(e) { flash(`Couldn't delete that ${targetMode}.`); }
  };

  /* ── Session creation (shared by the dialog and /session new) ─────── */
  const createSession = async (workspace, title) => {
    const r = await fetch(API+"/sessions", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({workspace, title: title || "New Session"})});
    if (!r.ok) { let d={}; try{d=await r.json();}catch(e){} throw new Error(d.detail || ("HTTP "+r.status)); }
    const s = await r.json();
    await onSessionCreated(s);
    return s;
  };

  const createChat = async (title) => {
    const r = await fetch(API+"/chats", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({title: title || "New Chat"})});
    if (!r.ok) throw new Error("HTTP "+r.status);
    const chat = await r.json();
    setChats(p => [...p, chat]);
    await switchContext(chat.chat_id, "chat");
    return chat;
  };

  /* ── Slash commands (Runtime-owned: complete + dispatch via Gateway) ── */
  const scheduleComplete = (v) => {
    if (cmdTimer.current) clearTimeout(cmdTimer.current);
    if (mode === "chat") { setCmd({open:false, items:[], replaceFrom:0, selected:0}); return; }
    if (!v.startsWith("/")) { setCmd({open:false, items:[], replaceFrom:0, selected:0}); return; }
    cmdTimer.current = setTimeout(() => doComplete(v), 120);
  };
  const doComplete = async (v) => {
    try {
      const r = await fetch(API+"/commands/complete?input="+encodeURIComponent(v));
      if (!r.ok) return;
      const res = await r.json();
      if (!res.items || res.items.length === 0 || res.kind === "none") {
        setCmd({open:false, items:[], replaceFrom:0, selected:0});
      } else {
        setCmd({open:true, items:res.items, replaceFrom:res.replace_from||0, selected:0});
      }
    } catch(e) {}
  };
  const pickCmd = (i) => {
    const item = cmd.items[i]; if (!item) return;
    const v = taRef.current ? taRef.current.value : "";
    const nv = v.slice(0, cmd.replaceFrom) + item.insert;
    if (taRef.current) taRef.current.value = nv;
    setHasText(nv.trim().length > 0);
    scheduleComplete(nv);
    if (taRef.current) taRef.current.focus();
  };
  const dispatchSlashCommand = async (text) => {
    const commandName = text.trim().split(/\s+/, 1)[0].toLowerCase();
    if (mode === "chat" && commandName !== "/compact") {
      flash("Only /compact is available in Chat; other slash commands and skills require a Session.");
      return;
    }
    if (dispatchingRef.current) return;
    dispatchingRef.current = true;
    // Clear synchronously (like send) so a second Enter during the await reads
    // an empty textarea and short-circuits - prevents double-dispatch / double
    // /chat/stream for /skill <task>. Restored on error so input isn't lost.
    if (taRef.current) { taRef.current.value = ""; }
    setHasText(false);
    const restore = () => { if (taRef.current) { taRef.current.value = text; } setHasText(true); };
    try {
      const sid = currentId || null;
      let outcome;
      try {
        const r = await fetch(API+"/commands/dispatch", {
          method:"POST",
          headers:{"Content-Type":"application/json"},
          body:JSON.stringify({input:text, session_id:sid, context_type:mode}),
        });
        if (!r.ok) throw new Error("HTTP "+r.status);
        outcome = await r.json();
      } catch(e) { flash("Couldn't reach the command service."); restore(); return; }
      if (outcome.kind === "error") { flash(outcome.message || "Unknown command."); restore(); return; }
      if (outcome.kind === "result") {
        const r = outcome.result || {};
        const ik = r.intent_kind;
        // Stateless session intents are fulfilled server-side (IntentExecutor);
        // sync local state from the result.
        if (ik === "list_sessions") {
          await loadSessions();
        } else if (ik === "switch_session") {
          await switchContext(r.session_id, "session");
        } else if (ik === "rename_session") {
          await loadSessions();
        } else if (ik === "delete_session") {
          await loadSessions();
          if (r.session_id === currentByMode.session) {
            setCurrentByMode(prev => ({...prev, session:""}));
            setPreviewAtt(null);
            setAttachments([]);
            setPermMode("ask");
            dispatchMsg({type:"set", msgs:[]});
          }
        } else {
          if (currentId) loadAttachments(currentId, mode);  // /file etc. -> refresh chips
        }
        dispatchMsg({type:"add-cmd", result: r});
      } else if (outcome.kind === "intent" && outcome.intent) {
        const it = outcome.intent;
        if (it.kind === "skill_run") {
          // Run the task as a chat with the explicit skill loaded (§9.3 mode 1).
          if (!currentId) { flash("Start a session first."); restore(); return; }
          setCmd({open:false, items:[], replaceFrom:0, selected:0});
          send(it.task, it.skill_name);
          return;  // textarea already cleared; send owns the stream
        }
        if (it.kind === "exit") {
          // A web tab can't/shouldn't exit the server; tell the user to close it.
          flash("/exit is a CLI command. Close this tab to leave.");
          restore();
          return;
        }
        try {
          if (it.kind === "create_session") {
            if (it.workspace) { await createSession(it.workspace, it.name); }
            else { setWsInit({path:"", name: it.name || ""}); setShowWorkspace(true); }
          }
        } catch(e) {
          // Direct create failed (e.g. invalid workspace) -> fall back to the
          // dialog pre-filled so the user can fix it instead of losing input.
          if (it.kind === "create_session" && it.workspace) {
            setWsInit({path: it.workspace, name: it.name || ""}); setShowWorkspace(true);
          } else { flash(e.message || "Command failed."); }
        }
      }
      setCmd({open:false, items:[], replaceFrom:0, selected:0});
    } finally {
      dispatchingRef.current = false;
    }
  };
  const submitInput = () => {
    const v = taRef.current ? taRef.current.value : "";
    if (!v.trim()) return;
    if (loading || dispatchingRef.current) return;  // don't dispatch/send while a chat stream or command dispatch is active
    if (v.trim().startsWith("/") && mode === "session") dispatchSlashCommand(v);
    else send(v);
  };

  const loadAttachments = async (id, targetMode=mode) => {
    try { const d=await api("/attachments?"+ownerQuery(targetMode, id)); if (Array.isArray(d)) setAttachments(d); } catch(e) { setAttachments([]); }
  };

  /* ── Upload (click + drag-drop) ───────────────────────────────── */
  const uploadFile = useCallback((file, source) => {
    if (!file || !currentId) return;
    setUploading(1);
    const xhr = new XMLHttpRequest();
    const fd = new FormData();
    fd.append("file", file);
    xhr.upload.onprogress = (e) => { if (e.lengthComputable) setUploading(Math.round(100*e.loaded/e.lengthComputable)); };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const a=JSON.parse(xhr.responseText);
          setAttachments(p => [...p, a]);
          if (isNativePreview(a)) setPreviewAtt(a);
          dispatchMsg({type:"add-uploaded", attachment:a});
        } catch(e) {
          dispatchMsg({type:"add-uploaded", filename:file.name});
        }
        setUploading(0);
      } else { flash("Upload failed."); setUploading(0); }
    };
    xhr.onerror = () => { flash("Upload failed."); setUploading(0); };
    xhr.open("POST", API+"/attachments?"+ownerQuery(mode, currentId)+"&source="+encodeURIComponent(source||"web_upload"));
    xhr.send(fd);
    if (taRef.current) taRef.current.focus();
  }, [currentId, flash, mode]);

  const onFileInput = (e) => { const f = e.target.files[0]; if (f) uploadFile(f, "web_upload"); e.target.value=""; };

  /* paste a file (e.g. screenshot / copied file) -> source=paste */
  const onPaste = useCallback((e) => {
    if (!currentId) return;
    const items = e.clipboardData && e.clipboardData.items;
    if (!items) return;
    for (const it of items) {
      if (it.kind === "file") {
        const f = it.getAsFile();
        if (f) uploadFile(f, "paste");
      }
    }
  }, [currentId, uploadFile]);

  /* drag-drop */
  const onDragOver = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    if (!currentId) return;
    e.dataTransfer.dropEffect = "copy";
    dropCounter.current++;
    if (dropCounter.current === 1) setDropActive(true);
  }, [currentId]);
  const onDragLeave = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    dropCounter.current--;
    if (dropCounter.current <= 0) { dropCounter.current = 0; setDropActive(false); }
  }, []);
  const onDrop = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    dropCounter.current = 0; setDropActive(false);
    if (!currentId) return;
    const files = Array.from(e.dataTransfer.files||[]);
    for (const f of files) uploadFile(f, "drag_drop");
  }, [currentId, uploadFile]);

  /* ── Abort ─────────────────────────────────────────────────────── */
  const abortChat = useCallback(async () => {
    if (!currentId || (!loading && !streaming && !pendingApproval)) return;
    try {
      await fetch(API+"/chat/abort", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(mode === "chat"
          ? {chat_id:currentId, context_type:"chat"}
          : {session_id:currentId, context_type:"session"}),
      });
    } catch(e) { /* fire-and-forget; the stream will end on its own */ }
  }, [currentId, loading, streaming, pendingApproval, mode]);

  /* ── Streaming send ────────────────────────────────────────────── */
  const send = async (text, skillName) => {
    if (!text || !text.trim()) return;
    const runMode = mode;
    const runOwnerId = currentId;
    const runKey = ownerKey(runMode, runOwnerId);
    if (!runOwnerId) { flash(`Create a ${runMode} first.`); return; }
    if (runsByOwner[runKey]) return;
    const body = text.trim();
    const isViewingRun = () => currentKeyRef.current === runKey;
    dispatchMsg({type:"add", msg:{type:"user", content:body}});
    dispatchMsg({type:"add", msg:{type:"assistant", content:""}}); // placeholder for streaming
    if (taRef.current) { taRef.current.value = ""; }
    setHasText(false);
    setOwnerRun(runKey, {status:"streaming", mode:runMode, ownerId:runOwnerId, pendingApproval:null, startedAt:Date.now()});
    try {
      const reqBody = runMode === "chat"
        ? {chat_id:runOwnerId, context_type:"chat", message:body, stream:true}
        : {session_id:runOwnerId, context_type:"session", message:body, stream:true};
      if (skillName) reqBody.skill = skillName;
      const resp = await fetch(API+"/chat/stream", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(reqBody),
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const reader = resp.body.getReader();
      for await (const ev of parseSSE(reader)) {
        if (ev.type === "text") {
          if (isViewingRun()) dispatchMsg({type:"widen", text:ev.text});
        } else if (ev.type === "tool_call") {
          if (isViewingRun()) dispatchMsg({type:"add-tool", tool_call_id:ev.tool_call_id, tool_name:ev.tool_name, arguments:ev.arguments});
        } else if (ev.type === "tool_result") {
          if (isViewingRun()) dispatchMsg({type:"add-result", tool_call_id:ev.tool_call_id, tool_name:ev.tool_name, result:ev.result, is_error:ev.is_error});
        } else if (ev.type === "done") {
          /* streaming complete */
        } else if (ev.type === "image") {
          if (isViewingRun()) {
            dispatchMsg({type:"add-image", attachment_id:ev.attachment_id, filename:ev.filename, mime_type:ev.mime_type});
            setAttachments(a => [...a, {attachment_id:ev.attachment_id, filename:ev.filename, mime_type:ev.mime_type, size:0}]);
          }
        } else if (ev.type === "error") {
          if (isViewingRun()) dispatchMsg({type:"add-error", content:ev.detail});
          else flash(`Background ${runMode} failed: ${ev.detail || "unknown error"}`);
        } else if (ev.type === "status" && String(ev.status||"").startsWith("Compacted")) {
          if (isViewingRun()) showNotice(ev.status);
        } else if (ev.type === "approval_required") {
          setOwnerRun(runKey, {
            status:"approval",
            mode:runMode,
            ownerId:runOwnerId,
            pendingApproval:{approval_id: ev.approval_id, tool_name: ev.tool_name, arguments: ev.arguments, risk_hint: ev.risk_hint || ""},
          });
        } else if (ev.type === "approval_auto_approved") {
          const label = ev.tool_name === "select_skill"
            ? `skill '${(ev.arguments||{}).skill_name||"?"}'`
            : ev.tool_name;
          if (isViewingRun()) showNotice(`✓ Auto-approved ${label} — ${ev.reason||"by rule/mode"}`);
        }
      }
      if (runMode === "chat") await loadChats();
      else await loadSessions();
    } catch(er) {
      if (isViewingRun()) dispatchMsg({type:"add-error", content:"Couldn't reach the agent. "+er.message});
      else flash(`Background ${runMode} failed: ${er.message}`);
    } finally {
      clearOwnerRun(runKey);
      if (isViewingRun()) await refreshMessages(runOwnerId, runMode);
    }
  };

  const onKey = (e) => {
    // During IME composition the browser fires keydown with isComposing=true
    // and/or keyCode===229. Do NOT send in that case — only compositionend
    // should commit the IME candidate.
    // Command popup navigation (only while a completion list is open).
    if (cmd.open && cmd.items.length) {
      if (e.key === "ArrowDown") { e.preventDefault(); setCmd(c => ({...c, selected:(c.selected+1)%c.items.length})); return; }
      if (e.key === "ArrowUp") { e.preventDefault(); setCmd(c => ({...c, selected:(c.selected-1+c.items.length)%c.items.length})); return; }
      if (e.key === "PageDown") {
        e.preventDefault();
        const el = cmdPopupRef.current;
        if (!el) return;
        const maxScroll = el.scrollHeight - el.clientHeight;
        if (el.scrollTop >= maxScroll - 2) {
          setCmd(c => ({...c, selected: c.items.length - 1}));
        } else {
          el.scrollTop = Math.min(el.scrollTop + el.clientHeight, maxScroll);
        }
        return;
      }
      if (e.key === "PageUp") {
        e.preventDefault();
        const el = cmdPopupRef.current;
        if (!el) return;
        if (el.scrollTop <= 0) {
          setCmd(c => ({...c, selected: 0}));
        } else {
          el.scrollTop = Math.max(el.scrollTop - el.clientHeight, 0);
        }
        return;
      }
      if (e.key === "Escape") { setCmd(c => ({...c, open:false})); return; }
      if (e.key === "Tab") { e.preventDefault(); pickCmd(cmd.selected); return; }
    }
    if (e.key === "Enter" && !e.shiftKey && !composingRef.current
        && !(e.nativeEvent && e.nativeEvent.isComposing)
        && e.keyCode !== 229) {
      e.preventDefault();
      submitInput();
    }
  };

  const showCtx = (ownerId, targetMode, ev) => {
    ev.stopPropagation();
    setCtxMenu({ ownerId, mode:targetMode, x:ev.clientX, y:ev.clientY });
  };

  const activeItems = mode === "chat" ? chats : sessions;
  const cur = activeItems.find(item => contextId(item, mode)===currentId) || null;
  const empty = messages.length===0 && !loading;
  const previewableAttachments = attachments.filter(isNativePreview);
  const schedulePreview = taskPreview(taskDraft);
  const isComposing = (e) => { if (e.type==="compositionstart") composingRef.current=true; else if (e.type==="compositionend") composingRef.current=false; };

  return (
    <>
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">
            <span className="brand-symbol" aria-hidden="true">
              <svg viewBox="0 0 32 32" fill="none"><path d="M8 8.5 15.5 16 8 23.5M24 8.5 16.5 16l7.5 7.5" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round"/><circle cx="16" cy="16" r="2.6" fill="currentColor"/></svg>
            </span>
            <span className="brand-copy"><strong>SJTUClaw</strong><small>{mode === "chat" ? "Conversation layer" : "Agent workspace"}</small></span>
          </span>
        </div>
        <div className="mode-switch" role="tablist" aria-label="Conversation mode">
          <button role="tab" aria-selected={mode==="chat"} className={mode==="chat"?"active":""}
            onClick={()=>changeContextMode("chat")}><span>Chat</span><small>Zero workspace</small></button>
          <button role="tab" aria-selected={mode==="session"} className={mode==="session"?"active":""}
            onClick={()=>changeContextMode("session")}><span>Session</span><small>Project tools</small></button>
        </div>
        <div className="side-top">
          <button className="side-btn settings" onClick={() => setShowSettings(true)}>Settings</button>
          <button className={"side-btn new-sess "+(mode==="chat"?"new-chat":"")} onClick={startContext}>
            Start a {mode === "chat" ? "Chat" : "Session"}
          </button>
        </div>
        <div className="drawer-label">{mode === "chat" ? "Chats" : "Sessions"} <span>{activeItems.length}</span></div>
        <div className="session-list">
          {activeItems.map(item => {
            const ownerId = contextId(item, mode);
            const wsName = item.workspace ? (item.workspace.split("/").filter(Boolean).pop() || item.workspace) : "";
            const ownerRun = runsByOwner[ownerKey(mode, ownerId)];
            const runKind = ownerRun?.pendingApproval ? "approval" : ownerRun ? "running" : "";
            return (
            <div key={ownerId} className={"session context-item "+mode+(ownerId===currentId?" active":"")}
              onClick={()=>switchContext(ownerId, mode)} title={item.workspace||item.title}>
              <div className="session-meta">
                <span className="session-title">{item.title}</span>
                {mode === "chat"
                  ? <span className="session-ws chat-capability">◌ Shuiyuan · attachments</span>
                  : wsName && <span className="session-ws">📁 {wsName}</span>}
              </div>
              {ownerRun && <span className={"run-badge "+runKind}>{runKind === "approval" ? "Approval" : "Running"}</span>}
              <span className="session-id">{short(ownerId)}</span>
              <button className="more-btn" onClick={(e)=>showCtx(ownerId,mode,e)} title="More">⋯</button>
            </div>
            );
          })}
          {activeItems.length===0 && <div className="context-empty">No {mode === "chat" ? "chats" : "sessions"} yet.</div>}
        </div>
      </aside>

      {/* context menu */}
      {ctxMenu && (
        <div ref={menuRef} className="ctx-menu" style={{left:ctxMenu.x+"px",top:ctxMenu.y+"px"}}>
          <button className="ctx-item" onClick={()=>{
            const source = ctxMenu.mode === "chat" ? chats : sessions;
            setCtxMenu(null);
            setRenameTarget({item:source.find(x=>contextId(x,ctxMenu.mode)===ctxMenu.ownerId)||null, mode:ctxMenu.mode});
          }}>Rename</button>
          <button className="ctx-item danger" onClick={()=>deleteContext(ctxMenu.ownerId,ctxMenu.mode)}>Delete</button>
        </div>
      )}
      {renameTarget && renameTarget.item && <RenameDialog item={renameTarget.item} mode={renameTarget.mode}
        onRename={(id,name)=>renameContext(id,name,renameTarget.mode)} onClose={()=>setRenameTarget(null)}/>}
      {showNewChat && <NewChatDialog onCreate={createChat} onClose={()=>setShowNewChat(false)}/>}
      {showSettings && <SettingsDialog onClose={()=>setShowSettings(false)} theme={theme} setTheme={setTheme}/>}
      {showWorkspace && <WorkspaceDialog
        onClose={()=>{setShowWorkspace(false); setWsInit(null);}}
        createSession={createSession}
        initialPath={wsInit ? wsInit.path : ""}
        initialTitle={wsInit ? wsInit.name : ""}/>}

      <main className="main" onDragOver={onDragOver} onDragLeave={onDragLeave} onDrop={onDrop} onPaste={onPaste}>
        <div className="topbar">
          <div className="topbar-title">{cur ? cur.title : <span className="muted">No {mode} selected</span>}</div>
          <div className={"context-badge "+mode}>
            <span className="context-badge-dot"></span>
            <span>{mode === "chat" ? "Conversation" : "Workspace"}</span>
            <small>{mode === "chat" ? "Shuiyuan + attachments" : "Full agent tools"}</small>
          </div>
          {cur && cur.workspace && <div className="topbar-ws" title={cur.workspace}><span className="ws-glyph">📁</span><span className="ws-path">{cur.workspace}</span></div>}
          {previewableAttachments.length > 0 && (
            <button className={"files-btn"+(previewAtt?" active":"")} type="button"
              onClick={()=>setPreviewAtt(previewAtt ? null : previewableAttachments[previewableAttachments.length-1])}
              title={previewAtt ? "Close attachment preview" : "Preview PDF and images"}>
              <span className="files-btn-mark">⌑</span>
              <span>Files</span>
              <small>{previewableAttachments.length}</small>
            </button>
          )}
          <button className="theme-quick" onClick={() => {
            const current = THEMES.findIndex(t => t.id === theme);
            setTheme(THEMES[(current + 1) % THEMES.length].id);
          }} title="Switch studio theme">
            <span className="theme-quick-orbit" aria-hidden="true"><i></i><i></i></span>
            <span>{THEMES.find(t => t.id === theme)?.name || "Theme"}</span>
          </button>
          <div className={"status"+(loading?" working":"")+(toast?" error":"")}>
            <span className="status-dot"></span>
            {pendingApproval?"approval":streaming?"streaming":loading?"working":toast?"error":"idle"}
          </div>
          <select className="perm-mode" value={permMode} onChange={e=>changeMode(e.target.value)}
                  title="Permission mode: how write/shell tools are approved">
            <option value="ask">ask</option>
            <option value="accept_edits">accept edits</option>
            <option value="plan">plan</option>
            <option value="full">full</option>
          </select>
          <button className="hist-btn" onClick={openHistory} title="Approval history">Approvals</button>
          <button className="hist-btn" onClick={openTasks} title="Scheduled tasks">Tasks</button>
        </div>
        <div className={"workspace-stage"+(previewAtt?" has-preview":"")}>
          <div className="conversation" ref={convRef}>
            <div className={"drop-zone"+(dropActive?" active":"")}>Drop Files Here &mdash; stored only in this {mode}</div>
            {!currentId && empty ? (mode === "chat" ? <ChatHero/> : <Hero onStart={startContext}/>) : empty ? <div className="empty-mini">{mode === "chat" ? "Start a conversation. Project files and shell stay out of reach." : "Send a message to start working with the agent."}</div> : (
              <>
                {groupToolRuns(messages.filter(m => m && m.type)).map((m,i,grouped) => {
                  const isLast = i===grouped.length-1;
                  const s = streaming && isLast && m.type==="assistant";
                  if (m.type === "tool_group") return <ToolGroup key={i} group={m}/>;
                  return <Step key={i} msg={m} streaming={s} ownerId={currentId} ownerType={mode} onPreviewImage={setPreviewAtt}/>;
                })}
                {loading && !streaming && !pendingApproval && <Pending/>}
              </>
            )}
          </div>
          {previewAtt && <AttachmentPreviewPanel att={previewAtt} attachments={attachments}
            ownerId={currentId} ownerType={mode} onSelect={setPreviewAtt} onClose={()=>setPreviewAtt(null)}/>}
        </div>
        <div className="composer">
          {cmd.open && cmd.items.length>0 && (
            <CommandPopup items={cmd.items} selected={cmd.selected} onSelect={pickCmd} popupRef={cmdPopupRef}/>
          )}
          {uploading>0 && <div className="upload-progress"><div className="upload-progress-fill" style={{transform:`scaleX(${uploading/100})`}}></div></div>}
          <div className="composer-row">
            <textarea ref={taRef} defaultValue=""
                      onChange={e => { setHasText(e.target.value.trim().length > 0); scheduleComplete(e.target.value); }}
                      onKeyDown={onKey} onCompositionStart={isComposing} onCompositionEnd={isComposing}
                      placeholder={currentId
                        ? (mode === "chat" ? "Write a message… attachments and Shuiyuan are available" : "Describe what you need done…  ·  type / for commands")
                        : (mode === "chat" ? "Start a Chat to begin a workspace-free conversation" : "Type / for commands (e.g. /session new)")}
                      rows={1}/>
            <label className="attach-btn" title="Attach a file">
              <span>📎</span>
              <input type="file" onChange={onFileInput} disabled={!currentId}/>
            </label>
            <button className={"send-btn"+(loading||streaming||pendingApproval?" running":"")}
                    onClick={loading||streaming||pendingApproval ? abortChat : submitInput}
                    disabled={!currentId || ((loading||streaming||!!pendingApproval) ? false : !hasText)}
                    title={loading||streaming?"Click to abort…":pendingApproval?"Click to abort (waiting for approval)":"Send message"}>
              {loading||streaming||pendingApproval ? "■" : "↑"}
            </button>
          </div>
          <div className="composer-hint">{mode === "chat"
            ? "attachments + Shuiyuan · no workspace · no shell · enter to send"
            : "type / for commands · tab to complete · enter to send · shift+enter for a new line"}</div>
        </div>
      </main>
      {toast && <div className="toast">{toast}</div>}
      {notice && <div className="toast toast-ok">{notice}</div>}
      {pendingApproval && (
        <div className="approval-banner">
          <div className="ab-text">
            <div className="ab-head">
              <span className="ab-tool">🔧 {pendingApproval.tool_name === "select_skill"
                ? `Skill '${(pendingApproval.arguments||{}).skill_name || "?"}'`
                : pendingApproval.tool_name}</span> needs approval
              {approvalCountdown > 0 &&
                <span className="ab-countdown" title="Time left before this request expires">⏱ {approvalCountdown}s</span>}
            </div>
            <ApprovalDetails tool_name={pendingApproval.tool_name}
              arguments={pendingApproval.arguments} riskHint={pendingApproval.risk_hint} />
          </div>
          {rejecting ? (
            <div className="ab-reject-form">
              <input className="ab-reason" placeholder="Why reject? (shown to claw)" value={rejectDraft}
                onChange={(e)=>setRejectDraft(e.target.value)}
                onKeyDown={(e)=>{ if(e.key==="Enter"){e.preventDefault(); resolveApproval("reject", rejectDraft);} if(e.key==="Escape"){setRejecting(false); setRejectDraft("");} }}
                autoFocus />
              <button className="ab-confirm-reject" onClick={()=>resolveApproval("reject", rejectDraft)}>Confirm</button>
              <button className="ab-cancel" onClick={()=>{setRejecting(false); setRejectDraft("");}}>Cancel</button>
            </div>
          ) : (
            <div className="ab-actions">
              {signatureFor(pendingApproval.tool_name, pendingApproval.arguments) &&
                <button className="ab-always" onClick={alwaysAllow}
                        title={"Always allow this exact " + pendingApproval.tool_name + " (adds a persistent rule)"}>Always allow</button>}
              <button className="ab-approve" onClick={()=>resolveApproval("approve")}>Approve</button>
              <button className="ab-reject" onClick={()=>setRejecting(true)}>Reject</button>
            </div>
          )}
        </div>
      )}
      {showHistory && (
        <div className="hist-overlay" onClick={()=>setShowHistory(false)}>
          <div className="hist-panel" onClick={e=>e.stopPropagation()}>
            <div className="hist-head">
              <span>Approval history</span>
              <button className="hist-refresh" onClick={openHistory} title="Refresh">↻</button>
              <button className="hist-close" onClick={()=>setShowHistory(false)}>✕</button>
            </div>
            <div className="hist-list">
              {history.length === 0 && <div className="hist-empty">No approvals yet.</div>}
              {history.slice().sort((a,b)=>String(b.created_at||"").localeCompare(String(a.created_at||""))).map(h => (
                <div className={"hist-row st-"+(h.status||"pending")} key={h.approval_id}>
                  <div className="hist-row-top">
                    <span className="hist-tool">{h.tool_name === "select_skill" ? `skill '${(h.arguments||{}).skill_name||"?"}'` : h.tool_name}</span>
                    <span className={"hist-status st-"+(h.status||"pending")}>{h.status}</span>
                  </div>
                  <div className="hist-meta">{fmtTime(h.created_at)} · {h.resolved_by || "pending"}</div>
                  {h.reason && <div className="hist-reason">{h.reason}</div>}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
      {showTasks && (
        <div className="hist-overlay" onClick={()=>setShowTasks(false)}>
          <div className="hist-panel tasks-panel" onClick={e=>e.stopPropagation()}>
            <div className="hist-head">
              <span>Scheduled tasks</span>
              <button className="hist-refresh" onClick={openTasks} title="Refresh">↻</button>
              <button className="hist-close" onClick={()=>setShowTasks(false)}>✕</button>
            </div>
            <div className="hist-list">
              {/* Create form */}
              <div className="task-create">
                <div className="task-create-inner">
                  <div className="task-create-top">
                    <div>
                      <div className="task-kicker">Schedule composer</div>
                      <div className="task-title">Create a timed run</div>
                    </div>
                    <div className="task-toggle" role="tablist" aria-label="Task schedule kind">
                      <button type="button" className={taskDraft.kind==="once"?"active":""}
                        onClick={()=>setTaskDraft(d=>({...d, kind:"once"}))}>One-shot</button>
                      <button type="button" className={taskDraft.kind==="recurring"?"active":""}
                        onClick={()=>setTaskDraft(d=>({...d, kind:"recurring"}))}>Recurring</button>
                    </div>
                  </div>
                  <div className="task-fields">
                    <label className="task-field wide">
                      <span>Task name</span>
                      <input className="task-input" placeholder="Morning Canvas digest" value={taskDraft.name}
                        onChange={e=>setTaskDraft(d=>({...d, name:e.target.value}))} />
                    </label>
                    <label className="task-field wide">
                      <span>Prompt</span>
                      <input className="task-input" placeholder="What should claw do when this fires?" value={taskDraft.prompt}
                        onChange={e=>setTaskDraft(d=>({...d, prompt:e.target.value}))} />
                    </label>
                  </div>
                  {taskDraft.kind === "once" ? (
                    <div className="task-once">
                      <div className="task-grid two">
                        <label className="task-field">
                          <span>Date</span>
                          <input className="task-input" type="date" value={taskDraft.once_date}
                            onChange={e=>setTaskDraft(d=>({...d, once_date:e.target.value}))} />
                        </label>
                        <label className="task-field">
                          <span>Time</span>
                          <input className="task-input" type="time" value={taskDraft.once_time}
                            onChange={e=>setTaskDraft(d=>({...d, once_time:e.target.value}))} />
                        </label>
                      </div>
                      <div className="task-quick">
                        {[
                          ["hour", "In 1 hour"],
                          ["today", "Later today"],
                          ["tonight", "Tonight"],
                          ["tomorrow", "Tomorrow 09:00"],
                        ].map(([preset, label]) => (
                          <button type="button" key={preset} onClick={()=>setTaskDraft(d=>({...d, ...presetOnceTime(preset)}))}>{label}</button>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <div className="task-recurring">
                      <div className="task-grid two">
                        <label className="task-field">
                          <span>Repeat</span>
                          <select className="task-kind" value={taskDraft.repeat_mode}
                            onChange={e=>setTaskDraft(d=>({...d, repeat_mode:e.target.value}))}>
                            <option value="minutes">Every N minutes</option>
                            <option value="hours">Every N hours</option>
                            <option value="daily">Daily</option>
                            <option value="weekdays">Weekdays</option>
                            <option value="weekly">Weekly</option>
                            <option value="monthly">Monthly</option>
                            <option value="advanced">Advanced cron</option>
                          </select>
                        </label>
                        {(taskDraft.repeat_mode === "minutes" || taskDraft.repeat_mode === "hours") && (
                          <label className="task-field">
                            <span>Every</span>
                            <input className="task-input" type="number" min="1"
                              max={taskDraft.repeat_mode === "minutes" ? "59" : "23"}
                              value={taskDraft.interval}
                              onChange={e=>setTaskDraft(d=>({...d, interval:e.target.value}))} />
                          </label>
                        )}
                        {(taskDraft.repeat_mode === "daily" || taskDraft.repeat_mode === "weekdays") && (
                          <label className="task-field">
                            <span>At</span>
                            <input className="task-input" type="time" value={taskDraft.daily_time}
                              onChange={e=>setTaskDraft(d=>({...d, daily_time:e.target.value}))} />
                          </label>
                        )}
                        {taskDraft.repeat_mode === "monthly" && (
                          <>
                            <label className="task-field">
                              <span>Day</span>
                              <input className="task-input" type="number" min="1" max="31" value={taskDraft.monthly_day}
                                onChange={e=>setTaskDraft(d=>({...d, monthly_day:e.target.value}))} />
                            </label>
                            <label className="task-field">
                              <span>At</span>
                              <input className="task-input" type="time" value={taskDraft.monthly_time}
                                onChange={e=>setTaskDraft(d=>({...d, monthly_time:e.target.value}))} />
                            </label>
                          </>
                        )}
                        {taskDraft.repeat_mode === "advanced" && (
                          <label className="task-field">
                            <span>Cron</span>
                            <input className="task-input" placeholder="*/15 * * * *" value={taskDraft.advanced_cron}
                              onChange={e=>setTaskDraft(d=>({...d, advanced_cron:e.target.value}))} />
                          </label>
                        )}
                      </div>
                      {taskDraft.repeat_mode === "weekly" && (
                        <>
                          <div className="task-weekdays">
                            {WEEKDAYS.map(day => {
                              const active = taskDraft.weekly_days.includes(day.value);
                              return <button type="button" key={day.value} className={active?"active":""}
                                onClick={()=>setTaskDraft(d=>{
                                  const curDays = Array.isArray(d.weekly_days) ? d.weekly_days : [];
                                  const next = curDays.includes(day.value)
                                    ? curDays.filter(v=>v!==day.value)
                                    : [...curDays, day.value];
                                  return {...d, weekly_days:next};
                                })}>{day.short}</button>;
                            })}
                          </div>
                          <label className="task-field compact">
                            <span>At</span>
                            <input className="task-input" type="time" value={taskDraft.weekly_time}
                              onChange={e=>setTaskDraft(d=>({...d, weekly_time:e.target.value}))} />
                          </label>
                        </>
                      )}
                    </div>
                  )}
                  <div className={"task-preview"+(schedulePreview.error?" error":"")+(schedulePreview.muted?" muted":"")}>
                    <span className="task-preview-dot"></span>
                    <span>{schedulePreview.text}</span>
                  </div>
                  <button className="task-create-btn" onClick={createTask}
                          disabled={!currentId}>
                    <span>Add task{!currentId ? " (choose a context)" : ""}</span>
                    <i aria-hidden="true">+</i>
                  </button>
                </div>
              </div>
              {/* Task list */}
              {tasks.length === 0 && <div className="hist-empty">No scheduled tasks yet.</div>}
              {tasks.map(t => (
                <div className={"hist-row st-"+(t.status||"waiting")} key={t.task_id}>
                  <div className="hist-row-top">
                    <span className="hist-tool">{t.name}</span>
                    <span className={"hist-status st-"+(t.status||"waiting")}>{t.status}</span>
                  </div>
                  <div className="hist-meta">
                    {describeTaskSchedule(t)}
                    {t.next_run_at && " · next: "+fmtTaskTime(t.next_run_at)}
                  </div>
                  <div className="hist-meta">{t.owner_type === "chat" ? "chat" : "session"}: {String(t.owner_id || t.session_id || "").slice(0,8)} · {t.prompt}</div>
                  <div className="task-actions">
                    <button className="task-mini" onClick={()=>triggerTaskNow(t.task_id)}>Run now</button>
                    <button className="task-mini" onClick={()=>toggleTaskRuns(t.task_id)}>{taskRuns[t.task_id] ? "Hide runs" : "Runs"}</button>
                    <button className="task-mini danger" onClick={()=>cancelTask(t.task_id)}>Cancel</button>
                  </div>
                  {taskRuns[t.task_id] && (
                    <div className="task-runs">
                      {taskRuns[t.task_id].length === 0 && <div className="hist-meta">No runs yet.</div>}
                      {taskRuns[t.task_id].slice().reverse().map(r => (
                        <div className="task-run" key={r.run_id}>
                          <span className={"hist-status st-"+(r.status||"")} style={{display:"inline-block"}}>{r.status}</span>
                          <span className="hist-meta"> {fmtTime(r.started_at)}</span>
                          {r.reply && <div className="hist-reason">{String(r.reply).slice(0,200)}</div>}
                          {r.error && <div className="hist-reason" style={{color:"var(--ember)"}}>{r.error}</div>}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </>
  );
}

ReactDOM.createRoot(document.getElementById("root")).render(<App/>);
