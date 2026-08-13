import React, { useState, useEffect, useRef, useCallback, useMemo } from "react";
import { createRoot } from "react-dom/client";
import { API, parseSSE, requestJson } from "./lib/api.js";
import {
  contextId, ownerKey, ownerQuery, selectedContextForMode, isNativePreview, short, fmtTime, fmtTaskTime,
  WEEKDAYS, pad2, localDateInputValue, localTimeInputValue, isoWithLocalOffset,
  localDateTimeToIso,
} from "./lib/context.js";
import { renderAssistantMarkdown, renderPreviewMarkdown } from "./lib/markdown.js";
import {
  asCopyText, isLongToolText,
  groupToolRuns, toolGroupCopyText,
} from "./lib/messages.js";
import { resizeComposerTextarea } from "./lib/composer.js";
import { DEFAULT_EFFORT, EFFORT_LEVELS, effectiveSelection, findModel, modelEntries, modelLabel, selectionForModel, validateCatalogDraft } from "./lib/models.js";
import { useConversationState } from "./hooks/useConversationState.js";
function Icon({ name, size=18 }) {
  const common = {
    className: `ui-icon ui-icon-${name}`,
    width: size,
    height: size,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: "1.8",
    strokeLinecap: "round",
    strokeLinejoin: "round",
    "aria-hidden": "true",
  };
  if (name === "plus") return <svg {...common}><path d="M12 5v14M5 12h14"/></svg>;
  if (name === "settings") return <svg {...common}><path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/></svg>;
  if (name === "tasks") return <svg {...common}><circle cx="12" cy="12" r="8"/><path d="M12 8v4l2.5 1.5"/></svg>;
  if (name === "menu") return <svg {...common}><path d="M5 7h14M5 12h14M5 17h14"/></svg>;
  if (name === "paperclip") return <svg {...common}><path d="m9.5 12.5 5.1-5.1a3 3 0 0 1 4.2 4.2l-7.3 7.3a5 5 0 0 1-7.1-7.1l7.5-7.5"/><path d="m7.6 14.7 7.1-7.1"/></svg>;
  if (name === "files") return <svg {...common}><path d="M8 7.5V5.8A1.8 1.8 0 0 1 9.8 4h7.4A1.8 1.8 0 0 1 19 5.8v9.4a1.8 1.8 0 0 1-1.8 1.8h-1.7"/><rect x="5" y="7" width="11" height="13" rx="2"/></svg>;
  if (name === "send") return <svg {...common}><path d="M12 19V5M6.5 10.5 12 5l5.5 5.5"/></svg>;
  if (name === "stop") return <svg {...common} fill="currentColor" stroke="none"><rect x="7" y="7" width="10" height="10" rx="2"/></svg>;
  if (name === "close") return <svg {...common}><path d="m7 7 10 10M17 7 7 17"/></svg>;
  if (name === "check") return <svg {...common}><path d="m5 12 4.2 4.2L19 6.5"/></svg>;
  if (name === "copy") return <svg {...common}><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V6.8A1.8 1.8 0 0 0 14.2 5H6.8A1.8 1.8 0 0 0 5 6.8v7.4A1.8 1.8 0 0 0 6.8 16H8"/></svg>;
  return null;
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
    title={copied ? "Copied" : "Copy"} aria-label={copied ? "Copied" : "Copy message"}>
    <Icon name={copied ? "check" : "copy"} size={15}/>
  </button>;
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
        <div className="paper-body" dangerouslySetInnerHTML={{__html: renderAssistantMarkdown(msg.content||"", {streaming})+(streaming?"<span class='streaming-cursor'></span>":"")}}/>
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

const MemoizedStep = React.memo(Step);
const MemoizedToolGroup = React.memo(ToolGroup);

// Truncate text to at most `maxLines` lines, appending an ellipsis if cut.
function truncateLines(text, maxLines) {
  if (!text) return "";
  const lines = String(text).split("\n");
  if (lines.length <= maxLines) return text;
  return lines.slice(0, maxLines).join("\n") + `\n… (${lines.length - maxLines} more lines)`;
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
      <h1 className="hero-thesis">What are we <em>working on?</em></h1>
      <div className="session-hero-actions">
        <button className="hero-primary" onClick={onStart}>
          <span>Choose a workspace</span>
          <span className="hero-primary-icon" aria-hidden="true">↗</span>
        </button>
      </div>
    </section>
  </div>);}

function ChatHero() { return (
  <div className="empty chat-empty">
    <section className="hero-copy chat-hero-copy">
      <h1 className="hero-thesis">Ask anything.</h1>
    </section>
  </div>);}

/* ── Settings: Providers tab ──────────────────────────────────────── */
function ModelNameInput({value, onCommit}) {
  const [draft, setDraft] = useState(value);
  useEffect(()=>setDraft(value),[value]);
  const commit = () => {
    const clean = draft.trim();
    if (!clean) setDraft(value);
    else if (onCommit(clean) === false) setDraft(value);
  };
  return <input className="mc-input mono" value={draft}
    onChange={event=>setDraft(event.target.value)} onBlur={commit}
    onKeyDown={event=>{
      if (event.key === "Enter") { event.preventDefault(); event.currentTarget.blur(); }
      if (event.key === "Escape") { event.preventDefault(); setDraft(value); event.currentTarget.blur(); }
    }}/>;
}

function ProvidersTab() {
  const [cfg, setCfg] = useState(null);
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [flash, setFlash] = useState("");
  const [reveal, setReveal] = useState({});

  const load = useCallback(async () => {
    try {
      const response = await fetch(API+"/config/models");
      if (!response.ok) throw new Error("Couldn't load providers.");
      const value = await response.json();
      setCfg(value);
      setDraft(JSON.parse(JSON.stringify(value)));
    } catch(e) { setFlash("Couldn't load models."); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const save = async () => {
    if (!draft) return;
    const validationError = validateCatalogDraft(draft);
    if (validationError) { setFlash(validationError); return; }
    setSaving(true);
    try {
      const response = await fetch(API+"/config/models", {method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(draft)});
      if (!response.ok) {
        let detail = ""; try { detail = (await response.json()).detail || ""; } catch (_) {}
        throw new Error(detail || "Provider configuration is invalid.");
      }
      const value = await response.json();
      setCfg(value);
      setDraft(JSON.parse(JSON.stringify(value)));
      window.dispatchEvent(new Event("sjtuclaw-model-catalog-changed"));
      setFlash("Saved. New runs now use the updated provider catalog.");
      setTimeout(()=>setFlash(""), 3500);
    } catch(e) { setFlash(`Save failed: ${e.message || e}`); }
    setSaving(false);
  };

  const updateProvider = (providerId, field, value) => setDraft(current => ({
    ...current,
    providers: {...current.providers, [providerId]: {...current.providers[providerId], [field]:value}},
  }));
  const updateModel = (providerId, modelId, field, value) => setDraft(current => {
    const provider = current.providers[providerId];
    return {...current, providers:{...current.providers, [providerId]:{
      ...provider, models:{...provider.models, [modelId]:{...provider.models[modelId], [field]:value}},
    }}};
  });
  const updateBudget = (providerId, modelId, effort, value) => setDraft(current => {
    const provider = current.providers[providerId];
    const model = provider.models[modelId];
    return {...current, providers:{...current.providers, [providerId]:{
      ...provider, models:{...provider.models, [modelId]:{
        ...model, reasoning:{...model.reasoning, budgets:{...model.reasoning.budgets,[effort]:Math.max(1,Number(value)||1)}},
      }},
    }}};
  });
  const changeWireFormat = (providerId, modelId, wireFormat) => setDraft(current => {
    const provider = current.providers[providerId];
    const model = provider.models[modelId];
    let reasoning = wireFormat === "none"
      ? {...model.reasoning, wire_format:"none"}
      : {...model.reasoning, wire_format:wireFormat};
    if (wireFormat === "anthropic_thinking") {
      const budgets = {...reasoning.budgets};
      EFFORT_LEVELS.forEach(value=>{
        if (!budgets[value]) budgets[value] = 2048;
      });
      reasoning = {...reasoning,budgets};
    }
    return {...current, providers:{...current.providers,[providerId]:{
      ...provider,models:{...provider.models,[modelId]:{...model,reasoning}},
    }}};
  });
  const updateCapability = (providerId, modelId, field, value) => setDraft(current => {
    const provider = current.providers[providerId];
    const model = provider.models[modelId];
    return {...current, providers:{...current.providers, [providerId]:{
      ...provider, models:{...provider.models, [modelId]:{
        ...model, capabilities:{...model.capabilities, [field]:value},
      }},
    }}};
  });
  const uniqueId = (base, items) => {
    let index = 1; let candidate = base;
    while (items[candidate]) candidate = `${base}-${++index}`;
    return candidate;
  };
  const newModel = () => ({
    max_tokens:8192,
    capabilities:{tools:true, vision:false},
    reasoning:{wire_format:"none", budgets:{}},
  });
  const addProvider = () => setDraft(current => {
    const providerId = uniqueId("new-provider", current.providers);
    const modelId = "new-model";
    return {...current, providers:{...current.providers, [providerId]:{
      name:"New provider", protocol:"openai_chat", base_url:"https://api.example.com/v1",
      api_key:"", models:{[modelId]:newModel()},
    }}};
  });
  const addModel = providerId => setDraft(current => {
    const provider = current.providers[providerId];
    const modelId = uniqueId("new-model", provider.models);
    return {...current, providers:{...current.providers, [providerId]:{
      ...provider, models:{...provider.models, [modelId]:newModel()},
    }}};
  });
  const deleteProvider = providerId => setDraft(current => {
    if (Object.keys(current.providers).length <= 1) return current;
    const providers = {...current.providers}; delete providers[providerId];
    let nextDefault = current.default;
    if (nextDefault.provider_id === providerId) {
      const nextProviderId = Object.keys(providers)[0];
      const nextModelId = Object.keys(providers[nextProviderId].models)[0];
      nextDefault = {provider_id:nextProviderId, model_name:nextModelId};
    }
    return {...current, providers, default:nextDefault};
  });
  const deleteModel = (providerId, modelId) => setDraft(current => {
    const provider = current.providers[providerId];
    if (Object.keys(provider.models).length <= 1) return current;
    const models = {...provider.models}; delete models[modelId];
    let nextDefault = current.default;
    if (nextDefault.provider_id === providerId && nextDefault.model_name === modelId) {
      const nextModelId = Object.keys(models)[0];
      nextDefault = {provider_id:providerId, model_name:nextModelId};
    }
    return {...current, providers:{...current.providers, [providerId]:{...provider, models}}, default:nextDefault};
  });
  const setDefault = (providerId, modelId) => setDraft(current => {
    return {...current, default:{provider_id:providerId, model_name:modelId}};
  });
  const renameModel = (providerId, modelId, nextName) => setDraft(current => {
    const clean = nextName.trim();
    const provider = current.providers[providerId];
    if (!clean || clean === modelId || provider.models[clean]) return current;
    const models = {};
    Object.entries(provider.models).forEach(([name, model]) => {
      models[name === modelId ? clean : name] = model;
    });
    const nextDefault = current.default.provider_id === providerId && current.default.model_name === modelId
      ? {...current.default, model_name:clean} : current.default;
    return {...current, default:nextDefault, providers:{...current.providers,[providerId]:{...provider,models}}};
  });

  if (!draft) return <div className="settings-note">Loading provider catalog…</div>;
  const dirty = JSON.stringify(cfg) !== JSON.stringify(draft);
  const validationError = validateCatalogDraft(draft);

  return (
    <div className="mc-list provider-catalog">
      {Object.entries(draft.providers).map(([providerId, provider]) => (
        <section className="provider-card" key={providerId}>
          <div className="provider-card-head">
            <div><strong>{provider.name || "Unnamed provider"}</strong></div>
            <button className="mc-icon-btn danger" type="button" onClick={()=>deleteProvider(providerId)} disabled={Object.keys(draft.providers).length<=1}>Delete</button>
          </div>
          <div className="provider-fields">
            <div className="mc-field"><label>Name</label><input className="mc-input" value={provider.name} onChange={e=>updateProvider(providerId,"name",e.target.value)}/></div>
            <div className="mc-field"><label>Protocol</label><select className="mc-input" value={provider.protocol} onChange={e=>updateProvider(providerId,"protocol",e.target.value)}><option value="openai_chat">OpenAI Chat</option><option value="anthropic_messages">Anthropic Messages</option></select></div>
            <div className="mc-field wide"><label>Base URL</label><input className="mc-input mono" value={provider.base_url} onChange={e=>updateProvider(providerId,"base_url",e.target.value)}/></div>
            <div className="mc-field wide"><label>API key</label><div className="mc-key-row"><input className="mc-input mono" type={reveal[providerId]?"text":"password"} value={provider.api_key} onChange={e=>updateProvider(providerId,"api_key",e.target.value)}/><button className="mc-eye" type="button" onClick={()=>setReveal(current=>({...current,[providerId]:!current[providerId]}))}>{reveal[providerId]?"Hide":"Show"}</button></div></div>
          </div>
          <div className="provider-models">
            {Object.entries(provider.models).map(([modelId, model]) => {
              const isDefault = draft.default.provider_id===providerId && draft.default.model_name===modelId;
              return <div className={"provider-model"+(isDefault?" default":"")} key={modelId}>
                <div className="provider-model-head"><div><strong>{modelId}</strong></div><div>{isDefault?<span className="mc-pill">Default</span>:<button className="mc-icon-btn" type="button" onClick={()=>setDefault(providerId,modelId)}>Set default</button>}<button className="mc-icon-btn danger" type="button" onClick={()=>deleteModel(providerId,modelId)} disabled={Object.keys(provider.models).length<=1}>Delete</button></div></div>
                <div className="provider-model-grid">
                  <div className="mc-field"><label>Model name</label><ModelNameInput value={modelId} onCommit={value=>{
                    if (value !== modelId && provider.models[value]) return false;
                    renameModel(providerId,modelId,value);
                    return true;
                  }}/></div>
                  <div className="mc-field"><label>Max tokens</label><input className="mc-input mono" type="number" min="1" value={model.max_tokens} onChange={e=>updateModel(providerId,modelId,"max_tokens",Number(e.target.value)||1)}/></div>
                  <div className="mc-field"><label>Reasoning format</label><select className="mc-input" value={model.reasoning.wire_format} onChange={e=>changeWireFormat(providerId,modelId,e.target.value)}><option value="none">None</option><option value="reasoning_effort">reasoning_effort</option><option value="openrouter_reasoning">OpenRouter reasoning</option><option value="anthropic_thinking">Anthropic thinking</option><option value="enable_thinking">enable_thinking</option></select></div>
                  {model.reasoning.wire_format==="anthropic_thinking" && EFFORT_LEVELS.map(effort=><div className="mc-field" key={effort}><label>{effort} token budget</label><input className="mc-input mono" type="number" min="1" value={model.reasoning.budgets?.[effort]||1} onChange={e=>updateBudget(providerId,modelId,effort,e.target.value)}/></div>)}
                </div>
                <div className="provider-capabilities"><label><input type="checkbox" checked={!!model.capabilities.tools} onChange={e=>updateCapability(providerId,modelId,"tools",e.target.checked)}/> Tools</label><label><input type="checkbox" checked={!!model.capabilities.vision} onChange={e=>updateCapability(providerId,modelId,"vision",e.target.checked)}/> Vision</label></div>
              </div>;
            })}
            <button className="mc-add-btn compact" type="button" onClick={()=>addModel(providerId)}>Add model</button>
          </div>
        </section>
      ))}
      <button className="mc-add-btn" type="button" onClick={addProvider}>Add provider</button>
      {flash && <div className="mc-flash">{flash}</div>}
      {validationError && <div className="mc-flash error">{validationError}</div>}
      <div className="mc-footer provider-save"><button className="mc-icon-btn" type="button" disabled={!dirty||saving} onClick={()=>setDraft(JSON.parse(JSON.stringify(cfg)))}>Revert</button><button className="dialog-confirm" type="button" disabled={!dirty||saving||!!validationError} onClick={save}>{saving?"Saving…":"Save providers"}</button></div>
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
        setFlash("Saved and applied."); setTimeout(()=>setFlash(""), 3000);
      }
    } catch(e) { setFlash("Save failed"); } setSaving(false);
  };
  const setNumber = (key, value) => {
    setVals(current=>({...current, [key]:value}));
  };
  return (
    <div>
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
      setFlash("Saved and applied."); setTimeout(()=>setFlash(""), 3500);
    } catch(e) { setFlash("Save failed"); } setSaving(false);
  };
  return (
    <div>
      <div className="settings-section-label">System prompt</div>
      <div className="settings-field"><textarea value={data.system_prompt} onChange={e=>setData({...data, system_prompt:e.target.value})}/></div>
      <div className="settings-section-label" style={{marginTop:"14px"}}>Soul</div>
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
  {id:"light", tone:"light", name:"Light", desc:"Quiet white canvas with neutral conversation surfaces.", swatches:["#ffffff","#f9f9f9","#10a37f","#0d0d0d"]},
  {id:"dark", tone:"dark", name:"Dark", desc:"ChatGPT-inspired charcoal canvas with restrained contrast.", swatches:["#212121","#171717","#10a37f","#ececec"]},
];
const FALLBACK_ACCENTS = [
  {id:"green", name:"Green", color:"#10a37f", desc:"ChatGPT-inspired calm green."},
  {id:"blue", name:"Blue", color:"#60a5fa", desc:"A clear, readable blue."},
  {id:"purple", name:"Purple", color:"#a78bfa", desc:"A focused, cool purple."},
  {id:"orange", name:"Orange", color:"#f2994a", desc:"A warm, energetic orange."},
  {id:"yellow", name:"Yellow", color:"#e2b857", desc:"A soft, readable yellow."},
  {id:"rose", name:"Rose", color:"#ef8eb1", desc:"A soft rose highlight."},
];
// The WebServer injects window.__UI_CONFIG__ per entry (config/webgui.json for
// the desktop, config/webserver.json for the browser) so each can default to a
// different theme. Preferences are persisted by the Gateway into that config
// file. Falls back to FALLBACK_THEMES + dark when absent/null.
const UI_CONFIG = (typeof window !== "undefined" && window.__UI_CONFIG__) || null;
const UI_ENTRY = (typeof window !== "undefined" && window.__UI_ENTRY__ === "webgui")
  ? "webgui"
  : "webserver";
const CONFIG_THEMES = UI_CONFIG && Array.isArray(UI_CONFIG.themes) ? UI_CONFIG.themes : [];
// Keep the public picker intentionally small even if an older local config
// still contains the pre-UI-refresh theme catalogue.
const THEMES = CONFIG_THEMES.filter(t => t && (t.id === "light" || t.id === "dark")).length
  ? CONFIG_THEMES.filter(t => t && (t.id === "light" || t.id === "dark"))
  : FALLBACK_THEMES;
const CONFIG_ACCENTS = UI_CONFIG && Array.isArray(UI_CONFIG.accents) ? UI_CONFIG.accents : [];
const ACCENTS = CONFIG_ACCENTS.filter(a => a && a.id && a.color).length
  ? CONFIG_ACCENTS.filter(a => a && a.id && a.color)
  : FALLBACK_ACCENTS;
const DEFAULT_THEME = (() => {
  const d = (UI_CONFIG && UI_CONFIG.default_theme) ? UI_CONFIG.default_theme : "dark";
  return THEMES.some(t => t.id === d) ? d : "dark";
})();
const DEFAULT_ACCENT = (() => {
  const d = (UI_CONFIG && UI_CONFIG.default_accent) ? UI_CONFIG.default_accent : "green";
  return ACCENTS.some(a => a.id === d) ? d : "green";
})();

const LEGACY_THEME_MAP = {
  nocturne:"dark", aubergine:"dark", graphite:"dark", "dark-plus":"dark",
  monokai:"dark", "one-dark":"dark", dracula:"dark", "tokyo-night":"dark",
  "github-dark":"dark", nord:"dark", "solarized-dark":"dark", catppuccin:"dark",
  linen:"light", gallery:"light", frost:"light",
};
function normalizeTheme(value, themes) {
  const list = themes || THEMES;
  const mapped = LEGACY_THEME_MAP[value] || value;
  return list.some(t => t.id === mapped) ? mapped : DEFAULT_THEME;
}

function normalizeAccent(value, accents) {
  const list = accents || ACCENTS;
  return list.some(a => a.id === value) ? value : DEFAULT_ACCENT;
}

function UITab({theme, setTheme, accent, setAccent}) {
  return (
    <div>
      <div className="settings-section-label">Theme</div>
      <div className="theme-grid theme-mode-grid">
        {THEMES.filter(t => t.id === "light" || t.id === "dark").map(t => (
          <button key={t.id} type="button" aria-pressed={theme===t.id}
            className={"theme-card" + (theme===t.id?" active":"")} onClick={()=>setTheme(t.id)}>
            <span className="theme-swatch">{t.swatches.map((c,i)=><i key={i} style={{background:c}}></i>)}</span>
            <span className="tname">{t.name}</span>
            <span className="choice-check" aria-hidden="true">{theme===t.id ? "✓" : ""}</span>
          </button>
        ))}
      </div>
      <div className="settings-section-label accent-label">Accent</div>
      <div className="accent-grid">
        {ACCENTS.map(a => (
          <button key={a.id} type="button" aria-pressed={accent===a.id}
            className={"accent-card" + (accent===a.id ? " active" : "")}
            onClick={() => setAccent(a.id)}>
            <span className="accent-dot" style={{background:a.color}}></span>
            <span className="accent-copy"><strong>{a.name}</strong></span>
            <span className="choice-check" aria-hidden="true">{accent===a.id ? "✓" : ""}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

const WALLPAPER_DB_NAME = "tjuclaw-local-assets";
function openWallpaperStore() {
  return new Promise((resolve, reject) => {
    if (!window.indexedDB) { reject(new Error("IndexedDB unavailable")); return; }
    const request = window.indexedDB.open(WALLPAPER_DB_NAME, 1);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains("wallpaper")) request.result.createObjectStore("wallpaper");
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}
async function readWallpaper() {
  const db = await openWallpaperStore();
  return new Promise((resolve, reject) => {
    const request = db.transaction("wallpaper", "readonly").objectStore("wallpaper").get("current");
    request.onsuccess = () => resolve(request.result || "");
    request.onerror = () => reject(request.error);
  });
}
async function writeWallpaper(value) {
  const db = await openWallpaperStore();
  return new Promise((resolve, reject) => {
    const store = db.transaction("wallpaper", "readwrite").objectStore("wallpaper");
    const request = value ? store.put(value, "current") : store.delete("current");
    request.onsuccess = () => resolve();
    request.onerror = () => reject(request.error);
  });
}

function WallpaperTab({ wallpaper, setWallpaper }) {
  const [error, setError] = useState("");
  const select = (event) => {
    const file = event.target.files && event.target.files[0];
    event.target.value = "";
    if (!file) return;
    if (!file.type.startsWith("image/")) { setError("请选择图片文件。"); return; }
    if (file.size > 8 * 1024 * 1024) { setError("图片请控制在 8MB 以内，避免桌面端卡顿。"); return; }
    const reader = new FileReader();
    reader.onload = () => { setWallpaper(String(reader.result || "")); setError(""); };
    reader.onerror = () => setError("无法读取这张图片。");
    reader.readAsDataURL(file);
  };
  return <div>
    <div className="settings-section-label">Wallpaper</div>
    <div className="wallpaper-card">
      <div className={"wallpaper-preview" + (wallpaper ? " has-image" : "")} style={wallpaper ? {backgroundImage:`url("${wallpaper}")`} : undefined}>
        <span>{wallpaper ? "当前壁纸 · 窗口大小变化时自动裁切适配" : "尚未设置壁纸"}</span>
      </div>
      <p>图片仅保存在此设备的浏览器本地存储中，不会上传到 Canvas、模型服务或 GitHub。</p>
      <div className="wallpaper-actions"><label className="dialog-confirm">选择图片<input type="file" accept="image/*" onChange={select}/></label>{wallpaper && <button type="button" className="dialog-cancel" onClick={()=>setWallpaper("")}>移除壁纸</button>}</div>
      {error && <div className="settings-note wallpaper-error">{error}</div>}
    </div>
  </div>;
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
    const controller = new AbortController();
    setError(""); setManifest(null); setPageData(null); setPage(1);
    (async () => {
      try {
        let m = await requestJson(base + "/preview?" + q, {signal: controller.signal});
        if (m.status === "pending") {
          await requestJson(base + "/preview/prepare?" + q, {method: "POST", signal: controller.signal});
        }
        let tries = 0;
        while (m.status === "pending" || m.status === "parsing") {
          if (cancelled) return;
          await new Promise(r => setTimeout(r, 700));
          if (cancelled) return;
          m = await requestJson(base + "/preview?" + q, {signal: controller.signal});
          if (++tries > 60) { setError("解析超时"); return; }
        }
        if (cancelled) return;
        if (m.status === "error") { setError(m.error || "解析失败"); return; }
        setManifest(m);
      } catch (e) {
        if (!cancelled && e?.name !== "AbortError") setError("加载预览失败: " + e.message);
      }
    })();
    return () => { cancelled = true; controller.abort(); };
  }, [att.attachment_id, ownerId, ownerType]);

  useEffect(() => {
    if (!manifest || page < 1 || page > (manifest.page_count || 0)) { setPageData(null); return; }
    const controller = new AbortController();
    requestJson(base + "/preview/pages/" + page + "?" + q, {signal: controller.signal})
      .then(d => setPageData(d))
      .catch(e => { if (e?.name !== "AbortError") setPageData(null); });
    return () => controller.abort();
  }, [manifest, page, att.attachment_id, ownerId, ownerType]);

  if (error) return <div className="preview-error" role="alert">{error}</div>;
  if (!manifest) return <div className="preview-loading" role="status">解析中…（扫描件多模态 OCR 可能需要一些时间）</div>;
  return (
    <div className="parsed-preview">
      {manifest.warnings && manifest.warnings.length > 0 && (
        <div className="preview-warning-list">
          {manifest.warnings.map((w,i) => <div key={i}>⚠ {w}</div>)}
        </div>
      )}
      {(manifest.page_count || 0) > 1 && (
        <div className="preview-pagination" aria-label="Preview pages">
          <button className="preview-page-button" aria-label="Previous page" onClick={() => setPage(Math.max(1, page-1))} disabled={page<=1}>‹</button>
          <span>{page} / {manifest.page_count}</span>
          <button className="preview-page-button" aria-label="Next page" onClick={() => setPage(Math.min(manifest.page_count, page+1))} disabled={page>=manifest.page_count}>›</button>
        </div>
      )}
      <div className="paper-body preview-markdown" dangerouslySetInnerHTML={{__html: renderPreviewMarkdown((pageData && pageData.markdown) || "(空)")}}/>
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

function useDialogLifecycle(onClose, initialFocusRef) {
  const onCloseRef = useRef(onClose);
  useEffect(() => { onCloseRef.current = onClose; }, [onClose]);
  useEffect(() => {
    const previouslyFocused = document.activeElement;
    initialFocusRef.current?.focus();
    const onKeyDown = event => {
      if (event.key === "Escape") {
        event.preventDefault();
        onCloseRef.current();
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      if (previouslyFocused && typeof previouslyFocused.focus === "function") previouslyFocused.focus();
    };
  }, [initialFocusRef]);
}

function SettingsDialog({ onClose, theme, setTheme, accent, setAccent, wallpaper, setWallpaper }) {
  const [tab, setTab] = useState("ui");
  const closeRef = useRef(null);
  useDialogLifecycle(onClose, closeRef);
  const tabs = [
    {id:"ui", label:"Appearance"},
    {id:"providers", label:"Providers"},
    {id:"runtime", label:"Runtime"},
    {id:"personalize", label:"Personalization"},
    {id:"wallpaper", label:"Wallpaper"},
  ];
  const activeTab = tabs.find(t => t.id === tab) || tabs[0];
  return (
    <div className="overlay settings-overlay" onClick={e => { if (e.target===e.currentTarget) onClose(); }}>
      <div className="settings-dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title">
        <div className="settings-head">
          <div className="title" id="settings-title">Settings</div>
          <button ref={closeRef} className="close" onClick={onClose} aria-label="Close settings"><Icon name="close"/></button>
        </div>
        <div className="settings-body">
          <nav className="settings-tabs" role="tablist" aria-label="Settings sections">
            {tabs.map(t => (
              <button key={t.id} type="button" role="tab" aria-selected={tab===t.id}
                aria-controls={`settings-panel-${t.id}`} id={`settings-tab-${t.id}`}
                className={"settings-tab" + (tab===t.id?" active":"")} onClick={()=>setTab(t.id)}>
                {t.label}
              </button>
            ))}
          </nav>
          <div className="settings-content" role="tabpanel" id={`settings-panel-${tab}`} aria-labelledby={`settings-tab-${tab}`}>
            <header className="settings-pane-head">
              <h2>{activeTab.label}</h2>
            </header>
            {tab==="providers" && <ProvidersTab/>}
            {tab==="runtime" && <RuntimeTab/>}
            {tab==="personalize" && <PersonalizeTab/>}
            {tab==="wallpaper" && <WallpaperTab wallpaper={wallpaper} setWallpaper={setWallpaper}/>}
            {tab==="ui" && (
              <UITab theme={theme} setTheme={setTheme} accent={accent} setAccent={setAccent}/>
            )}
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
  useDialogLifecycle(onClose, ref);
  return (
    <div className="overlay" onClick={e => { if (e.target===e.currentTarget) onClose(); }}>
      <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="rename-dialog-title">
        <div className="dialog-title" id="rename-dialog-title">Rename {mode === "chat" ? "Chat" : "Session"}</div>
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
  useDialogLifecycle(onClose, ref);
  useEffect(() => { ref.current?.select(); }, []);
  const create = async () => {
    if (!name.trim() || creating) return;
    setCreating(true);
    try { await onCreate(name.trim()); onClose(); }
    finally { setCreating(false); }
  };
  return (
    <div className="overlay" onClick={e => { if (e.target===e.currentTarget) onClose(); }}>
      <div className="dialog chat-dialog" role="dialog" aria-modal="true" aria-labelledby="new-chat-dialog-title">
        <div className="dialog-title" id="new-chat-dialog-title">Start a Chat</div>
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
  useDialogLifecycle(onClose, inputRef);
  useEffect(() => { if (initialPath) validate(initialPath); /* mount only */ }, []);
  useEffect(() => () => {
    if (compTimer.current) clearTimeout(compTimer.current);
  }, []);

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
      <div className="dialog ws-dialog" role="dialog" aria-modal="true" aria-labelledby="workspace-dialog-title">
        <div className="dialog-title" id="workspace-dialog-title">Select Workspace</div>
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
    <div className="cmd-popup" ref={popupRef} role="listbox" aria-label="Commands">
      {items.map((it, i) => (
        <div key={i} className={"cmd-item"+(i===selected?" active":"")} role="option"
          aria-selected={i===selected} onClick={()=>onSelect(i)}>
          <span className="cmd-label">{it.label}</span>
          {it.detail ? <span className="cmd-detail">{it.detail}</span> : null}
        </div>
      ))}
    </div>
  );
}

const PERMISSION_MODES = [
  {value: "ask", label: "ask", hint: "Approve each tool call"},
  {value: "accept_edits", label: "accept edits", hint: "Auto-accept file edits"},
  {value: "plan", label: "plan", hint: "Plan before changing files"},
  {value: "full", label: "full", hint: "Allow all available tools"},
];

/* Native <select> popups cannot be consistently rounded or positioned above
 * the composer across browsers. Keep this small list custom so it follows
 * the same surface, radius, and focus language as the rest of the UI. */
function PermissionPicker({value, onChange, disabled}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const triggerRef = useRef(null);
  const optionRefs = useRef([]);
  const selected = PERMISSION_MODES.find(item => item.value === value) || PERMISSION_MODES[0];

  useEffect(() => {
    if (!open) return undefined;
    const selectedIndex = Math.max(0, PERMISSION_MODES.findIndex(item => item.value === selected.value));
    const focusFrame = requestAnimationFrame(() => optionRefs.current[selectedIndex]?.focus());
    const onPointerDown = event => {
      if (rootRef.current && !rootRef.current.contains(event.target)) setOpen(false);
    };
    const onKeyDown = event => {
      if (event.key === "Escape") {
        event.preventDefault();
        setOpen(false);
        triggerRef.current?.focus();
        return;
      }
      const currentIndex = optionRefs.current.findIndex(node => node === document.activeElement);
      let nextIndex = currentIndex;
      if (event.key === "ArrowDown") nextIndex = Math.min(PERMISSION_MODES.length - 1, Math.max(0, currentIndex + 1));
      else if (event.key === "ArrowUp") nextIndex = Math.max(0, currentIndex < 0 ? selectedIndex : currentIndex - 1);
      else if (event.key === "Home") nextIndex = 0;
      else if (event.key === "End") nextIndex = PERMISSION_MODES.length - 1;
      else return;
      event.preventDefault();
      optionRefs.current[nextIndex]?.focus();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      cancelAnimationFrame(focusFrame);
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, selected.value]);

  const toggle = () => {
    if (!disabled) setOpen(current => !current);
  };
  const choose = next => {
    setOpen(false);
    onChange(next);
    triggerRef.current?.focus();
  };

  return (
    <div className="permission-picker" ref={rootRef}>
      <button ref={triggerRef} type="button"
        className="perm-mode perm-mode-trigger"
        aria-haspopup="listbox" aria-expanded={open}
        aria-controls="permission-mode-listbox"
        disabled={disabled} onClick={toggle}
        onKeyDown={event => {
          if (event.key === "ArrowDown" || event.key === "ArrowUp") {
            event.preventDefault();
            if (!disabled) setOpen(true);
          }
        }}
        title="Permission mode: how write/shell tools are approved">
        <span>{selected.label}</span>
      </button>
      {open && (
        <div className="perm-mode-menu" id="permission-mode-listbox" role="listbox" aria-label="Permission mode">
          {PERMISSION_MODES.map((item, index) => (
            <button key={item.value} ref={node => { optionRefs.current[index] = node; }} type="button" role="option"
              aria-selected={item.value === selected.value}
              className={"perm-mode-option" + (item.value === selected.value ? " active" : "")}
              onClick={() => choose(item.value)}>
              <span className="perm-mode-option-copy">
                <strong>{item.label}</strong>
                <small>{item.hint}</small>
              </span>
              {item.value === selected.value && <Icon name="check" size={15}/>}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

function ComposerChoicePicker({id, label, title, options, value, onChange, disabled, footer=null}) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const triggerRef = useRef(null);
  const optionRefs = useRef([]);
  const selectedIndex = Math.max(0, options.findIndex(option => option.value === value));

  useEffect(() => {
    if (!open) return undefined;
    optionRefs.current = optionRefs.current.slice(0, options.length);
    const frame = requestAnimationFrame(() => optionRefs.current[selectedIndex]?.focus());
    const onPointerDown = event => {
      if (rootRef.current && !rootRef.current.contains(event.target)) setOpen(false);
    };
    const onKeyDown = event => {
      if (event.key === "Escape") {
        event.preventDefault(); setOpen(false); triggerRef.current?.focus(); return;
      }
      const current = optionRefs.current.findIndex(node => node === document.activeElement);
      let next = current;
      if (event.key === "ArrowDown") next = Math.min(options.length - 1, Math.max(0, current + 1));
      else if (event.key === "ArrowUp") next = Math.max(0, current < 0 ? selectedIndex : current - 1);
      else if (event.key === "Home") next = 0;
      else if (event.key === "End") next = options.length - 1;
      else return;
      event.preventDefault(); optionRefs.current[next]?.focus();
    };
    document.addEventListener("pointerdown", onPointerDown);
    document.addEventListener("keydown", onKeyDown);
    return () => {
      cancelAnimationFrame(frame);
      document.removeEventListener("pointerdown", onPointerDown);
      document.removeEventListener("keydown", onKeyDown);
    };
  }, [open, options, selectedIndex]);

  const choose = option => {
    setOpen(false); onChange(option); triggerRef.current?.focus();
  };
  return <div className="composer-choice-picker" ref={rootRef}>
    <button ref={triggerRef} className="composer-choice-trigger" type="button"
      disabled={disabled || options.length===0} title={title}
      aria-haspopup="listbox" aria-expanded={open} aria-controls={`${id}-listbox`}
      onClick={()=>!disabled&&setOpen(current=>!current)}
      onKeyDown={event=>{
        if (event.key==="ArrowDown"||event.key==="ArrowUp") {
          event.preventDefault(); if (!disabled) setOpen(true);
        }
      }}>
      <span>{label}</span><span className="composer-choice-chevron" aria-hidden="true">⌄</span>
    </button>
    {open && <div className="composer-choice-menu" id={`${id}-listbox`} role="listbox" aria-label={title}>
      {options.map((option,index)=><React.Fragment key={option.value}>
        {option.group && option.groupStart && <div className="composer-choice-group" role="presentation">{option.group}</div>}
        <button ref={node=>{optionRefs.current[index]=node;}} type="button" role="option"
          aria-selected={option.value===value}
          className={"composer-choice-option"+(option.value===value?" active":"")}
          onClick={()=>choose(option)}>
          <span><strong>{option.label}</strong>{option.hint&&<small>{option.hint}</small>}</span>
          {option.value===value&&<Icon name="check" size={15}/>}
        </button>
      </React.Fragment>)}
      {footer}
    </div>}
  </div>;
}

function ModelPicker({catalog, selection, onChange, disabled}) {
  const entries = useMemo(()=>modelEntries(catalog),[catalog]);
  const seen = new Set();
  const options = entries.map(entry=>{
    const group = entry.provider.name || entry.providerId;
    const groupStart = !seen.has(entry.providerId); seen.add(entry.providerId);
    return {value:`${entry.providerId}/${entry.modelName}`, label:entry.modelName,
      group, groupStart, entry};
  });
  const effort = EFFORT_LEVELS.includes(selection?.effort) ? selection.effort : DEFAULT_EFFORT;
  const effortIndex = EFFORT_LEVELS.indexOf(effort);
  const value = selection ? `${selection.provider_id}/${selection.model_name}` : "";
  return <ComposerChoicePicker id="composer-model" value={value}
    label={`${modelLabel(catalog,selection)} · ${effort === "xhigh" ? "x-high" : effort}`}
    title="Model and reasoning effort" options={options} disabled={disabled}
    onChange={option=>onChange(selectionForModel(option.entry,effort))}
    footer={<div className="model-effort-control">
      <div className="model-effort-head"><span>Effort</span><strong>{effort === "xhigh" ? "x-high" : effort}</strong></div>
      <input type="range" min="0" max={EFFORT_LEVELS.length-1} step="1" value={effortIndex}
        aria-label="Reasoning effort" disabled={disabled || !selection}
        onChange={event=>onChange({...selection,effort:EFFORT_LEVELS[Number(event.target.value)]})}/>
      <div className="model-effort-labels" aria-hidden="true">
        {EFFORT_LEVELS.map(value=><span key={value}>{value === "xhigh" ? "x-high" : value}</span>)}
      </div>
    </div>}/>;
}

/* ── App ──────────────────────────────────────────────────────────── */
const SCHEDULE_DAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"];
const SCHEDULE_PERIODS = ["上午 1", "上午 2", "上午 3", "上午 4", "下午 5", "下午 6", "下午 7", "下午 8", "晚上 9", "晚上 10", "晚上 11"];
const SCHEDULE_COLORS = ["#3b82f6", "#8b5cf6", "#0f9f7b", "#e07a35", "#d85278", "#478b9a"];

function CourseSchedule({ courses, notify }) {
  const [durations, setDurations] = useState({});
  const [scheduled, setScheduled] = useState([]);
  const durationFor = (course) => Number(durations[course.id] || 2);
  const place = (course, day, start) => {
    const duration = durationFor(course);
    if (start + duration > SCHEDULE_PERIODS.length) return notify("该课程会超出当天晚间第 11 节。");
    const conflicts = scheduled.some(item => item.day === day && start < item.start + item.duration && item.start < start + duration);
    if (conflicts) return notify("该时段已有课程；请拖到空白时段。");
    setScheduled(items => [...items.filter(item => item.course.id !== course.id), {course, day, start, duration, color:SCHEDULE_COLORS[items.length % SCHEDULE_COLORS.length]}]);
  };
  const drop = (event, day, start) => {
    event.preventDefault();
    const course = courses.find(item => String(item.id) === event.dataTransfer.getData("application/tjuclaw-course"));
    if (course) place(course, day, start);
  };
  if (!courses.length) return null;
  return <section className="course-schedule" aria-label="模拟课程表">
    <div className="course-schedule-head"><div><h3>模拟排课</h3><p>先选课程和连续节数，再拖到下方课程表。课程时段由你按本学期官方信息填写；系统只做冲突检查。</p></div><button type="button" className="secondary" onClick={()=>setScheduled([])} disabled={!scheduled.length}>清空课表</button></div>
    <div className="schedule-palette">{courses.map(course => <div className="schedule-chip" key={course.id} draggable onDragStart={event=>event.dataTransfer.setData("application/tjuclaw-course", String(course.id))}><strong>{course.name}</strong><small>{course.teacher || "教师待确认"}</small><label>连续节数<select value={durationFor(course)} onChange={event=>setDurations(values=>({...values,[course.id]:event.target.value}))}>{[1,2,3,4].map(value=><option key={value} value={value}>{value} 节</option>)}</select></label></div>)}</div>
    <div className="schedule-grid" role="grid" aria-label="周一至周日课程表"><div className="schedule-corner">节次</div>{SCHEDULE_DAYS.map(day=><div className="schedule-day" key={day}>{day}</div>)}<div className="schedule-periods">{SCHEDULE_PERIODS.map(period=><span key={period}>{period}</span>)}</div>{SCHEDULE_DAYS.map((day, dayIndex)=><div className="schedule-day-column" key={dayIndex}>{SCHEDULE_PERIODS.map((period, start)=><div key={period} className="schedule-slot" onDragOver={event=>event.preventDefault()} onDrop={event=>drop(event, dayIndex, start)}/>)}{scheduled.filter(item=>item.day===dayIndex).map(item=><button type="button" key={item.course.id} className="schedule-block" style={{gridRow:`${item.start + 1} / span ${item.duration}`, background:item.color}} title="点击从课表移除" onClick={()=>setScheduled(items=>items.filter(value=>value.course.id!==item.course.id))}><strong>{item.course.name}</strong><small>{item.course.teacher || ""}</small><span>{item.duration} 节 · 点击移除</span></button>)}</div>)}</div>
  </section>;
}

function CoursePlanner({ onClose, notify }) {
  const [major, setMajor] = useState("");
  const [year, setYear] = useState(String(new Date().getFullYear()));
  const [plan, setPlan] = useState(null);
  const [scheduleCourses, setScheduleCourses] = useState([]);
  const [courseBusy, setCourseBusy] = useState(false);
  const report = (error) => notify(error?.message || "请求未完成，请稍后重试。");
  const makePlan = async (event) => {
    event.preventDefault();
    if (!major.trim()) return notify("请输入专业名称");
    setCourseBusy(true);
    try { const result = await requestJson("/tongji/course/plan", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({major, year:Number(year), limit:12})}); setPlan(result); setScheduleCourses([]); }
    catch (error) { report(error); } finally { setCourseBusy(false); }
  };
  return <div className="tongji-overlay" role="dialog" aria-modal="true" aria-labelledby="course-planner-title">
    <section className="tongji-panel campus-page">
      <header className="tongji-head"><div><span className="tongji-kicker">TONGJI · COURSE PLANNER</span><h2 id="course-planner-title">选课方案</h2></div><button type="button" className="tongji-close" onClick={onClose} aria-label="关闭选课方案"><Icon name="close"/></button></header>
      <div className="tongji-body"><section className="tongji-section">
        <h3>一键生成选课参考</h3><p>按专业和入学/目标年份检索同济公开课程社区的候选；最终以培养方案与官方选课系统为准。</p>
        <form className="tongji-form" onSubmit={makePlan}><label>专业<input value={major} onChange={e=>setMajor(e.target.value)} placeholder="例如：计算机科学与技术" autoFocus/></label><label>年份<input type="number" min="1900" max="2100" value={year} onChange={e=>setYear(e.target.value)}/></label><button disabled={courseBusy}>{courseBusy?"正在生成…":"生成方案"}</button></form>
        {plan && <><div className={"tongji-source"+(plan.offline?" offline":"")}>{plan.source_note} <a href={plan.sources.community_url} target="_blank" rel="noreferrer">打开 YOURTJ 社区 ↗</a> <a href={plan.sources.directory_url} target="_blank" rel="noreferrer">同济服务目录 ↗</a></div><div className="tongji-cards">{plan.recommendations.length ? plan.recommendations.map((item,index)=>{ const added=scheduleCourses.some(course=>course.id===item.id); return <article className="tongji-card" key={`${item.id||item.name}-${index}`}><strong>{item.name}</strong><span>{item.code || "课程编码待确认"}</span>{item.teacher && <small>教师：{item.teacher}</small>}{item.department && <small>{item.department}</small>}{item.categories?.length ? <small>{item.categories.join(" · ")}</small> : null}{item.rating != null && <small>{plan.offline?"历史汇总评分":"公开评分"}：{item.rating}{item.review_count ? ` · ${item.review_count} 条评价` : ""}</small>}<button type="button" className="course-add" disabled={added} onClick={()=>setScheduleCourses(courses=>[...courses,item])}>{added?"已加入课表":"加入排课"}</button></article>;}) : <div className="tongji-empty">暂未取得匹配课程。你仍可通过上方公开社区和同济服务目录继续核对。</div>}</div><CourseSchedule courses={scheduleCourses} notify={notify}/><ul className="tongji-guidance">{plan.guidance.map(line=><li key={line}>{line}</li>)}</ul></>}
      </section></div>
    </section>
  </div>;
}

function CanvasTerminal({ onClose, notify, onAskAI }) {
  const [canvas, setCanvas] = useState({base_url:"https://canvas.tongji.edu.cn", configured:false, tutorial:{steps:[]}});
  const [canvasToken, setCanvasToken] = useState("");
  const [canvasBusy, setCanvasBusy] = useState(false);
  const [courses, setCourses] = useState([]);
  const [selectedCourse, setSelectedCourse] = useState(null);
  const [assignments, setAssignments] = useState([]);
  const [selectedAssignment, setSelectedAssignment] = useState(null);
  const [assignmentDetail, setAssignmentDetail] = useState(null);
  const [task, setTask] = useState("");

  const report = (error) => notify(error?.message || "请求未完成，请稍后重试。");
  const loadCanvas = useCallback(async () => {
    try { setCanvas(await requestJson("/tongji/canvas/config")); } catch (error) { report(error); }
  }, []);
  useEffect(() => { loadCanvas(); }, [loadCanvas]);
  const makePlan = async (event) => {
    event.preventDefault();
    if (!major.trim()) return notify("请输入专业名称");
    setCourseBusy(true);
    try {
      setPlan(await requestJson("/tongji/course/plan", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({major, year:Number(year), limit:12})}));
    } catch (error) { report(error); } finally { setCourseBusy(false); }
  };
  const saveCanvas = async (event) => {
    event.preventDefault();
    if (!canvasToken.trim()) return notify("请输入 Canvas access token");
    setCanvasBusy(true);
    try {
      const saved = await requestJson("/tongji/canvas/config", {method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify({base_url:canvas.base_url, token:canvasToken})});
      setCanvas(saved); setCanvasToken(""); notify("Canvas token 已保存在本机；重启后聊天 Agent 也可调用 Canvas 工具。");
    } catch (error) { report(error); } finally { setCanvasBusy(false); }
  };
  const loadCourses = async () => {
    setCanvasBusy(true);
    try { const result = await requestJson("/tongji/canvas/courses"); setCourses(result.courses || []); setSelectedCourse(null); setAssignments([]); setSelectedAssignment(null); setAssignmentDetail(null); }
    catch (error) { report(error); } finally { setCanvasBusy(false); }
  };
  const selectCourse = async (course) => {
    setSelectedCourse(course); setSelectedAssignment(null); setAssignmentDetail(null); setAssignments([]); setCanvasBusy(true);
    try { const result = await requestJson(`/tongji/canvas/courses/${course.id}/assignments`); setAssignments(result.assignments || []); }
    catch (error) { report(error); } finally { setCanvasBusy(false); }
  };
  const selectAssignment = async (assignment) => {
    if (!selectedCourse) return; setSelectedAssignment(assignment); setAssignmentDetail(null); setCanvasBusy(true);
    try { const result = await requestJson(`/tongji/canvas/courses/${selectedCourse.id}/assignments/${assignment.id}`); setAssignmentDetail(result.assignment || null); }
    catch (error) { report(error); } finally { setCanvasBusy(false); }
  };
  const askAI = () => {
    if (!selectedCourse || !selectedAssignment || !assignmentDetail) return notify("请先选择课程和作业，并读取作业详情");
    const instruction = task.trim() || "阅读要求后，帮助我拆解任务、制定完成计划，并在需要时生成可供我审阅的草稿。不要自行提交。";
    onAskAI(`我正在处理 Canvas 作业。课程：${selectedCourse.name}（ID: ${selectedCourse.id}）。作业：${selectedAssignment.name}（ID: ${selectedAssignment.id}）。要求：${assignmentDetail.description_text || "请通过 Canvas 工具读取详情"}。我的请求：${instruction}\n\n请先读取并核验 Canvas 作业详情；只生成或修改本地草稿。任何上传、提交或外部操作都必须先向我请求审批。`);
  };
  return <div className="tongji-overlay" role="dialog" aria-modal="true" aria-labelledby="tongji-title">
    <section className="tongji-panel canvas-terminal-panel">
      <header className="tongji-head"><div><span className="tongji-kicker">TONGJI · CANVAS REMOTE TERMINAL</span><h2 id="tongji-title">Canvas 作业终端</h2></div><button type="button" className="tongji-close" onClick={onClose} aria-label="关闭 Canvas 终端"><Icon name="close"/></button></header>
      <div className="tongji-body"><section className="tongji-section">
        <p>在本机安全保存 token 后，逐层读取课程、作业与要求。向 AI 发出任务会新建或继续普通聊天；提交、上传等外部动作仍会经过审批。</p>
        <form className="tongji-form canvas-form" onSubmit={saveCanvas}><label className="wide">Canvas 地址<input type="url" value={canvas.base_url || ""} onChange={e=>setCanvas(c=>({...c,base_url:e.target.value}))}/></label><label className="wide">Access token<input type="password" value={canvasToken} onChange={e=>setCanvasToken(e.target.value)} placeholder={canvas.configured?"已配置；输入新 token 才会替换":"粘贴 Canvas access token"} autoComplete="off"/></label><button disabled={canvasBusy}>{canvasBusy?"处理中…":"本机保存"}</button><button type="button" className="secondary" onClick={loadCourses} disabled={canvasBusy || !canvas.configured}>读取课程</button></form>
        <div className="tongji-tutorial"><strong>获取 Canvas API token</strong><ol>{(canvas.tutorial?.steps || []).map(step=><li key={step}>{step}</li>)}</ol><small>{canvas.tutorial?.api_base_hint}</small></div>
        <div className="canvas-terminal" aria-busy={canvasBusy}>
          <div className="canvas-terminal-head"><span>REMOTE · READ ONLY UNTIL APPROVED</span>{canvasBusy && <small>正在读取…</small>}</div>
          <div className="canvas-terminal-columns">
            <div className="canvas-terminal-column"><h4>01 · 课程</h4>{courses.length ? courses.map(course=><button type="button" key={course.id} className={selectedCourse?.id===course.id?"selected":""} onClick={()=>selectCourse(course)}><strong>{course.name}</strong><small>{course.course_code || course.term || "Canvas course"}</small></button>) : <p>保存 token 后点击“读取课程”。</p>}</div>
            <div className="canvas-terminal-column"><h4>02 · 作业</h4>{selectedCourse ? (assignments.length ? assignments.map(item=><button type="button" key={item.id} className={selectedAssignment?.id===item.id?"selected":""} onClick={()=>selectAssignment(item)}><strong>{item.name}</strong><small>{item.due_at ? `截止 ${item.due_at}` : "无截止时间"}</small></button>) : <p>该课程没有可读取的作业。</p>) : <p>先从左侧选择课程。</p>}</div>
            <div className="canvas-terminal-column canvas-detail"><h4>03 · 要求与 AI</h4>{assignmentDetail ? <><h5>{assignmentDetail.name}</h5><p className="assignment-description">{assignmentDetail.description_text || "作业没有公开文字说明；可让 AI 进一步读取 Canvas 详情。"}</p><small>提交状态：{assignmentDetail.submission?.workflow_state || (assignmentDetail.has_submitted_submissions ? "已提交" : "未提交")}</small><textarea value={task} onChange={e=>setTask(e.target.value)} placeholder="例如：按要求帮我制定方案，并生成第一版草稿"/><button type="button" className="canvas-ask-ai" onClick={askAI}>交给 AI 协助</button></> : <p>选择作业以读取要求，并在这里向 AI 下达任务。</p>}</div>
          </div>
        </div>
      </section></div>
    </section>
  </div>;
}

function App() {
  // Chat is the neutral entry point; switching to Session is an explicit action
  // from the centered mode control rather than a persisted startup context.
  const [mode, setModeState] = useState("chat");
  const [sidebarOpen, setSidebarOpen] = useState(false);
  const [sessions, setSessions] = useState([]);
  const [chats, setChats] = useState([]);
  const [currentByMode, setCurrentByMode] = useState({session:"", chat:""});
  const currentId = currentByMode[mode] || "";
  const currentKey = ownerKey(mode, currentId);
  const {
    messages, dispatchMsg, runsByOwner, setRunsByOwner, currentRun,
    currentKeyRef, streamAbortRef, setOwnerRun, clearOwnerRun,
  } = useConversationState(currentKey);
  const pendingApproval = currentRun?.pendingApproval || null;
  const loading = !!currentRun;
  const streaming = currentRun?.status === "streaming";
  // Textarea is UNCONTROLLED: React must not own its value, otherwise during
  // IME composition a streaming/upload re-render triggers updateWrapper to
  // reset node.value back to stale state, killing the fcitx5 candidate.
  const [hasText, setHasText] = useState(false);
  const taRef = useRef(null);
  const [attachments, setAttachments] = useState([]);
  const [stagedAttachments, setStagedAttachments] = useState([]);
  const [toast, setToast] = useState("");
  const [rejecting, setRejecting] = useState(false); // reject form expanded?
  const [rejectDraft, setRejectDraft] = useState(""); // user's reject reason
  const [permMode, setPermMode] = useState("ask"); // permission mode (Phase 2)
  const [modelCatalog, setModelCatalog] = useState(null);
  const [modelSelection, setModelSelection] = useState(null);
  const [notice, setNotice] = useState(""); // positive transient toast (auto-approved, rule added)
  const [permTimeout, setPermTimeout] = useState(300); // approval timeout (s), from /permissions (Phase 3)
  const [approvalCountdown, setApprovalCountdown] = useState(0); // live countdown for the pending banner
  const [showTasks, setShowTasks] = useState(false); // scheduler task panel
  const [tasks, setTasks] = useState([]);
  const [taskDraft, setTaskDraft] = useState(defaultTaskDraft);
  const [taskRuns, setTaskRuns] = useState({}); // task_id -> runs[] (expanded)
  const [ctxMenu, setCtxMenu] = useState(null); // { ownerId, mode, x, y } or null
  const [renameTarget, setRenameTarget] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  const [campusPanel, setCampusPanel] = useState("");
  const [showWorkspace, setShowWorkspace] = useState(false);
  const [showNewChat, setShowNewChat] = useState(false);
  const [previewAtt, setPreviewAtt] = useState(null);
  const [theme, setThemeState] = useState(() => normalizeTheme(UI_CONFIG && UI_CONFIG.default_theme));
  const [accent, setAccentState] = useState(() => normalizeAccent(UI_CONFIG && UI_CONFIG.default_accent));
  const [wallpaper, setWallpaperState] = useState("");
  const [dropActive, setDropActive] = useState(false);
  const [uploading, setUploading] = useState(0); // 0=done, 0-100=percent
  // The workspace stage owns the page scrollbar; keeping the ref on that
  // viewport preserves auto-scroll while leaving the message column centered.
  const convRef = useRef(null);
  const composingRef = useRef(false);
  const composerResizeFrameRef = useRef(0);
  const composerResizeRequestRef = useRef(null);
  const refreshAbortRef = useRef(null);
  const creatingChatRef = useRef(false);
  const creatingChatPromiseRef = useRef(null);
  const menuRef = useRef(null);
  const dropCounter = useRef(0);
  const taskStatusRef = useRef({});
  const taskRefreshPendingRef = useRef(false);
  const uiRevisionRef = useRef(Number(UI_CONFIG && UI_CONFIG.revision) || 0);
  const uiSaveChainRef = useRef(Promise.resolve());
  const [cmd, setCmd] = useState({open:false, items:[], replaceFrom:0, selected:0});
  const [wsInit, setWsInit] = useState(null); // {path, name} prefill for the WorkspaceDialog
  const cmdTimer = useRef(null);
  const cmdPopupRef = useRef(null);
  const dispatchingRef = useRef(false); // re-entry guard for slash dispatch (across the async boundary)

  const activeItems = useMemo(() => mode === "chat" ? chats : sessions, [mode, chats, sessions]);
  const validMessages = useMemo(
    () => messages.filter(m => m && m.type),
    [messages],
  );
  const renderedMessages = useMemo(
    () => groupToolRuns(validMessages),
    [validMessages],
  );
  const previewableAttachments = useMemo(
    () => attachments.filter(isNativePreview),
    [attachments],
  );
  const selectedModel = useMemo(
    () => findModel(modelCatalog, modelSelection),
    [modelCatalog, modelSelection],
  );
  const modelReady = !!selectedModel;
  const schedulePreview = useMemo(() => taskPreview(taskDraft), [taskDraft]);

  // IME composition produces several transient input events for one Chinese
  // character. Keep the text box's geometry frozen until composition ends;
  // otherwise Qt WebEngine keeps moving the candidate window. Normal typing
  // is coalesced to one resize per animation frame.
  const scheduleComposerResize = useCallback((textarea, options = {}) => {
    if (!textarea || composingRef.current) return;
    const previous = composerResizeRequestRef.current;
    composerResizeRequestRef.current = {
      textarea,
      mode,
      allowShrink: Boolean(options.allowShrink || previous?.allowShrink),
      forceMeasure: Boolean(options.forceMeasure || previous?.forceMeasure),
    };
    if (composerResizeFrameRef.current) return;
    composerResizeFrameRef.current = requestAnimationFrame(() => {
      composerResizeFrameRef.current = 0;
      const request = composerResizeRequestRef.current;
      composerResizeRequestRef.current = null;
      if (!composingRef.current && request?.textarea.isConnected) {
        resizeComposerTextarea(request.textarea, request.mode, request);
      }
    });
  }, [mode]);

  const setComposerValue = useCallback((value) => {
    const next = String(value || "");
    if (taRef.current) {
      taRef.current.value = next;
      if (!composingRef.current) resizeComposerTextarea(taRef.current, mode, {forceMeasure:true});
    }
    setHasText(next.trim().length > 0);
  }, [mode]);

  useEffect(() => { readWallpaper().then(value=>setWallpaperState(String(value || ""))).catch(()=>{ try { setWallpaperState(localStorage.getItem("tjuclaw.wallpaper") || ""); } catch (error) {} }); }, []);
  const setWallpaper = useCallback((value) => {
    const next = String(value || "");
    setWallpaperState(next);
    writeWallpaper(next).catch(() => {
      try { if (next) localStorage.setItem("tjuclaw.wallpaper", next); else localStorage.removeItem("tjuclaw.wallpaper"); } catch (error) {}
    });
  }, []);

  useEffect(() => {
    const root = document.getElementById("root");
    document.body.classList.toggle("wallpaper-active", Boolean(wallpaper));
    root?.classList.toggle("wallpaper-active", Boolean(wallpaper));
    root?.style.setProperty("--tju-wallpaper", wallpaper ? `url("${wallpaper}")` : "none");
    return () => {
      document.body.classList.remove("wallpaper-active");
      root?.classList.remove("wallpaper-active");
      root?.style.removeProperty("--tju-wallpaper");
    };
  }, [wallpaper]);

  useEffect(() => { loadSessions(); loadChats(); loadPermissions(); }, []);
  useEffect(() => {
    const syncHeight = () => scheduleComposerResize(taRef.current, {forceMeasure:true});
    const frame = requestAnimationFrame(syncHeight);
    window.addEventListener("resize", syncHeight);
    return () => {
      cancelAnimationFrame(frame);
      if (composerResizeFrameRef.current) cancelAnimationFrame(composerResizeFrameRef.current);
      composerResizeFrameRef.current = 0;
      composerResizeRequestRef.current = null;
      window.removeEventListener("resize", syncHeight);
    };
  }, [mode, currentId, scheduleComposerResize]);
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
  useEffect(() => {
    if (!showTasks) return undefined;
    const onKeyDown = event => {
      if (event.key === "Escape") {
        event.preventDefault();
        setShowTasks(false);
      }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [showTasks]);

  const flash = useCallback((msg) => { setToast(msg); setTimeout(() => setToast(""), 4500); }, []);
  const showNotice = useCallback((msg) => { setNotice(msg); setTimeout(() => setNotice(""), 4500); }, []);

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

  // Keep endpoint error handling in the shared adapter. This callback remains
  // stable so existing hooks/components can use it without knowing the
  // transport details.
  const api = useCallback((path, opts) => requestJson(path, opts), []);

  const reloadModelCatalog = useCallback(async () => {
    try {
      const catalog = await api("/models/catalog");
      setModelCatalog(catalog);
      setModelSelection(current => current || effectiveSelection(catalog, null));
      return catalog;
    } catch (error) {
      flash("Couldn't load the model catalog.");
      return null;
    }
  }, [api, flash]);

  useEffect(() => { reloadModelCatalog(); }, [reloadModelCatalog]);
  useEffect(() => {
    const onChanged = () => { void reloadModelCatalog(); };
    window.addEventListener("sjtuclaw-model-catalog-changed", onChanged);
    return () => window.removeEventListener("sjtuclaw-model-catalog-changed", onChanged);
  }, [reloadModelCatalog]);
  useEffect(() => {
    if (!currentId && modelCatalog) setModelSelection(effectiveSelection(modelCatalog, null));
  }, [currentId, mode, modelCatalog]);

  const applyServerUiPreferences = useCallback(latest => {
    if (!latest) return;
    const themes = Array.isArray(latest.themes) ? latest.themes : THEMES;
    const accents = Array.isArray(latest.accents) ? latest.accents : ACCENTS;
    setThemeState(normalizeTheme(latest.default_theme, themes));
    setAccentState(normalizeAccent(latest.default_accent, accents));
    uiRevisionRef.current = Number(latest.revision) || 0;
  }, []);

  const reloadUiPreferences = useCallback(async () => {
    const latest = await requestJson(`/config/ui?entry=${encodeURIComponent(UI_ENTRY)}`);
    applyServerUiPreferences(latest);
    return latest;
  }, [applyServerUiPreferences]);

  const persistUiPreference = useCallback((patch) => {
    // Serialize quick successive theme/accent clicks. Without this queue, two
    // writes from the same tab can carry the same revision and conflict with
    // each other even though there is no genuine cross-tab edit.
    const save = async () => {
      try {
        const result = await requestJson(`/config/ui?entry=${encodeURIComponent(UI_ENTRY)}`, {
          method: "PUT",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({...patch, entry: UI_ENTRY, expected_revision: uiRevisionRef.current}),
        });
        uiRevisionRef.current = Number(result && result.revision) || uiRevisionRef.current + 1;
      } catch (e) {
        try {
          await reloadUiPreferences();
          flash(e?.status === 409
            ? "Appearance changed in another tab. Latest settings restored."
            : `Couldn't save appearance. Saved settings restored.`);
        } catch (reloadError) {
          flash(`Couldn't save appearance: ${e.message}`);
        }
      }
    };
    const queued = uiSaveChainRef.current.then(save, save);
    uiSaveChainRef.current = queued.catch(() => {});
    return queued;
  }, [flash, reloadUiPreferences]);

  const setTheme = useCallback((value) => {
    const next = normalizeTheme(value);
    setThemeState(next);
    void persistUiPreference({default_theme: next});
  }, [persistUiPreference]);

  const setAccent = useCallback((value) => {
    const next = normalizeAccent(value);
    setAccentState(next);
    void persistUiPreference({default_accent: next});
  }, [persistUiPreference]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.style.colorScheme = THEMES.find(t => t.id === theme)?.tone || "dark";
  }, [theme]);
  useEffect(() => {
    document.documentElement.setAttribute("data-accent", accent);
  }, [accent]);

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
      setModelSelection(effectiveSelection(modelCatalog, item.model_selection));
    } catch (e) {
      setPermMode("ask");
    }
  }, [api, currentId, mode, modelCatalog]);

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

  const changeModelSelection = useCallback(async (nextSelection) => {
    if (!nextSelection || loading || streaming || pendingApproval) return;
    if (!currentId) {
      setModelSelection(nextSelection);
      return;
    }
    const previous = modelSelection;
    setModelSelection(nextSelection);
    const base = mode === "chat" ? "/chats/" : "/sessions/";
    try {
      const item = await api(base+currentId, {
        method:"PATCH", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({model_selection:nextSelection}),
      });
      setModelSelection(item.model_selection || nextSelection);
      if (mode === "chat") setChats(items=>items.map(value=>value.chat_id===currentId?{...value,...item}:value));
      else setSessions(items=>items.map(value=>value.session_id===currentId?{...value,...item}:value));
    } catch (error) {
      setModelSelection(previous);
      flash(error?.status===409 ? "Wait for this run to finish before switching models." : "Couldn't switch models.");
    }
  }, [api, currentId, flash, loading, mode, modelSelection, pendingApproval, streaming]);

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
    if (refreshAbortRef.current) refreshAbortRef.current.abort();
    const controller = new AbortController();
    refreshAbortRef.current = controller;
    try {
      const item=await api(base+id, {signal:controller.signal});
      if (currentKeyRef.current === ownerKey(targetMode, id)) {
        dispatchMsg({type:"set", msgs:Array.isArray(item.messages)?item.messages:[]});
      }
    } catch(e) {
      // Refresh is best effort; stale and aborted requests stay quiet.
    } finally {
      if (refreshAbortRef.current === controller) refreshAbortRef.current = null;
    }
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
    const id = setInterval(() => {
      if (document.visibilityState !== "hidden") pollTasks();
    }, 4000);
    const onVisibility = () => {
      if (document.visibilityState === "visible") pollTasks();
    };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      cancelled = true;
      clearInterval(id);
      document.removeEventListener("visibilitychange", onVisibility);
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
    setSidebarOpen(false);
    if (id === currentByMode[targetMode] && targetMode === mode) return;
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    // Defer setCurrentId until the session validates; a 404 (typo / stale id)
    // must leave the UI on the previous session, not a phantom one.
    try {
      const item = await api(base+id);
      setPreviewAtt(null);
      setStagedAttachments([]);
      setComposerValue("");
      setModeState(targetMode);
      setCurrentByMode(prev => ({...prev, [targetMode]: id}));
      currentKeyRef.current = ownerKey(targetMode, id);
      setPermMode(item.approval_mode || "ask");
      setModelSelection(effectiveSelection(modelCatalog, item.model_selection));
      setRejecting(false);
      setRejectDraft("");
      dispatchMsg({type:"set", msgs:Array.isArray(item.messages)?item.messages:[]});
      await loadAttachments(id, targetMode);
    } catch(e) { flash(`Couldn't load this ${targetMode}.`); }
  };

  const changeContextMode = async (targetMode) => {
    if (targetMode === mode) return;
    setSidebarOpen(false);
    setShowTasks(false);
    setPreviewAtt(null);
    setAttachments([]);
    setStagedAttachments([]);
    setModeState(targetMode);
    setComposerValue("");
    setCmd({open:false, items:[], replaceFrom:0, selected:0});
    const id = selectedContextForMode(currentByMode, targetMode);
    if (id) await switchContext(id, targetMode);
    else {
      currentKeyRef.current = "";
      setPermMode("ask");
      setModelSelection(effectiveSelection(modelCatalog, null));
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
        setStagedAttachments([]);
        setPermMode("ask");
        setModelSelection(effectiveSelection(modelCatalog, null));
        dispatchMsg({type:"set", msgs:[]});
      }
    } catch(e) { flash(`Couldn't delete that ${targetMode}.`); }
  };

  /* ── Session creation (shared by the dialog and /session new) ─────── */
  const createSession = async (workspace, title) => {
    const r = await fetch(API+"/sessions", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({workspace, title: title || "New Session", model_selection:modelSelection || effectiveSelection(modelCatalog, null)})});
    if (!r.ok) { let d={}; try{d=await r.json();}catch(e){} throw new Error(d.detail || ("HTTP "+r.status)); }
    const s = await r.json();
    await onSessionCreated(s);
    return s;
  };

  const createChat = async (title) => {
    const r = await fetch(API+"/chats", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({title: title || "New Chat", model_selection:modelSelection || effectiveSelection(modelCatalog, null)})});
    if (!r.ok) throw new Error("HTTP "+r.status);
    const chat = await r.json();
    setChats(p => [...p, chat]);
    await switchContext(chat.chat_id, "chat");
    return chat;
  };

  const ensureChat = async (title="New Chat") => {
    if (mode === "chat" && currentId) return {chat_id: currentId};
    if (!creatingChatPromiseRef.current) {
      creatingChatPromiseRef.current = createChat(title)
        .finally(() => { creatingChatPromiseRef.current = null; });
    }
    return creatingChatPromiseRef.current;
  };

  /* ── Slash commands (Runtime-owned: complete + dispatch via Gateway) ── */
  const scheduleComplete = (v) => {
    if (cmdTimer.current) clearTimeout(cmdTimer.current);
    if (mode === "chat") {
      // Avoid a no-op React render for every IME composition update in Chat.
      setCmd(current => current.open || current.items.length ? {open:false, items:[], replaceFrom:0, selected:0} : current);
      return;
    }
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
    setComposerValue(nv);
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
    setComposerValue("");
    const restore = () => setComposerValue(text);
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
    if (!modelReady) { flash("Choose an available model before sending."); return; }
    if (loading || dispatchingRef.current) return;  // don't dispatch/send while a chat stream or command dispatch is active
    if (v.trim().startsWith("/") && mode === "session") dispatchSlashCommand(v);
    else send(v);
  };

  const loadAttachments = async (id, targetMode=mode) => {
    try { const d=await api("/attachments?"+ownerQuery(targetMode, id)); if (Array.isArray(d)) setAttachments(d); } catch(e) { setAttachments([]); }
  };

  /* ── Upload (click + drag-drop) ───────────────────────────────── */
  const uploadFile = useCallback(async (file, source) => {
    if (!file) return;
    let uploadOwnerId = currentId;
    let uploadMode = mode;
    if (!uploadOwnerId && uploadMode === "chat") {
      try {
        const chat = await ensureChat(file.name ? `Chat about ${file.name}`.slice(0, 48) : "New Chat");
        uploadOwnerId = chat.chat_id;
        uploadMode = "chat";
      } catch (e) {
        flash("Couldn't start a chat for this attachment.");
        return;
      }
    }
    if (!uploadOwnerId) return;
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
          setStagedAttachments(p => [...p.filter(item => item.attachment_id !== a.attachment_id), a]);
          if (isNativePreview(a)) setPreviewAtt(a);
          dispatchMsg({type:"add-uploaded", attachment:a});
        } catch(e) {
          dispatchMsg({type:"add-uploaded", filename:file.name});
        }
        setUploading(0);
      } else { flash("Upload failed."); setUploading(0); }
    };
    xhr.onerror = () => { flash("Upload failed."); setUploading(0); };
    xhr.open("POST", API+"/attachments?"+ownerQuery(uploadMode, uploadOwnerId)+"&source="+encodeURIComponent(source||"web_upload"));
    xhr.send(fd);
    if (taRef.current) taRef.current.focus();
  }, [currentId, flash, mode]);

  const removeStagedAttachment = useCallback(async (attachment) => {
    if (!attachment || !currentId) return;
    try {
      const response = await fetch(
        API+"/attachments/"+encodeURIComponent(attachment.attachment_id)+"?"+ownerQuery(mode, currentId),
        {method:"DELETE"},
      );
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      setStagedAttachments(items => items.filter(item => item.attachment_id !== attachment.attachment_id));
      setAttachments(items => items.filter(item => item.attachment_id !== attachment.attachment_id));
      if (previewAtt?.attachment_id === attachment.attachment_id) setPreviewAtt(null);
    } catch (e) {
      flash("Couldn't remove the attachment.");
    }
  }, [currentId, flash, mode, previewAtt]);

  const onFileInput = (e) => { const f = e.target.files[0]; if (f) uploadFile(f, "web_upload"); e.target.value=""; };

  /* paste a file (e.g. screenshot / copied file) -> source=paste */
  const onPaste = useCallback((e) => {
    if (!currentId && mode !== "chat") return;
    const items = e.clipboardData && e.clipboardData.items;
    if (!items) return;
    for (const it of items) {
      if (it.kind === "file") {
        const f = it.getAsFile();
        if (f) uploadFile(f, "paste");
      }
    }
  }, [currentId, mode, uploadFile]);

  /* drag-drop */
  const onDragOver = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    if (!currentId && mode !== "chat") return;
    e.dataTransfer.dropEffect = "copy";
    dropCounter.current++;
    if (dropCounter.current === 1) setDropActive(true);
  }, [currentId, mode]);
  const onDragLeave = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    dropCounter.current--;
    if (dropCounter.current <= 0) { dropCounter.current = 0; setDropActive(false); }
  }, []);
  const onDrop = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    dropCounter.current = 0; setDropActive(false);
    if (!currentId && mode !== "chat") return;
    const files = Array.from(e.dataTransfer.files||[]);
    for (const f of files) uploadFile(f, "drag_drop");
  }, [currentId, mode, uploadFile]);

  /* ── Abort ─────────────────────────────────────────────────────── */
  const abortChat = useCallback(async () => {
    if (!currentId || (!loading && !streaming && !pendingApproval)) return;
    // Stop updating the browser immediately; the backend abort request below
    // remains responsible for stopping the runtime itself.
    if (streamAbortRef.current) streamAbortRef.current.abort();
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
    const body = text.trim();
    let runOwnerId = currentId;
    if (!runOwnerId && runMode === "chat") {
      if (creatingChatRef.current) return;
      creatingChatRef.current = true;
      try {
        const created = await ensureChat(body.slice(0, 48) || "New Chat");
        runOwnerId = created.chat_id;
      } catch (e) {
        flash("Couldn't start a chat.");
        return;
      } finally {
        creatingChatRef.current = false;
      }
    }
    if (!runOwnerId) { flash("Choose a workspace first."); return; }
    const runKey = ownerKey(runMode, runOwnerId);
    if (runsByOwner[runKey]) return;
    const isViewingRun = () => currentKeyRef.current === runKey;
    dispatchMsg({type:"add", msg:{type:"user", content:body}});
    dispatchMsg({type:"add", msg:{type:"assistant", content:""}}); // placeholder for streaming
    setComposerValue("");
    setStagedAttachments([]);
    setOwnerRun(runKey, {status:"streaming", mode:runMode, ownerId:runOwnerId, pendingApproval:null, startedAt:Date.now()});
    const controller = new AbortController();
    streamAbortRef.current = controller;
    let queuedText = "";
    let frameId = 0;
    const flushText = () => {
      frameId = 0;
      if (!queuedText) return;
      const textChunk = queuedText;
      queuedText = "";
      if (isViewingRun()) dispatchMsg({type:"widen", text:textChunk});
    };
    const queueText = (textChunk) => {
      queuedText += String(textChunk || "");
      if (!frameId) frameId = requestAnimationFrame(flushText);
    };
    let terminalError = "";
    try {
      const reqBody = runMode === "chat"
        ? {chat_id:runOwnerId, context_type:"chat", message:body, stream:true}
        : {session_id:runOwnerId, context_type:"session", message:body, stream:true};
      if (skillName) reqBody.skill = skillName;
      const resp = await fetch(API+"/chat/stream", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(reqBody),
        signal:controller.signal,
      });
      if (!resp.ok) throw new Error(`HTTP ${resp.status}`);
      const reader = resp.body.getReader();
      for await (const ev of parseSSE(reader)) {
        if (ev.type === "text") {
          if (isViewingRun()) queueText(ev.text);
        } else if (ev.type === "tool_call") {
          flushText();
          if (isViewingRun()) dispatchMsg({type:"add-tool", tool_call_id:ev.tool_call_id, tool_name:ev.tool_name, arguments:ev.arguments});
        } else if (ev.type === "tool_result") {
          flushText();
          if (isViewingRun()) dispatchMsg({type:"add-result", tool_call_id:ev.tool_call_id, tool_name:ev.tool_name, result:ev.result, is_error:ev.is_error});
        } else if (ev.type === "done") {
          flushText();
        } else if (ev.type === "image") {
          if (isViewingRun()) {
            dispatchMsg({type:"add-image", attachment_id:ev.attachment_id, filename:ev.filename, mime_type:ev.mime_type});
            setAttachments(a => [...a, {attachment_id:ev.attachment_id, filename:ev.filename, mime_type:ev.mime_type, size:0}]);
          }
        } else if (ev.type === "error") {
          terminalError = String(ev.detail || "Unknown agent error");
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
      flushText();
      if (runMode === "chat") await loadChats();
      else await loadSessions();
    } catch(er) {
      if (er.name !== "AbortError") {
        terminalError = "Couldn't reach the agent. " + er.message;
        if (isViewingRun()) dispatchMsg({type:"add-error", content:terminalError});
        else flash(`Background ${runMode} failed: ${er.message}`);
      }
    } finally {
      if (frameId) cancelAnimationFrame(frameId);
      flushText();
      if (streamAbortRef.current === controller) streamAbortRef.current = null;
      clearOwnerRun(runKey);
      if (isViewingRun()) {
        await refreshMessages(runOwnerId, runMode);
        // History refresh intentionally replaces optimistic stream messages.
        // The durable failure entry omits provider details, so restore the SSE
        // diagnostic after refresh instead of letting it flash once and vanish.
        if (terminalError) dispatchMsg({type:"add-error", content:terminalError});
      }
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
    const menuWidth = 184;
    const menuHeight = 96;
    const x = Math.max(8, Math.min(ev.clientX, window.innerWidth - menuWidth - 8));
    const y = Math.max(8, Math.min(ev.clientY, window.innerHeight - menuHeight - 8));
    setCtxMenu({ ownerId, mode:targetMode, x, y });
  };

  const empty = messages.length===0 && !loading;
  return (
    <>
      {sidebarOpen && <button className="sidebar-scrim" type="button" aria-label="Close navigation"
        onClick={()=>setSidebarOpen(false)} />}
      <aside className={"sidebar"+(sidebarOpen ? " open" : "")}>
        <div className="brand">
          <span className="brand-mark">
            <img className="brand-symbol" src="/static/openclaw.svg" alt="OpenClaw" />
            <span className="brand-copy"><strong>TJUclaw</strong></span>
          </span>
          <button className="sidebar-toggle" type="button" onClick={()=>setSidebarOpen(false)} aria-label="Close navigation">‹</button>
        </div>
        <div className="side-top">
          <button className={"side-btn new-sess "+(mode==="chat"?"new-chat":"")} onClick={startContext}>
            <span aria-hidden="true"><Icon name="plus"/></span>
            <span>New {mode === "chat" ? "chat" : "session"}</span>
          </button>
          <button className="side-btn settings" onClick={() => setShowSettings(true)}>
            <span aria-hidden="true"><Icon name="settings"/></span>
            <span>Settings</span>
          </button>
          <button className="side-btn tasks" onClick={openTasks} title="Tasks">
            <span aria-hidden="true"><Icon name="tasks"/></span>
            <span>Tasks</span>
          </button>
          <button className="side-btn campus" onClick={() => setCampusPanel("course")} title="选课方案">
            <span aria-hidden="true"><Icon name="tasks"/></span>
            <span>选课方案</span>
          </button>
          <button className="side-btn campus" onClick={() => setCampusPanel("canvas")} title="Canvas 作业终端">
            <span aria-hidden="true"><Icon name="files"/></span>
            <span>Canvas 终端</span>
          </button>
        </div>
        <div className="drawer-label">Recents</div>
        <div className="session-list">
          {activeItems.map(item => {
            const ownerId = contextId(item, mode);
            const wsName = item.workspace ? (item.workspace.split("/").filter(Boolean).pop() || item.workspace) : "";
            const ownerRun = runsByOwner[ownerKey(mode, ownerId)];
            const runKind = ownerRun?.pendingApproval ? "approval" : ownerRun ? "running" : "";
            return (
            <div key={ownerId} className={"session context-item "+mode+(ownerId===currentId?" active":"")}
              role="button" tabIndex={0} aria-current={ownerId===currentId ? "page" : undefined}
              onClick={()=>switchContext(ownerId, mode)}
              onKeyDown={event => {
                if (event.target !== event.currentTarget) return;
                if (event.key === "Enter" || event.key === " ") {
                  event.preventDefault();
                  switchContext(ownerId, mode);
                }
              }} title={item.workspace||item.title}>
              <div className="session-meta">
                <span className="session-title">{item.title}</span>
                {mode !== "chat" && wsName && <span className="session-ws">📁 {wsName}</span>}
              </div>
              {ownerRun && <span className={"run-badge "+runKind}>{runKind === "approval" ? "Approval" : "Running"}</span>}
              <span className="session-id">{short(ownerId)}</span>
              <button className="more-btn" onClick={(e)=>showCtx(ownerId,mode,e)}
                aria-label={`More options for ${item.title}`} title="More options">⋯</button>
            </div>
            );
          })}
        </div>
      </aside>

      {/* context menu */}
      {ctxMenu && (
        <div ref={menuRef} className="ctx-menu" role="menu" style={{left:ctxMenu.x+"px",top:ctxMenu.y+"px"}}>
          <button className="ctx-item" role="menuitem" onClick={()=>{
            const source = ctxMenu.mode === "chat" ? chats : sessions;
            setCtxMenu(null);
            setRenameTarget({item:source.find(x=>contextId(x,ctxMenu.mode)===ctxMenu.ownerId)||null, mode:ctxMenu.mode});
          }}>Rename</button>
          <button className="ctx-item danger" role="menuitem" onClick={()=>deleteContext(ctxMenu.ownerId,ctxMenu.mode)}>Delete</button>
        </div>
      )}
      {renameTarget && renameTarget.item && <RenameDialog item={renameTarget.item} mode={renameTarget.mode}
        onRename={(id,name)=>renameContext(id,name,renameTarget.mode)} onClose={()=>setRenameTarget(null)}/>}
      {showNewChat && <NewChatDialog onCreate={createChat} onClose={()=>setShowNewChat(false)}/>}
      {showSettings && (
        <SettingsDialog onClose={()=>setShowSettings(false)} theme={theme} setTheme={setTheme}
          accent={accent} setAccent={setAccent} wallpaper={wallpaper} setWallpaper={setWallpaper}/>
      )}
      {campusPanel === "course" && <CoursePlanner onClose={()=>setCampusPanel("")} notify={flash}/>}
      {campusPanel === "canvas" && <CanvasTerminal onClose={()=>setCampusPanel("")} notify={flash} onAskAI={(prompt)=>{ setCampusPanel(""); send(prompt); }}/>}
      {showWorkspace && <WorkspaceDialog
        onClose={()=>{setShowWorkspace(false); setWsInit(null);}}
        createSession={createSession}
        initialPath={wsInit ? wsInit.path : ""}
        initialTitle={wsInit ? wsInit.name : ""}/>}

      <main className="main" onDragOver={onDragOver} onDragLeave={onDragLeave} onDrop={onDrop} onPaste={onPaste}>
        <header className="topbar">
          <button className="mobile-nav-btn" type="button" onClick={()=>setSidebarOpen(true)} aria-label="Open navigation"><Icon name="menu"/></button>
          <nav className="topbar-mode-switch" role="tablist" aria-label="Conversation mode">
            <button role="tab" aria-selected={mode==="chat"} className={mode==="chat"?"active":""}
              onClick={()=>changeContextMode("chat")}>Chat</button>
            <button role="tab" aria-selected={mode==="session"} className={mode==="session"?"active":""}
              onClick={()=>changeContextMode("session")}>Session</button>
          </nav>
        </header>
        <div className={"workspace-stage"+(previewAtt?" has-preview":"")} ref={convRef}>
          <div className="conversation">
            <div className={"drop-zone"+(dropActive?" active":"")}>Drop files here</div>
            {!currentId && empty ? (mode === "chat" ? <ChatHero/> : <Hero onStart={startContext}/>) : empty ? <div className="empty-mini">{mode === "chat" ? "Start a conversation." : "Send a message to start working with the agent."}</div> : (
              <>
                {renderedMessages.map((m,i,grouped) => {
                  const isLast = i===grouped.length-1;
                  const s = streaming && isLast && m.type==="assistant";
                  if (m.type === "tool_group") return <MemoizedToolGroup key={i} group={m}/>;
                  return <MemoizedStep key={i} msg={m} streaming={s} ownerId={currentId} ownerType={mode} onPreviewImage={setPreviewAtt}/>;
                })}
                {loading && !streaming && !pendingApproval && <Pending/>}
              </>
            )}
          </div>
          {previewAtt && <AttachmentPreviewPanel att={previewAtt} attachments={attachments}
            ownerId={currentId} ownerType={mode} onSelect={setPreviewAtt} onClose={()=>setPreviewAtt(null)}/>}
        </div>
        {(mode === "chat" || currentId) && <div className={"composer "+mode+"-composer"}>
          {cmd.open && cmd.items.length>0 && (
            <CommandPopup items={cmd.items} selected={cmd.selected} onSelect={pickCmd} popupRef={cmdPopupRef}/>
          )}
          {uploading>0 && <div className="upload-progress"><div className="upload-progress-fill" style={{transform:`scaleX(${uploading/100})`}}></div></div>}
          <div className={"composer-row"+(mode === "session" ? " is-expanded" : "")}>
            {stagedAttachments.length > 0 && (
              <div className="composer-attachments" aria-label="Attachments ready to send">
                {stagedAttachments.map(attachment => (
                  <div className="composer-attachment" key={attachment.attachment_id}>
                    <button className="composer-attachment-open" type="button"
                      onClick={()=>isNativePreview(attachment) && setPreviewAtt(attachment)}
                      disabled={!isNativePreview(attachment)}
                      title={isNativePreview(attachment) ? "Preview attachment" : attachment.filename}>
                      <Icon name="files" size={15}/>
                      <span>{attachment.filename}</span>
                    </button>
                    <button className="composer-attachment-remove" type="button"
                      onClick={()=>removeStagedAttachment(attachment)}
                      title="Remove attachment" aria-label={`Remove ${attachment.filename}`}>
                      <Icon name="close" size={14}/>
                    </button>
                  </div>
                ))}
              </div>
            )}
            <textarea ref={taRef} defaultValue=""
                      aria-label={mode === "chat" ? "Chat message" : "Session instructions"}
                      onChange={e => {
                        setHasText(e.target.value.trim().length > 0);
                        const inputType = e.nativeEvent?.inputType || "";
                        scheduleComposerResize(e.currentTarget, {allowShrink:inputType.startsWith("delete")});
                        scheduleComplete(e.target.value);
                      }}
                      onKeyDown={onKey}
                      onCompositionStart={() => {
                        composingRef.current = true;
                        if (composerResizeFrameRef.current) cancelAnimationFrame(composerResizeFrameRef.current);
                        composerResizeFrameRef.current = 0;
                        composerResizeRequestRef.current = null;
                      }}
                      onCompositionEnd={e => {
                        composingRef.current = false;
                        // One measurement after committing the candidate is enough.
                        scheduleComposerResize(e.currentTarget, {forceMeasure:true});
                      }}
                      placeholder={mode === "chat" ? "Message TJUclaw" : "Describe what you need done…"}
                      rows={mode === "session" ? 3 : 1}/>
            <div className="composer-actions">
              <div className="composer-leading">
              <label className="attach-btn" title="Attach a file">
                <span><Icon name="paperclip"/></span>
                <input type="file" onChange={onFileInput}/>
              </label>
              {previewableAttachments.length > 0 && (
                <button className={"files-btn"+(previewAtt?" active":"")} type="button"
                  onClick={()=>setPreviewAtt(previewAtt ? null : previewableAttachments[previewableAttachments.length-1])}
                  title={previewAtt ? "Close attachment preview" : "Preview files"}>
                  <span className="files-btn-mark"><Icon name="files" size={16}/></span>
                  <small>{previewableAttachments.length}</small>
                </button>
              )}
              {currentId && <PermissionPicker value={permMode} onChange={changeMode}/>}
              </div>
              <div className="composer-trailing">
                <ModelPicker catalog={modelCatalog} selection={modelSelection}
                  onChange={changeModelSelection}
                  disabled={!modelCatalog||loading||streaming||!!pendingApproval}/>
                <button className={"send-btn"+(loading||streaming||pendingApproval?" running":"")}
                    onClick={loading||streaming||pendingApproval ? abortChat : submitInput}
                    disabled={(loading||streaming||!!pendingApproval) ? false : (!hasText||!modelReady)}
                    title={loading||streaming?"Click to abort…":pendingApproval?"Click to abort (waiting for approval)":"Send message"}>
                  {loading||streaming||pendingApproval ? <Icon name="stop" size={16}/> : <Icon name="send" size={18}/>}
                </button>
              </div>
            </div>
          </div>
        </div>}
      </main>
      {toast && <div className="toast" role="alert">{toast}</div>}
      {notice && <div className="toast toast-ok" role="status" aria-live="polite">{notice}</div>}
      {pendingApproval && (
        <div className="approval-banner" role="dialog" aria-label="Tool approval request">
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
      {showTasks && (
        <div className="hist-overlay" onClick={()=>setShowTasks(false)}>
          <div className="hist-panel tasks-panel" role="dialog" aria-modal="true"
            aria-labelledby="tasks-dialog-title" onClick={e=>e.stopPropagation()}>
            <div className="hist-head">
              <span id="tasks-dialog-title">Scheduled tasks</span>
              <button className="hist-refresh" onClick={openTasks} title="Refresh" aria-label="Refresh tasks">↻</button>
              <button className="hist-close" onClick={()=>setShowTasks(false)} aria-label="Close tasks">✕</button>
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
                      <button type="button" role="tab" aria-selected={taskDraft.kind==="once"}
                        className={taskDraft.kind==="once"?"active":""}
                        onClick={()=>setTaskDraft(d=>({...d, kind:"once"}))}>One-shot</button>
                      <button type="button" role="tab" aria-selected={taskDraft.kind==="recurring"}
                        className={taskDraft.kind==="recurring"?"active":""}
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
                    <span>Add task</span>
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

createRoot(document.getElementById("root")).render(<App/>);
