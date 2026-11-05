import React, { useState, useEffect, useRef, useCallback, useMemo, createContext, useContext } from "react";
import { createPortal } from "react-dom";
import { createRoot } from "react-dom/client";
import { API, ApiError, errorMessage, parseSSE, requestJson, responseError } from "./lib/api.js";
import {
  approvalImageIds, contextId, ownerKey, ownerQuery, selectedContextForMode, selectionAfterDelete,
  isNativePreview, isTextAttachment, isRasterAttachment, formatRunDuration, fmtSize, fmtTime, fmtTaskTime,
  WEEKDAYS, pad2, localDateInputValue, localTimeInputValue, isoWithLocalOffset,
  localDateTimeToIso, literalGlob,
} from "./lib/context.js";
import { renderAssistantMarkdown, MAX_ASSISTANT_SOURCE, highlightAttachment, whenMathReady } from "./lib/markdown.js";
import {
  asCopyText, isLongToolText,
  groupRunMessages, groupToolRuns,
  dropRedundantAttachmentChips, groupImageRuns,
} from "./lib/messages.js";
import { resizeComposerTextarea } from "./lib/composer.js";
import {
  addDraftAttachment, consumeDraft, draftKey, loadDrafts, migrateDraft, reconcileDraft,
  removeDraftAttachment, removeDraftKey, saveDrafts, setDraftText,
} from "./lib/drafts.js";
import { clearPending, restorePending } from "./lib/runs.js";
// `t` is already taken by theme/option lambdas throughout this file, so the translator is aliased.
import { t as tr, tOr, setLocale as applyLocale, normalizeLocale, currentLocale, LOCALES, LOCALE_LABELS, messageText, intlLocale } from "./lib/i18n.js";
import { DEFAULT_EFFORT, EFFORT_LEVELS, effectiveSelection, findModel, modelEntries, modelLabel, selectionForModel, validateCatalogDraft, parseContextSize, formatContextSize } from "./lib/models.js";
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
  if (name === "download") return <svg {...common}><path d="M12 3v12m-4-4 4 4 4-4M5 16v4h14v-4"/></svg>;
  if (name === "refresh") return <svg {...common}><path d="M20 7v5h-5M4 17v-5h5"/><path d="M6.1 7a7 7 0 0 1 11.6-1L20 9M4 15l2.3 3A7 7 0 0 0 17.9 17"/></svg>;
  if (name === "folder") return <svg {...common}><path d="M3 7a2 2 0 0 1 2-2h5l2 2h7a2 2 0 0 1 2 2v10H3Z"/></svg>;
  if (name === "tool") return <svg {...common}><path d="m14 6 4 4M14 6l1-3a6 6 0 0 1 6 6l-3 1-9 10a3 3 0 0 1-4-4Z"/></svg>;
  if (name === "help") return <svg {...common}><circle cx="12" cy="12" r="9"/><path d="M9.5 9a2.5 2.5 0 1 1 3.5 2.3c-1 .5-1 1-1 2M12 17h.01"/></svg>;
  if (name === "warning") return <svg {...common}><path d="m12 3 10 18H2Z"/><path d="M12 9v5m0 3h.01"/></svg>;
  if (name === "more") return <svg {...common}><circle cx="5" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="19" cy="12" r="1"/></svg>;
  if (name === "copy") return <svg {...common}><rect x="8" y="8" width="11" height="11" rx="2"/><path d="M16 8V6.8A1.8 1.8 0 0 0 14.2 5H6.8A1.8 1.8 0 0 0 5 6.8v7.4A1.8 1.8 0 0 0 6.8 16H8"/></svg>;
  return null;
}

function CopyButton({ text, label=tr("common.copyMessage") }) {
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
    title={copied ? tr("common.copied") : label} aria-label={copied ? tr("common.copied") : label}>
    <Icon name={copied ? "check" : "copy"} size={15}/>
  </button>;
}

function StepFrame({ kind, copyText, children, streaming=false }) {
  return (
    <div className={"step step-"+kind+(streaming?" step-streaming":"")}>
      <div className="gutter"><span className="node"></span></div>
      <div className="step-body">
        {children}
        {kind !== "tool_group" && asCopyText(copyText).trim() && <div className="message-actions"><CopyButton text={copyText}/></div>}
      </div>
    </div>
  );
}

function ToolDisclosure({ kind, toolName, text, isError=false, open=false }) {
  let parsed;
  try { parsed = typeof text === "string" ? JSON.parse(text) : text; } catch {}
  const wrapped = kind !== "call" && parsed && typeof parsed.truncated === "boolean" && "content" in parsed;
  const value = asCopyText(wrapped ? parsed.content : text);
  const isCall = kind === "call";
  const truncation = wrapped && parsed.truncated ? <span className="result-status">{tr("result.truncated")}</span> : null;
  const long = isLongToolText(value, isCall ? 140 : 300, isCall ? 4 : 7);
  if (!long) {
    return isCall
      ? <div className="tool-chip"><span className="tool-name">{toolName}</span><span className="tool-args">{value}</span></div>
      : <>{isError && <div className="observation-label">{tr("result.toolError")}</div>}{truncation}<div className={"observation"+(isError?" error":"")}>{value}</div></>;
  }
  const summary = value.split("\n").find(line => line.trim()) || "";
  return (
    <details open={open} className={"tool-disclosure "+(isCall?"call":"result")+(isError?" error":"")}>
      <summary>
        {isError && <span className="tool-disclosure-kind">{tr("result.toolErrorHeading")}</span>}
        {truncation}
        {toolName && <span className="tool-disclosure-name">{toolName}</span>}
        <span className="tool-disclosure-preview">{summary}</span>
        <span className="tool-disclosure-arrow">⌄</span>
      </summary>
      <pre>{value}</pre>
    </details>
  );
}

function ToolGroup({ group }) {
  return <StepFrame kind="tool_group">
    <div className="tool-chain-core">
      {(group.steps || []).map((step, index) => {
        const call = step.call;
        const result = step.result;
        const toolName = call?.tool_name || result?.tool_name || tr("common.tool");
        return <div className={"tool-chain-row"+(result?.is_error ? " error" : "")} key={(step.id||toolName)+"-"+index}>
          <div className="tool-chain-detail">
            <div className="tool-chain-row-head"><span>{toolName}</span>{result?.is_error && <small>{tr("tasks.status.failed")}</small>}</div>
            {call && <ToolDisclosure kind="call" text={asCopyText(call.arguments || {})}/>}
            {result && <ToolDisclosure kind="result" text={asCopyText(result.result)} isError={!!result.is_error}/>}
          </div>
        </div>;
      })}
    </div>
  </StepFrame>;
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
        <span className="attach-record-name"><Icon name="paperclip" size={16}/><span>{att.filename}</span></span>
        {meta && <span className="attach-record-meta">{meta}</span>}
      </button>
      <div className="attach-record-actions">
        {canPreview && <button type="button" className="attach-record-open" onClick={()=>onPreview && onPreview(att)}>{tr("preview.open")} ↗</button>}
        {downloadUrl && <a className="attach-download" href={downloadUrl} download={att.filename} title={tr("common.download", {filename: att.filename})} aria-label={tr("common.download", {filename: att.filename})}><Icon name="download" size={16}/></a>}
      </div>
    </div>
  );
}

/* ── Step component ──────────────────────────────────────────────── */
function imageAttachmentOf(msg) {
  return {
    attachment_id: msg.attachment_id,
    filename: msg.filename || tr("attachments.generated"),
    mime_type: msg.mime_type || "image/png",
  };
}

function ImageTile({ att, ownerId, ownerType, onPreviewImage }) {
  const url = API + "/attachments/" + att.attachment_id + "?" + ownerQuery(ownerType, ownerId);
  return (
    <div className="conversation-image">
      <button type="button" className="conversation-image-preview" onClick={()=>onPreviewImage && onPreviewImage(att)} title={tr("preview.image")}>
        <img src={url + "&inline=true"} alt={att.filename}/>
      </button>
      <a className="conversation-image-download" href={url} download={att.filename} title={tr("common.download", {filename: att.filename})}><Icon name="download" size={16}/></a>
    </div>
  );
}

function ImageGroup({ group, ownerId, ownerType, onPreviewImage }) {
  const images = group.images.map(imageAttachmentOf);
  return (
    <StepFrame kind="image" copyText={images.map(att => att.filename).join("\n")}>
      <div className="conversation-image-grid">
        {images.map(att => <ImageTile key={att.attachment_id} att={att} ownerId={ownerId}
          ownerType={ownerType} onPreviewImage={onPreviewImage}/>)}
      </div>
    </StepFrame>
  );
}

function AssistantBody({ content, streaming, ownerId, ownerType }) {
  const [limit, setLimit] = useState(MAX_ASSISTANT_SOURCE);
  const clipped = content.length > limit;
  return <div className="paper">
    <div className="paper-body" dangerouslySetInnerHTML={{__html: renderAssistantMarkdown(content, {
      streaming, attachmentQuery:ownerQuery(ownerType, ownerId), maxChars:limit,
    }) + (streaming && !clipped ? "<span class='streaming-cursor'></span>" : "")}}/>
    {clipped && <button type="button" className="inline-action assistant-show-more"
      onClick={()=>setLimit(current=>current+MAX_ASSISTANT_SOURCE)}>{tr("common.showMore")}</button>}
  </div>;
}

function Step({ msg, streaming, ownerId, ownerType, onPreviewImage }) {
  const t = msg.type;
  if (t === "user") return <StepFrame kind="user" copyText={msg.content}><div className="user-prompt">{msg.content}</div></StepFrame>;
  if (t === "assistant") return (
    <StepFrame kind="assistant" streaming={streaming} copyText={msg.content||""}>
      <AssistantBody content={msg.content||""} streaming={streaming} ownerId={ownerId} ownerType={ownerType}/>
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
    return (
      <StepFrame kind="image" copyText={msg.filename||tr("attachments.generated")}>
        <ImageTile att={imageAttachmentOf(msg)} ownerId={ownerId} ownerType={ownerType} onPreviewImage={onPreviewImage}/>
      </StepFrame>);
  }
  if (t === "error") { const content=messageText(msg.ui_message,msg.content); return <StepFrame kind="error" copyText={content}><div className="error-card">{content}</div></StepFrame>; }
  if (t === "cmd") {
    const r = msg.result||{}; const lines = Array.isArray(r.lines)?r.lines:[];
    const title=messageText(r.title_ui,r.title);
    const shownLines=lines.map((line,index)=>messageText(r.lines_ui?.[index],line));
    const text = [title, ...shownLines].filter(Boolean).join("\n");
    return <StepFrame kind="cmd" copyText={text}><div className="cmd-result">{title && <div className="cmd-result-title">{title}</div>}{shownLines.map((l,i)=><div key={i} className="cmd-result-line">{l}</div>)}</div></StepFrame>;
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
    const meta = m ? fmtSize(Number(m[2])) : "";
    const att = {attachment_id:idMatch ? idMatch[1] : "", filename, mime_type:m ? m[3] : ""};
    return <StepFrame kind="user" copyText={filename}><ConversationAttachment att={att} meta={meta} ownerId={ownerId} ownerType={ownerType} onPreview={onPreviewImage}/></StepFrame>;
  }
  return null;
}

function StreamingCursor() {
  return (
    <div className="step step-assistant step-streaming">
      <div className="gutter"><span className="node"></span></div>
      <div className="step-body">
        <div className="paper"><div className="paper-body"><span className="streaming-cursor"></span></div></div>
      </div>
    </div>
  );
}

const MemoizedStep = React.memo(Step);
const MemoizedToolGroup = React.memo(ToolGroup);
const MemoizedImageGroup = React.memo(ImageGroup);

// Coalesce streaming renders to at most one per interval (prompts/markdown.md
// §16). 32ms measured as the smallest interval that cuts burst render_count
// ~73% (86->23) and parse_amplification ~73% (48x->13x) with imperceptible
// latency (+16ms worst case, still ~30fps feel).
const STREAM_RENDER_INTERVAL_MS = 32;

function ApprovalExcerpt({ text, maxLines, className="ad-code", prefix="" }) {
  const [expanded, setExpanded] = useState(false);
  const value = String(text || "");
  const lines = value.split("\n");
  const clipped = lines.length > maxLines;
  return <div className="approval-excerpt">
    <pre className={className}>{prefix}{expanded ? value : lines.slice(0,maxLines).join("\n")}</pre>
    {clipped && <button type="button" className="inline-action" aria-expanded={expanded}
      onClick={()=>setExpanded(current=>!current)}>{tr(expanded?"common.showLess":"common.showAll")}</button>}
  </div>;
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
    weekly_days:["mon"],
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
    if (!Number.isInteger(n) || n < 1 || n > 59) return { error:tr("tasks.schedule.minuteRange") };
    return { cron: n === 1 ? "* * * * *" : `*/${n} * * * *`, label: n === 1 ? tr("tasks.schedule.everyMinute") : tr("tasks.schedule.everyMinutes",{count:n}) };
  }
  if (mode === "hours") {
    const n = Number(d.interval);
    if (!Number.isInteger(n) || n < 1 || n > 23) return { error:tr("tasks.schedule.hourRange") };
    return { cron: n === 1 ? "0 * * * *" : `0 */${n} * * *`, label: n === 1 ? tr("tasks.schedule.everyHour") : tr("tasks.schedule.everyHours",{count:n}) };
  }
  if (mode === "daily" || mode === "weekdays") {
    const t = parseTaskTime(d.daily_time);
    if (!t) return { error:tr("tasks.schedule.dailyTime") };
    return {
      cron: `${t.minute} ${t.hour} * * ${mode === "weekdays" ? "mon-fri" : "*"}`,
      label: mode === "weekdays" ? tr("tasks.schedule.weekdays",{time:d.daily_time}) : tr("tasks.schedule.daily",{time:d.daily_time}),
    };
  }
  if (mode === "weekly") {
    const t = parseTaskTime(d.weekly_time);
    if (!t) return { error:tr("tasks.schedule.weeklyTime") };
    const days = Array.isArray(d.weekly_days) ? d.weekly_days : [];
    if (days.length === 0) return { error:tr("tasks.schedule.weekdayRequired") };
    const ordered = WEEKDAYS.filter(day => days.includes(day.value));
    const labelDays = new Intl.ListFormat(intlLocale(),{style:"short",type:"unit"}).format(ordered.map(day => day.short));
    return { cron: `${t.minute} ${t.hour} * * ${ordered.map(day => day.value).join(",")}`, label: tr("tasks.schedule.weekly",{days:labelDays,time:d.weekly_time}) };
  }
  if (mode === "monthly") {
    const t = parseTaskTime(d.monthly_time);
    const day = Number(d.monthly_day);
    if (!t) return { error:tr("tasks.schedule.monthlyTime") };
    if (!Number.isInteger(day) || day < 1 || day > 31) return { error:tr("tasks.schedule.dayRange") };
    return { cron: `${t.minute} ${t.hour} ${day} * *`, label: tr("tasks.schedule.monthly",{day,time:d.monthly_time}) };
  }
  const cron = String(d.advanced_cron || "").trim();
  if (!cron) return { error:tr("tasks.schedule.cronRequired") };
  if (cron.split(/\s+/).length !== 5) return { error:tr("tasks.schedule.cronFields") };
  return { cron, label:`Cron · ${cron}` };
}

function taskPreview(d) {
  if (d.kind === "once") {
    if (!d.once_date || !d.once_time) return { text:"", muted:true };
    const out = localDateTimeToIso(d.once_date, d.once_time);
    if (out.error) return { text:out.error, error:true };
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone || tr("tasks.schedule.localTime");
    return { text:tr("tasks.schedule.previewOnce",{time:fmtTaskTime(out.iso),zone:tz}) };
  }
  const out = buildRecurringSchedule(d);
  if (out.error) return { text:out.error, error:true };
  return { text:out.label };
}

function describeCron(expr) {
  const cron = String(expr || "").trim();
  const parts = cron.split(/\s+/);
  if (parts.length !== 5) return cron || "Cron";
  const [minute, hour, day, month, weekday] = parts;
  if (cron === "* * * * *") return tr("tasks.schedule.everyMinute");
  if (/^\*\/\d+$/.test(minute) && hour === "*" && day === "*" && month === "*" && weekday === "*") return tr("tasks.schedule.everyMinutes",{count:minute.slice(2)});
  if (minute === "0" && hour === "*" && day === "*" && month === "*" && weekday === "*") return tr("tasks.schedule.everyHour");
  if (minute === "0" && /^\*\/\d+$/.test(hour) && day === "*" && month === "*" && weekday === "*") return tr("tasks.schedule.everyHours",{count:hour.slice(2)});
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour) && day === "*" && month === "*" && weekday === "*") return tr("tasks.schedule.daily",{time:`${pad2(hour)}:${pad2(minute)}`});
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour) && day === "*" && month === "*" && weekday === "mon-fri") return tr("tasks.schedule.weekdays",{time:`${pad2(hour)}:${pad2(minute)}`});
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour) && day === "*" && month === "*" && weekday.split(",").every(v => /^[0-6]$/.test(v) || WEEKDAYS.some(d => d.value === v))) {
    const labelDays = weekday.split(",").map(v => (/^[0-6]$/.test(v) ? WEEKDAYS[Number(v)] : WEEKDAYS.find(day => day.value === v)).short).join(", ");
    return tr("tasks.schedule.weekly",{days:labelDays,time:`${pad2(hour)}:${pad2(minute)}`});
  }
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour) && /^\d+$/.test(day) && month === "*" && weekday === "*") return tr("tasks.schedule.monthly",{day,time:`${pad2(hour)}:${pad2(minute)}`});
  return `Cron · ${cron}`;
}

function taskStatusLabel(status) {
  const known=["waiting","disabled","queued","running","completed","failed","limited","canceled","cancelled","abandoned"];
  return tr(`tasks.status.${known.includes(status)?status:"unknown"}`);
}

function describeTaskSchedule(t) {
  if (t && t.one_shot) return tr("tasks.schedule.once",{time:fmtTaskTime(t.run_at)});
  return describeCron(t ? t.cron_expression : "");
}

function taskFilterQuery(targetMode, ownerId) {
  if (!ownerId) return "";
  return (targetMode === "chat" ? "?chat_id=" : "?session_id=") + encodeURIComponent(ownerId);
}

// Phase 3: rich per-tool rendering of what the approval will do (replaces the
// raw JSON dump). riskHint comes from the backend (agent.approval.RiskHint).
function ApprovalDetails({ tool_name, arguments: args, riskHint: hint, ownerType, ownerId, attachments=[] }) {
  const a = args || {};
  if (tool_name === "run_command") {
    return (<div className="ad">
      <div className="ad-cmd">{a.command || ""}</div>
      <div className="ad-meta">{[a.workdir || ".", a.shell, a.timeout != null ? formatRunDuration(a.timeout*1000,currentLocale()) : ""].filter(Boolean).join(" · ")}</div>
      {hint && <div className="ad-risk"><Icon name="warning" size={15}/> {messageText(hint.ui,typeof hint==="string"?hint:"")}</div>}
    </div>);
  }
  if (tool_name === "write_file") {
    return (<div className="ad">
      <div className="ad-path">{a.operation || tool_name} → {a.resolved_path || a.path || "?"}</div>
      <ApprovalExcerpt text={a.content} maxLines={15}/>
      {hint && <div className="ad-risk"><Icon name="warning" size={15}/> {messageText(hint.ui,typeof hint==="string"?hint:"")}</div>}
    </div>);
  }
  if (tool_name === "edit_file") {
    return (<div className="ad">
      <div className="ad-path">edit_file → {a.resolved_path || a.path || "?"}</div>
      <div className="ad-diff">
        {(a.edits || []).map((edit, index) => <div key={index}>
          <div className="ad-meta">#{index + 1}</div>
          <ApprovalExcerpt text={edit.old_text} maxLines={6} className="ad-del" prefix="- "/>
          <ApprovalExcerpt text={edit.new_text} maxLines={6} className="ad-add" prefix="+ "/>
        </div>)}
      </div>
    </div>);
  }
  if (tool_name === "copy_attachment_to_workspace") {
    const source = attachments.find(file=>file.attachment_id===a.attachment_id)?.filename || a.filename || a.attachment_id || "?";
    return (<div className="ad">
      <div className="ad-path">{source} → {a.target_path || "?"}</div>
    </div>);
  }
  if (tool_name === "select_skill") {
    return (<div className="ad"><div className="ad-meta">{tr("common.reason")} {a.reason || ""}</div></div>);
  }
  if (tool_name === "reply_shuiyuan") {
    const dice = a.dice_nums && a.dice_max;
    const images = approvalImageIds(a);
    return (<div className="ad">
      <div className="ad-meta">{tr("approval.reply",{topic:a.topic_id || "?",post:a.post_number ?? 1})}</div>
      {a.target_author && <div className="ad-meta">{a.target_author}: {a.target_excerpt}</div>}
      {dice
        ? <div className="ad-meta">{tr("approval.dice",{count:a.dice_nums,max:a.dice_max})}</div>
        : <ApprovalExcerpt text={a.content} maxLines={15}/>}
      {images.length > 0 && (
        <div className="ad-images">
          {images.map(id => {
            const url = API + "/attachments/" + encodeURIComponent(id)
              + "?" + ownerQuery(ownerType, ownerId) + "&inline=true";
            return (
              <a key={id} href={url} target="_blank" rel="noreferrer" title={tr("approval.openImage")}>
                <img src={url} alt="" loading="lazy"
                     onError={e => { e.currentTarget.parentElement.style.display = "none"; }} />
              </a>
            );
          })}
        </div>
      )}
      {hint && <div className="ad-meta">↳ {messageText(hint.ui,typeof hint==="string"?hint:"")}</div>}
    </div>);
  }
  return (<div className="ad"><pre className="ad-code">{JSON.stringify(a, null, 2)}</pre></div>);
}

function Hero({ onStart }) { return (
  <div className="empty session-empty">
    <section className="hero-copy session-hero-copy">
      <h1 className="hero-thesis">{tr("hero.session").split(/(<em>.*?<\/em>)/g).map((part,index)=>part.startsWith("<em>")?<em key={index}>{part.slice(4,-5)}</em>:part)}</h1>
      <div className="session-hero-actions">
        <button className="hero-primary" onClick={onStart}>
          <span>{tr("hero.chooseWorkspace")}</span>
          <span className="hero-primary-icon" aria-hidden="true">↗</span>
        </button>
      </div>
    </section>
  </div>);}


function ChatHero() { return (
  <div className="empty chat-empty">
    <section className="hero-copy chat-hero-copy">
      <h1 className="hero-thesis">{tr("hero.askAnything")}</h1>
    </section>
  </div>);}

function CommandProgress({command}) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);
  return <div className="command-progress" role="status" aria-live="polite">
    <span>{tr(command.name === "/compact" ? "command.compacting" : "command.running", {command:command.name})}</span>
    <span aria-hidden="true">{formatRunDuration(now-command.startedAt, currentLocale())}</span>
  </div>;
}

function RunGroup({group, ownerId, ownerType, onPreviewImage, mathTick}) {
  const running = group.run.status === "running";
  const [expanded, setExpanded] = useState(running);
  const [now, setNow] = useState(Date.now());
  useEffect(() => { setExpanded(running); }, [running]);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);
  const duration = running ? Math.max(0, now - Date.parse(group.run.started_at)) : group.run.duration_ms;
  const label = running && group.run.retrying ? tr("run.retrying") : tr(running ? "run.working" : ["completed","failed","cancelled","limited"].includes(group.run.status) ? `run.${group.run.status}` : "run.failed", {time:formatRunDuration(duration, currentLocale())});
  const render = (message, index, process = false) => {
    if (message.type === "thinking") return null;
    if (message.type === "tool_group") return <MemoizedToolGroup key={index} group={message}/>;
    if (message.type === "image_group") return <MemoizedImageGroup key={index} group={message} ownerId={ownerId} ownerType={ownerType} onPreviewImage={onPreviewImage}/>;
    return <MemoizedStep key={index} msg={message} streaming={!process && running && message.type === "assistant"} ownerId={ownerId} ownerType={ownerType} onPreviewImage={onPreviewImage} mathTick={mathTick}/>;
  };
  return <div className="run-group">
    <details className={"run-process run-"+group.run.status} open={expanded} onToggle={event => setExpanded(event.currentTarget.open)}>
      <summary><span className="run-chevron">›</span><span>{label}</span></summary>
      <div className="run-process-body">
        {group.process.map((message,index) => render(message,index,true))}
      </div>
    </details>
    {group.visible.map((message,index) => render(message,index))}
  </div>;
}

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

function ProvidersTab({ flash, notice }) {
  const [cfg, setCfg] = useState(null);
  const [draft, setDraft] = useState(null);
  const [saving, setSaving] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [reveal, setReveal] = useState({});

  const load = useCallback(async () => {
    setLoadError("");
    try {
      const value = await requestJson("/config/models");
      setCfg(value);
      setDraft(JSON.parse(JSON.stringify(value)));
    } catch(e) {
      console.error(e);
      setLoadError(errorMessage(e,tr("settings.loadFailed")));
    }
  }, [flash]);
  useEffect(() => { load(); }, [load]);

  const save = async () => {
    if (!draft || saving) return;
    // Belt and braces: the button is disabled and the reason is shown inline,
    // so this must not also raise a toast for the same problem.
    if (validateCatalogDraft(draft)) return;
    setSaving(true);
    try {
      const value = await requestJson("/config/models", {method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(draft)});
      setCfg(value);
      setDraft(JSON.parse(JSON.stringify(value)));
      window.dispatchEvent(new Event("sjtuclaw-model-catalog-changed"));
      notice(tr("settings.saved"));
    } catch(e) {
      console.error(e);
      flash(errorMessage(e, tr("settings.saveFailed")));
    } finally { setSaving(false); }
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
  const updateContextSize = (providerId, modelId, value) => setDraft(current => {
    const provider = current.providers[providerId], model = provider.models[modelId];
    const oldSize = parseContextSize(model.context_size ?? 1000000);
    const automatic = parseContextSize(model.compaction_threshold ?? oldSize * .9) === Math.floor(oldSize * .9);
    const parsed = parseContextSize(value);
    const updated = {...model, context_size:value};
    if (automatic && parsed) updated.compaction_threshold = Math.floor(parsed * .9);
    return {...current, providers:{...current.providers, [providerId]:{...provider, models:{...provider.models,[modelId]:updated}}}};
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
    max_tokens:50000, context_size:1000000, compaction_threshold:900000,
    capabilities:{tools:true, vision:false},
    reasoning:{wire_format:"none", budgets:{}},
  });
  const addProvider = () => setDraft(current => {
    const providerId = uniqueId("new-provider", current.providers);
    const modelId = "new-model";
    return {...current, default:current.default || {provider_id:providerId,model_name:modelId}, providers:{...current.providers, [providerId]:{
      name:tr("providers.newName"), protocol:"openai_chat", base_url:"",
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
    if (nextDefault?.provider_id === providerId) {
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
    if (nextDefault?.provider_id === providerId && nextDefault.model_name === modelId) {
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
    const nextDefault = current.default?.provider_id === providerId && current.default.model_name === modelId
      ? {...current.default, model_name:clean} : current.default;
    return {...current, default:nextDefault, providers:{...current.providers,[providerId]:{...provider,models}}};
  });

  if (!draft && loadError) return <div role="alert">{loadError}<button className="ui-button ui-compact" onClick={load}>{tr("common.retry")}</button></div>;
  if (!draft) return <div className="settings-note">{tr("providers.loading")}</div>;
  const dirty = JSON.stringify(cfg) !== JSON.stringify(draft);
  const validationError = validateCatalogDraft(draft);

  return (
    <fieldset className="mc-list provider-catalog settings-edit-fields" disabled={saving}>
      {Object.entries(draft.providers).map(([providerId, provider]) => (
        <section className="provider-card" key={providerId}>
          <div className="provider-card-head">
            <div><strong>{provider.name || tr("providers.unnamed")}</strong></div>
            <button className="mc-icon-btn danger ui-button ui-compact" type="button" onClick={()=>deleteProvider(providerId)} disabled={Object.keys(draft.providers).length<=1}>{tr("common.delete")}</button>
          </div>
          <div className="provider-fields">
            <div className="mc-field"><label>{tr("providers.name")}</label><input className="mc-input" value={provider.name} onChange={e=>updateProvider(providerId,"name",e.target.value)}/></div>
            <div className="mc-field"><label>{tr("providers.protocol")}</label><select className="mc-input" value={provider.protocol} onChange={e=>updateProvider(providerId,"protocol",e.target.value)}><option value="openai_chat">OpenAI Chat</option><option value="anthropic_messages">Anthropic Messages</option></select></div>
            <div className="mc-field wide"><label>{tr("providers.baseUrl")}</label><input className="mc-input mono" value={provider.base_url} onChange={e=>updateProvider(providerId,"base_url",e.target.value)}/></div>
            <div className="mc-field wide"><label>{tr("providers.apiKey")}</label><div className="mc-key-row"><input className="mc-input mono" type={reveal[providerId]?"text":"password"} value={provider.api_key} onChange={e=>updateProvider(providerId,"api_key",e.target.value)}/><button className="mc-eye ui-button ui-compact" type="button" onClick={()=>setReveal(current=>({...current,[providerId]:!current[providerId]}))}>{reveal[providerId]?tr("common.hide"):tr("common.show")}</button></div></div>
          </div>
          <div className="provider-models">
            {Object.entries(provider.models).map(([modelId, model]) => {
              const isDefault = draft.default?.provider_id===providerId && draft.default.model_name===modelId;
              return <div className={"provider-model"+(isDefault?" default":"")} key={modelId}>
                <div className="provider-model-head"><div><strong>{modelId}</strong></div><div>{isDefault?<span className="mc-pill">{tr("providers.default")}</span>:<button className="mc-icon-btn ui-button ui-compact" type="button" onClick={()=>setDefault(providerId,modelId)}>{tr("providers.setDefault")}</button>}<button className="mc-icon-btn danger ui-button ui-compact" type="button" onClick={()=>deleteModel(providerId,modelId)} disabled={Object.keys(provider.models).length<=1}>{tr("common.delete")}</button></div></div>
                <div className="provider-model-grid">
                  <div className="mc-field"><label>{tr("providers.modelName")}</label><ModelNameInput value={modelId} onCommit={value=>{
                    if (value !== modelId && provider.models[value]) return false;
                    renameModel(providerId,modelId,value);
                    return true;
                  }}/></div>
                  <div className="mc-field"><label>{tr("settings.contextSize")}</label><input className="mc-input mono" value={formatContextSize(model.context_size ?? "1M")} onChange={e=>updateContextSize(providerId,modelId,e.target.value)}/></div>
                  <div className="mc-field"><label>{tr("settings.compactionThreshold")}</label><input className="mc-input mono" value={formatContextSize(model.compaction_threshold ?? "900K")} onChange={e=>updateModel(providerId,modelId,"compaction_threshold",e.target.value)}/></div>
                  <div className="mc-field"><label>{tr("settings.maxOutputTokens")}</label><input className="mc-input mono" value={formatContextSize(model.max_tokens ?? 50000)} onChange={e=>updateModel(providerId,modelId,"max_tokens",e.target.value)}/></div>
                  <div className="mc-field"><label>{tr("providers.reasoningFormat")}</label><select className="mc-input" value={model.reasoning.wire_format} onChange={e=>changeWireFormat(providerId,modelId,e.target.value)}><option value="none">{tr("providers.noReasoning")}</option><option value="reasoning_effort">reasoning_effort</option><option value="openrouter_reasoning">{tr("providers.openrouterReasoning")}</option><option value="anthropic_thinking">{tr("providers.anthropicThinking")}</option><option value="enable_thinking">enable_thinking</option></select></div>
                  {model.reasoning.wire_format==="anthropic_thinking" && EFFORT_LEVELS.map(effort=><div className="mc-field" key={effort}><label>{tr("models.budget",{effort:tr(`models.effort.${effort}`)})}</label><input className="mc-input mono" type="number" min="1" value={model.reasoning.budgets?.[effort]||1} onChange={e=>updateBudget(providerId,modelId,effort,e.target.value)}/></div>)}
                </div>
                <div className="provider-capabilities"><label><input type="checkbox" checked={!!model.capabilities.tools} onChange={e=>updateCapability(providerId,modelId,"tools",e.target.checked)}/> {tr("providers.tools")}</label><label><input type="checkbox" checked={!!model.capabilities.vision} onChange={e=>updateCapability(providerId,modelId,"vision",e.target.checked)}/> {tr("providers.vision")}</label></div>
              </div>;
            })}
            <button className="mc-add-btn compact ui-button ui-compact" type="button" onClick={()=>addModel(providerId)}>{tr("providers.addModel")}</button>
          </div>
        </section>
      ))}
      <button className="mc-add-btn ui-button ui-compact" type="button" onClick={addProvider}>{tr("providers.addProvider")}</button>
      {validationError && <div className="mc-flash error">{validationError}</div>}
      <SettingsSaveRow><button className="dialog-cancel ui-button" type="button" disabled={!dirty||saving} onClick={()=>setDraft(JSON.parse(JSON.stringify(cfg)))}>{tr("common.revert")}</button><button className="dialog-confirm ui-button" type="button" disabled={!dirty||saving||!!validationError} onClick={save}>{saving?tr("common.saving"):tr("providers.save")}</button></SettingsSaveRow>
    </fieldset>
  );
}

/* ── Settings: Runtime tab ────────────────────────────────────────── */
const RUNTIME_NUMERIC_RULES = Object.fromEntries([
  ["max_retries", "runtime.maxRetries"],
  ["max_tool_calls_per_run", "runtime.maxToolCalls"],
  ["command_timeout_seconds", "runtime.commandTimeout"],
  ["max_model_requests_per_run", "runtime.maxRequests"],
  ["agent_run_timeout_seconds", "runtime.runTimeout"],
].map(([key,labelKey])=>[key,{labelKey,integer:true,min:key === "max_retries" ? 0 : 1}]));

function runtimeDraft(config) {
  const draft = {...config};
  Object.keys(RUNTIME_NUMERIC_RULES).forEach(key => {
    draft[key] = config[key] == null ? (key === "max_retries" ? "3" : "") : String(config[key]);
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
      || (rule.maxExclusive != null && value >= rule.maxExclusive)
      || (key === "command_timeout_seconds" && value > 3600);
    if (invalid) {
      return {error:key === "command_timeout_seconds" && value > 3600
        ? tr("runtime.timeoutTooLarge") : tr(rule.min === 0 ? "errors.nonNegative" : "validation.positive",{field:tr(rule.labelKey)})};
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

function RuntimeTab({ flash, notice }) {
  const [vals, setVals] = useState(null);
  const [saved, setSaved] = useState(null);
  const [shells, setShells] = useState([]);
  const [error, setError] = useState("");
  const [shellError, setShellError] = useState("");
  const [saving, setSaving] = useState(false);
  const load = useCallback(async () => {
    setError("");
    try {
      const data = runtimeDraft(await requestJson("/config/runtime"));
      setVals(data); setSaved(data);
    } catch(e) { setError(errorMessage(e, tr("settings.loadFailed"))); }
  }, []);
  useEffect(()=>{ load(); },[load]);
  useEffect(()=>{ requestJson("/config/shells").then(setShells).catch(e=>setShellError(errorMessage(e,tr("runtime.shellFailed")))); },[]);
  const save = async () => {
    if (!vals || saving) return;
    const parsed = parseRuntimeDraft(vals);
    if (parsed.error) { flash(parsed.error); return; }
    if (parsed.body.command_timeout_seconds > 3600) { flash(tr("runtime.timeoutTooLarge")); return; }
    setSaving(true);
    try {
      const body = await requestJson("/config/runtime", {method:"PUT", headers:{"Content-Type":"application/json"}, body:JSON.stringify(parsed.body)});
      const normalized = runtimeDraft(body);
      setVals(normalized); setSaved(normalized); notice(tr("settings.saved"));
    } catch(e) { flash(errorMessage(e,tr("settings.saveFailed"))); }
    finally { setSaving(false); }
  };
  if (error) return <div role="alert">{error}<button className="ui-button ui-compact" onClick={load}>{tr("common.retry")}</button></div>;
  if (!vals) return <div className="settings-note">{tr("common.loading")}</div>;
  const dirty = JSON.stringify(vals)!==JSON.stringify(saved);
  const field = key => <RuntimeNumberField key={key} label={tr(RUNTIME_NUMERIC_RULES[key].labelKey)} value={vals[key]} min={RUNTIME_NUMERIC_RULES[key].min} onValueChange={value=>setVals(current=>({...current,[key]:value}))}/>;
  return <div>
    <fieldset className="runtime-fields settings-edit-fields" disabled={saving}>
      {field("max_retries")}{field("max_tool_calls_per_run")}{field("max_model_requests_per_run")}
      {field("command_timeout_seconds")}{field("agent_run_timeout_seconds")}
      <div className="settings-field runtime-shell"><label>{tr("settings.shell")}</label>
        <input list="shell-list" value={vals.shell||""} placeholder={tr("common.auto")} onChange={e=>setVals({...vals,shell:e.target.value})}/>
        <datalist id="shell-list">{shells.map(s=><option key={s.name} value={s.name}>{s.path}</option>)}</datalist>
        {shellError && <div role="alert">{shellError}</div>}
      </div>
    </fieldset>
    <SettingsSaveRow><button className="dialog-cancel ui-button" type="button" disabled={!dirty||saving} onClick={()=>setVals({...saved})}>{tr("common.revert")}</button><button className="dialog-confirm ui-button" onClick={save} disabled={!dirty||saving||!!parseRuntimeDraft(vals).error}>{saving?tr("common.saving"):tr("common.save")}</button></SettingsSaveRow>
  </div>;
}

/* ── Settings: persona field (General tab) ────────────────────────── */
function PersonaField({ flash, notice }) {
  // null until it has actually loaded: saving an unloaded form is how a
  // settings round trip used to blank a config file.
  const [soul, setSoul] = useState(null);
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    requestJson("/config/personalize")
      .then(data => setSoul(data.soul || ""))
      .catch(e => { console.error(e); flash(errorMessage(e,tr("settings.loadFailed"))); });
  }, [flash]);
  const save = async () => {
    if (soul === null || saving) return;
    setSaving(true);
    try {
      await requestJson("/config/personalize", {
        method:"PUT", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({soul}),
      });
      notice(tr("settings.saved"));
    } catch(e) {
      console.error(e);
      flash(errorMessage(e, tr("settings.saveFailed")));
    }
    setSaving(false);
  };
  return (
    <div>
      <div className="settings-section-label persona-label">{tr("settings.persona")}</div>
      <div className="settings-field"><textarea value={soul ?? ""} onChange={e=>setSoul(e.target.value)}/></div>
      <SettingsSaveRow><button className="dialog-confirm ui-button" onClick={save} disabled={saving || soul === null}>{tr("common.save")}</button></SettingsSaveRow>
    </div>
  );
}

/* ── Settings: UI tab (themes) ────────────────────────────────────── */
// Fallback themes used when no config is injected (or config is null). Kept in
// sync with DEFAULT_THEMES in app/webgui/UiConfig.py.
const FALLBACK_THEMES = [
  {id:"light", tone:"light", name:tr("settings.theme.light"), desc:"Quiet white canvas with neutral conversation surfaces.", swatches:["#ffffff","#f9f9f9","#10a37f","#0d0d0d"]},
  {id:"dark", tone:"dark", name:tr("settings.theme.dark"), desc:"ChatGPT-inspired charcoal canvas with restrained contrast.", swatches:["#212121","#171717","#10a37f","#ececec"]},
];
const FALLBACK_ACCENTS = [
  {id:"green", name:tr("settings.accent.green"), color:"#10a37f", desc:"ChatGPT-inspired calm green."},
  {id:"blue", name:tr("settings.accent.blue"), color:"#60a5fa", desc:"A clear, readable blue."},
  {id:"purple", name:tr("settings.accent.purple"), color:"#a78bfa", desc:"A focused, cool purple."},
  {id:"orange", name:tr("settings.accent.orange"), color:"#f2994a", desc:"A warm, energetic orange."},
  {id:"yellow", name:tr("settings.accent.yellow"), color:"#e2b857", desc:"A soft, readable yellow."},
  {id:"rose", name:tr("settings.accent.rose"), color:"#ef8eb1", desc:"A soft rose highlight."},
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
// Applied before the first render so every t() call and <html lang> agree.
applyLocale(normalizeLocale(UI_CONFIG && UI_CONFIG.default_locale));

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

// White holds on a mid-dark fill but vanishes on a pastel one, so the ink is
// chosen from the accent's own contrast rather than hand-picked per accent.
// 2.6 is where white stops reading on a small glyph (the send arrow, pill text).
const WHITE_INK_MIN_CONTRAST = 2.6;

function contrastWithWhite(color) {
  const hex = String(color).trim();
  if (!/^#[0-9A-Fa-f]{6}$/.test(hex)) return null;
  const linear = [1, 3, 5]
    .map(i => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map(c => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  const luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
  return 1.05 / (luminance + 0.05);
}

function UITab({theme, setTheme, accent, setAccent, onLocaleChange, flash, notice}) {
  return (
    <div>
      <div className="settings-section-label">{tr("settings.theme")}</div>
      <div className="theme-grid theme-mode-grid">
        {THEMES.filter(t => t.id === "light" || t.id === "dark").map(t => (
          <button key={t.id} type="button" aria-pressed={theme===t.id}
            className={"theme-card" + (theme===t.id?" active":"")} onClick={()=>setTheme(t.id)}>
            <span className="theme-swatch">{t.swatches.map((c,i)=><i key={i} style={{background:c}}></i>)}</span>
            <span className="tname">{tOr(`settings.theme.${t.id}`, t.name)}</span>
            <span className="choice-check" aria-hidden="true">{theme===t.id ? "✓" : ""}</span>
          </button>
        ))}
      </div>
      <div className="settings-section-label accent-label">{tr("settings.accent")}</div>
      <div className="accent-grid">
        {ACCENTS.map(a => (
          <button key={a.id} type="button" aria-pressed={accent===a.id}
            className={"accent-card" + (accent===a.id ? " active" : "")}
            onClick={() => setAccent(a.id)}>
            <span className="accent-dot" style={{background:a.color}}></span>
            <span className="accent-copy"><strong>{tOr(`settings.accent.${a.id}`, a.name)}</strong></span>
            <span className="choice-check" aria-hidden="true">{accent===a.id ? "✓" : ""}</span>
          </button>
        ))}
      </div>
      <div className="settings-section-label locale-label">{tr("settings.language")}</div>
      <select className="mc-input locale-select" value={currentLocale()}
        onChange={(e)=>onLocaleChange(e.target.value)}>
        {LOCALES.map(id => <option key={id} value={id}>{LOCALE_LABELS[id]}</option>)}
      </select>
      <PersonaField flash={flash} notice={notice}/>
    </div>
  );
}

/* ── Settings dialog (4 tabs) ─────────────────────────────────────── */
/* ── Original-file previews: native PDF, images and bounded source text ── */
async function loadPreviewText(url, signal) {
  const response = await fetch(url, {signal});
  if (!response.ok) throw await responseError(response);
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let text = "";
  try {
    while (text.length <= 200000) {
      const {value, done} = await reader.read();
      text += done ? decoder.decode() : decoder.decode(value, {stream:true});
      if (done) break;
    }
  } finally { await reader.cancel(); }
  return {text:text.slice(0, 200000), truncated:text.length > 200000};
}

function AttachmentPreviewPanel({ att, attachments, ownerId, ownerType, onSelect, onClose }) {
  const rawUrl = API + "/attachments/" + att.attachment_id + "?" + ownerQuery(ownerType, ownerId) + "&inline=true";
  const downloadUrl = API + "/attachments/" + att.attachment_id + "?" + ownerQuery(ownerType, ownerId);
  const isImg = isRasterAttachment(att);
  const isPdf = att.mime_type === "application/pdf" || /\.pdf$/i.test(att.filename || "");
  const isText = !isImg && !isPdf && isTextAttachment(att);
  const previewable = attachments.filter(isNativePreview);
  if (!previewable.some(file => file.attachment_id === att.attachment_id)) previewable.push(att);
  const [zoomed, setZoomed] = useState(false);
  const [wrap, setWrap] = useState(true);
  const [retry, setRetry] = useState(0);
  const [state, setState] = useState({key:"", loading:true, error:"", text:"", truncated:false});
  const headingRef = useRef(null);
  const current = state.key === rawUrl ? state : {loading:true, error:"", text:"", truncated:false};
  const highlighted = useMemo(() => highlightAttachment(current.text, att.filename), [current.text, att.filename]);
  useEffect(() => {
    const controller = new AbortController();
    setZoomed(false);
    setState({key:rawUrl, loading:true, error:"", text:"", truncated:false});
    if (isText) loadPreviewText(rawUrl, controller.signal)
      .then(data => { if (!controller.signal.aborted) setState({key:rawUrl, loading:false, error:"", ...data}); })
      .catch(error => { if (!controller.signal.aborted) setState({key:rawUrl, loading:false, error:errorMessage(error,tr("preview.failed")), text:"", truncated:false}); });
    return () => controller.abort();
  }, [rawUrl, isText, retry]);
  useDialogLifecycle(onClose, headingRef);
  return <div className="overlay" onClick={e => { if (e.target === e.currentTarget) onClose(); }}>
    <section className={"preview-panel"+(isImg?" image":"")} role="dialog" aria-modal="true" aria-labelledby="attachment-preview-title">
      <div className="preview-head">
        <div className="preview-heading">
          <select ref={headingRef} className="preview-file-select" value={att.attachment_id} title={att.filename}
            aria-label={tr("preview.chooseFile")} id="attachment-preview-title"
            onChange={e => onSelect(previewable.find(a => a.attachment_id === e.target.value) || att)}>
            {previewable.map(a => <option value={a.attachment_id} key={a.attachment_id}>{a.filename}</option>)}
          </select>
        </div>
        <div className="preview-actions">
          {isText && <button className="preview-text-action" onClick={() => setWrap(v=>!v)}>{tr(wrap?"preview.noWrap":"preview.wrap")}</button>}
          {isText && !current.loading && !current.error && <span className="preview-copy"><CopyButton text={current.text} label={tr(current.truncated?"preview.copyVisible":"common.copy")}/></span>}
          {isImg && <button className="preview-text-action" onClick={() => setZoomed(v=>!v)}>{tr(zoomed?"preview.fit":"preview.actual")}</button>}
          <a className="preview-action ui-icon-button" href={downloadUrl} download={att.filename} title={tr("common.download", {filename:att.filename})} aria-label={tr("common.download", {filename:att.filename})}><Icon name="download" size={16}/></a>
          <button className="preview-action ui-icon-button" onClick={onClose} title={tr("composer.closePreview")} aria-label={tr("composer.closePreview")}><Icon name="close" size={16}/></button>
        </div>
      </div>
      <div className={"preview-body"+(isImg?" image":"")+(isText?" text":"")}>
        {(isText || isImg) && current.loading && <div className="preview-loading" role="status">{tr("preview.loading")}</div>}
        {current.error && <div className="preview-error" role="alert">{current.error} <button className="ui-button ui-compact" onClick={()=>setRetry(v=>v+1)}>{tr("preview.retry")}</button></div>}
        {isImg && !current.error && <img key={rawUrl+retry} src={rawUrl} alt={att.filename} className={zoomed?"zoomed":""}
          onLoad={()=>setState({key:rawUrl, loading:false, error:"", text:"", truncated:false})}
          onError={()=>setState({key:rawUrl, loading:false, error:tr("preview.imageFailed"), text:"", truncated:false})}
          onClick={()=>setZoomed(v=>!v)}/>}
        {isPdf && <iframe key={rawUrl} src={rawUrl+"#toolbar=1&navpanes=0"} title={att.filename}/>}
        {isText && !current.loading && !current.error && <pre className={"preview-source"+(wrap?" wrap":"")}><code className="hljs" dangerouslySetInnerHTML={{__html:highlighted}}/></pre>}
      </div>
    </section>
  </div>;
}

const DIALOG_FOCUSABLE = "a[href], button, input, select, textarea, [tabindex]:not([tabindex='-1'])";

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
        return;
      }
      if (event.key !== "Tab") return;
      const dialog = initialFocusRef.current?.closest("[role=dialog]");
      if (!dialog) return;
      const focusable = Array.from(dialog.querySelectorAll(DIALOG_FOCUSABLE))
        .filter(el => !el.disabled && el.tabIndex >= 0);
      if (!focusable.length) return;
      const first = focusable[0];
      const last = focusable[focusable.length - 1];
      // Focus can escape through the browser chrome and land in the page
      // behind; pull it back into the dialog instead of cycling the document.
      if (!dialog.contains(document.activeElement)) { event.preventDefault(); first.focus(); return; }
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
    };
    document.addEventListener("keydown", onKeyDown);
    return () => {
      document.removeEventListener("keydown", onKeyDown);
      if (previouslyFocused && typeof previouslyFocused.focus === "function") previouslyFocused.focus();
    };
  }, [initialFocusRef]);
}

/* ── Settings: Auth tab (SJTU credentials) ───────────────────────── */
const SJTU_SITES = [
  {key: "shuiyuan", host: "shuiyuan.sjtu.edu.cn", method: "discourse"},
  {key: "jcourse", host: "course.sjtu.plus", method: "key"},
  {key: "jwxt", host: "i.sjtu.edu.cn", method: "browser"},
  {key: "icourse", host: "icourse163.org", method: "browser"},
  {key: "my_sjtu", host: "my.sjtu.edu.cn", method: "none"},
];

function authState(site, status) {
  const entry = status ? status[site.key] : null;
  if (!entry) return {tone: "idle", label: tr("settings.auth.checking")};
  if (site.method === "none") {
    return entry.enabled
      ? {tone: "on", label: tr("settings.auth.ready")}
      : {tone: "off", label: tr("settings.auth.notSetup")};
  }
  if (!entry.configured) return {tone: "off", label: tr("settings.auth.notSignedIn")};
  return entry.valid === false
    ? {tone: "warn", label: tr("settings.auth.expired")}
    : entry.valid === true
      ? {tone: "on", label: tr("settings.auth.signedIn")}
      : {tone: "idle", label: tr("settings.auth.configured")};
}

function ShuiyuanAuthCard({site, status, onSaved}) {
  const state = authState(site, status);
  const [pending, setPending] = useState(null);
  const [payload, setPayload] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const mounted = useRef(false), pendingRef = useRef(null), busyRef = useRef(false);
  const cancelRequest = request => requestJson("/auth/sjtu/shuiyuan/cancel", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({request_id:request.request_id}),
  });
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (pendingRef.current) cancelRequest(pendingRef.current).catch(()=>{});
      pendingRef.current = null;
    };
  }, []);
  useEffect(() => {
    if (!pending) return;
    const timer = setTimeout(() => {
      cancelRequest(pending).catch(()=>{});
      pendingRef.current = null; setPending(null); setPayload("");
      setError(tr("settings.auth.authorizationExpired"));
    }, pending.expires_in * 1000);
    return () => clearTimeout(timer);
  }, [pending]);
  const begin = async () => {
    if (busyRef.current) return;
    busyRef.current=true; setBusy("begin"); setError("");
    try {
      const data=await requestJson("/auth/sjtu/shuiyuan/begin", {method:"POST"});
      if (!mounted.current) { cancelRequest(data).catch(()=>{}); return; }
      // Use a real link so desktop and browser popup policies both allow it.
      const url=new URL(data.auth_url);
      if (url.protocol!=="https:" || url.username || url.password || !data.request_id) throw new Error(tr("settings.authStartFailed"));
      pendingRef.current=data; setPending(data); setPayload("");
    } catch(e) { if(mounted.current) setError(errorMessage(e,tr("settings.authStartFailed"))); }
    finally {busyRef.current=false; if(mounted.current) setBusy("");}
  };
  const cancel = async () => {
    if (busyRef.current || !pendingRef.current) return;
    busyRef.current=true; setBusy("cancel"); setError("");
    try {
      await cancelRequest(pendingRef.current);
      pendingRef.current=null;
      if(mounted.current) {setPending(null);setPayload("");}
    } catch(e) {if(mounted.current) setError(errorMessage(e,tr("settings.auth.cancelFailed")));}
    finally {busyRef.current=false;if(mounted.current) setBusy("");}
  };
  const save = async () => {
    if (busyRef.current || !pendingRef.current || !payload.trim()) return;
    busyRef.current=true;setBusy("save");setError("");
    try {
      await requestJson("/auth/sjtu/shuiyuan/complete", {
        method:"POST",headers:{"Content-Type":"application/json"},
        body:JSON.stringify({request_id:pendingRef.current.request_id,encrypted_payload:payload.trim()}),
      });
      pendingRef.current=null;
      if(mounted.current) {setPending(null);setPayload("");onSaved();}
    } catch(e) {if(mounted.current) setError(errorMessage(e,tr("settings.saveFailed")));}
    finally {busyRef.current=false;if(mounted.current) setBusy("");}
  };
  return <section className="mc-card auth-site" data-auth-site="shuiyuan">
    <div className="auth-site-head">
      <span className={"auth-pill "+state.tone}><i className="dot"/>{state.label}</span>
      <strong className="auth-site-id">{site.host} · {tr("settings.site.shuiyuan")}</strong>
      <div className="auth-site-actions">{pending
        ? <a className="auth-action" href={pending.auth_url} target="_blank" rel="noopener noreferrer">{tr("settings.auth.openAuthorization")}</a>
        : <button className="dialog-confirm ui-button" type="button" disabled={!!busy} onClick={begin}>
          {busy?tr("settings.auth.checking"):tr("settings.auth.signIn")}
        </button>}</div>
    </div>
    {pending && <div className="auth-authorization">
      <textarea className="mc-input auth-response" rows={3} maxLength={16384} value={payload} disabled={!!busy}
        autoComplete="off" spellCheck={false} aria-label={tr("settings.auth.encryptedResponse")}
        placeholder={tr("settings.auth.encryptedResponse")} onChange={e=>setPayload(e.target.value)}/>
      <div className="auth-authorization-actions">
        <button className="dialog-cancel ui-button" type="button" disabled={!!busy} onClick={cancel}>{tr("common.cancel")}</button>
        <button className="dialog-confirm ui-button" type="button" disabled={!!busy||!payload.trim()} onClick={save}>
          {busy==="save"?tr("settings.auth.verifying"):tr("common.save")}
        </button>
      </div>
    </div>}
    {(error || status?.shuiyuan?.error) && <div className="auth-error" role="alert">{error || messageText(status.shuiyuan.error_ui,tr("errors.auth.checkFailed"))}</div>}
  </section>;
}

function AuthTab({ flash, notice }) {
  const [status, setStatus] = useState(null);
  const [loading, setLoading] = useState(false);
  const [jkey, setJkey] = useState("");
  const [editingKey, setEditingKey] = useState(false);
  const [savingKey, setSavingKey] = useState(false);
  const [active, setActive] = useState(null);
  const [starting, setStarting] = useState("");
  const [error, setError] = useState(null);
  const startingRef = useRef(false);
  const mounted = useRef(true);
  const refreshSeq = useRef(0);
  const isDesktop = new URLSearchParams(window.location.search).get("entry") === "webgui";
  const refresh = useCallback(async (withProbe = false) => {
    const seq = ++refreshSeq.current;
    setLoading(true);
    try {
      const data = await requestJson(`/auth/sjtu/status${withProbe ? "?probe=1" : ""}`);
      if (mounted.current && seq === refreshSeq.current) setStatus(data);
    } catch (e) {
      if (mounted.current && seq === refreshSeq.current) flash(errorMessage(e,tr("settings.authStatusFailed")));
    } finally { if (mounted.current && seq === refreshSeq.current) setLoading(false); }
  }, [flash]);
  useEffect(() => { mounted.current=true; refresh(false); return ()=>{mounted.current=false;}; }, [refresh]);
  const startLogin = async site => {
    if (startingRef.current) return;
    startingRef.current=true; setStarting(site); setError(null);
    try {
      const data = await requestJson(`/auth/sjtu/${site}/begin`, {method:"POST"});
      if (!data.dialog) throw new Error(tr("settings.auth.desktopOnly"));
      if (mounted.current) setActive(data);
    } catch (e) {
      if (mounted.current) setError({site, message:errorMessage(e, tr("settings.authStartFailed"))});
    } finally { startingRef.current=false; if (mounted.current) setStarting(""); }
  };
  const cancelLogin = async site => {
    if (startingRef.current) return;
    startingRef.current=true; setStarting(site);
    try {
      await requestJson(`/auth/sjtu/${site}/cancel`, {method:"POST"});
      if (mounted.current) { setActive(null); setError(null); }
    } catch (e) {
      if (mounted.current) setError({site, message:errorMessage(e, tr("settings.auth.cancelFailed"))});
    } finally { startingRef.current=false; if (mounted.current) setStarting(""); }
  };
  const saveJCourse = async () => {
    if (savingKey || !jkey.trim()) return;
    setSavingKey(true); setError(null);
    try {
      await requestJson("/auth/sjtu/jcourse", {
        method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify({api_key:jkey.trim()}),
      });
      if (mounted.current) { setJkey(""); setEditingKey(false); notice(tr("settings.saved")); refresh(true); }
    } catch (e) {
      if (mounted.current) setError({site:"jcourse", message:errorMessage(e,tr("settings.saveFailed"))});
    } finally { if (mounted.current) setSavingKey(false); }
  };
  return <div className="auth-settings">
    <div className="auth-head">
      <button className="dialog-cancel ui-button" type="button" onClick={()=>refresh(true)} disabled={loading}>
        {loading?tr("settings.auth.checking"):tr("settings.auth.recheck")}
      </button>
    </div>
    <div className="mc-list auth-list">{SJTU_SITES.map(site=>{
      if (site.method==="discourse") return <ShuiyuanAuthCard key={site.key} site={site} status={status}
        onSaved={()=>{setStatus(previous=>({...previous,shuiyuan:{configured:true,valid:true}}));refresh(false);}}/>;
      const state=authState(site,status), signingIn=active?.site===site.key;
      const showKey=site.method==="key" && (editingKey || status?.jcourse?.configured===false);
      return <section className="mc-card auth-site" key={site.key}>
        <div className="auth-site-head">
          <span className={"auth-pill "+state.tone}><i className="dot"/>{state.label}</span>
          <strong className="auth-site-id">{site.host} · {tr(`settings.site.${site.key}`)}</strong>
          <div className="auth-site-actions">
            {site.method==="key" && !showKey && <button className="dialog-confirm ui-button" type="button" disabled={!status}
              onClick={()=>{setEditingKey(true);setError(null);}}>{tr("settings.auth.signIn")}</button>}
            {site.method==="browser" && (signingIn ? <>
              <button className="dialog-cancel ui-button" type="button" disabled={!!starting} onClick={()=>startLogin(site.key)}>{tr("settings.auth.showWindow")}</button>
              <button className="dialog-cancel ui-button" type="button" disabled={!!starting} onClick={()=>cancelLogin(site.key)}>{tr("common.cancel")}</button>
            </> : <button className="dialog-confirm ui-button" type="button" disabled={!isDesktop || !!starting} onClick={()=>startLogin(site.key)}
              title={!isDesktop?tr("settings.auth.desktopOnly"):undefined}>{starting===site.key?tr("settings.auth.checking"):tr("settings.auth.signIn")}</button>)}
          </div>
        </div>
        {showKey && <div className="auth-key-row">
          <input type="password" autoComplete="off" className="mc-input" placeholder={tr("settings.auth.keyPlaceholder")} value={jkey}
            aria-label={tr("settings.auth.keyLabel")} onChange={e=>setJkey(e.target.value)}
            onKeyDown={e=>{if(e.key==="Enter"){e.preventDefault();saveJCourse();}}}/>
          <button className="dialog-confirm ui-button" type="button" disabled={savingKey||!jkey.trim()} onClick={saveJCourse}>{savingKey?tr("settings.auth.verifying"):tr("common.save")}</button>
          {editingKey && <button className="dialog-cancel ui-button" type="button" disabled={savingKey} onClick={()=>{setEditingKey(false);setJkey("");setError(null);}}>{tr("common.cancel")}</button>}
        </div>}
        {error?.site===site.key && <div className="auth-error" role="alert">{error.message}</div>}
      </section>;
    })}</div>
  </div>;
}

const SettingsFooterContext = createContext(null);

function SettingsSaveRow({children}) {
  const target = useContext(SettingsFooterContext);
  return target ? createPortal(<div className="settings-save-row">{children}</div>, target) : null;
}

function SettingsDialog({ onClose, theme, setTheme, accent, setAccent, onLocaleChange, flash, notice, initialTab }) {
  const [tab, setTab] = useState(initialTab || "ui");
  const [footerNode, setFooterNode] = useState(null);
  const closeRef = useRef(null);
  useDialogLifecycle(onClose, closeRef);
  const tabs = [
    {id:"ui", label:tr("settings.tab.general")},
    {id:"providers", label:tr("settings.tab.providers")},
    {id:"runtime", label:tr("settings.tab.runtime")},
    {id:"auth", label:tr("settings.tab.accounts")},
  ];
  const activeTab = tabs.find(t => t.id === tab) || tabs[0];
  return (
    <div className="overlay settings-overlay" onClick={e => { if (e.target===e.currentTarget) onClose(); }}>
      <div className="settings-dialog" role="dialog" aria-modal="true" aria-labelledby="settings-title">
        <div className="settings-head">
          <div className="title" id="settings-title">{tr("settings.title")}</div>
          <button ref={closeRef} className="close ui-icon-button" onClick={onClose} aria-label={tr("settings.close")}><Icon name="close"/></button>
        </div>
        <div className="settings-body">
          <nav className="settings-tabs" role="tablist" aria-label={tr("settings.sections")}>
            {tabs.map(t => (
              <button key={t.id} type="button" role="tab" aria-selected={tab===t.id}
                aria-controls={`settings-panel-${t.id}`} id={`settings-tab-${t.id}`}
                className={"settings-tab" + (tab===t.id?" active":"")} onClick={()=>setTab(t.id)}>
                {t.label}
              </button>
            ))}
          </nav>
          <SettingsFooterContext.Provider value={footerNode}>
          <div className="settings-content" role="tabpanel" id={`settings-panel-${tab}`} aria-labelledby={`settings-tab-${tab}`}>
            <header className="settings-pane-head">
              <h2>{activeTab.label}</h2>
            </header>
            <div className="settings-pane-body">
            {tab==="providers" && <ProvidersTab flash={flash} notice={notice}/>}
            {tab==="runtime" && <RuntimeTab flash={flash} notice={notice}/>}
            {tab==="auth" && <AuthTab flash={flash} notice={notice}/>}
            {tab==="ui" && (
              <UITab theme={theme} setTheme={setTheme} accent={accent} setAccent={setAccent}
                onLocaleChange={onLocaleChange} flash={flash} notice={notice}/>
            )}
            </div>
            <div className="settings-footer" ref={setFooterNode}/>
          </div>
          </SettingsFooterContext.Provider>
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
        <div className="dialog-title" id="rename-dialog-title">{tr("common.rename")} {mode === "chat" ? tr("mode.chat") : tr("mode.session")}</div>
        <input ref={ref} value={name} onChange={e => setName(e.target.value)}
               onKeyDown={e => { if (e.key==="Enter" && name.trim() && name.trim() !== item?.title) { onRename(ownerId, name.trim()); onClose(); } }} />
        <div className="dialog-row">
          <button className="dialog-cancel ui-button" onClick={onClose}>{tr("common.cancel")}</button>
          <button className="dialog-confirm ui-button" onClick={() => { onRename(ownerId, name.trim()); onClose(); }}
                  disabled={!name.trim() || name.trim() === item?.title}>{tr("common.confirm")}</button>
        </div>
      </div>
    </div>);}

function DeleteContextDialog({ target, onDelete, onClose }) {
  const [deleting, setDeleting] = useState(false);
  const cancelRef = useRef(null);
  const pendingRef = useRef(false);
  const close = () => { if (!pendingRef.current) onClose(); };
  useDialogLifecycle(close, cancelRef);
  const remove = async () => {
    if (pendingRef.current) return;
    pendingRef.current = true;
    setDeleting(true);
    const deleted = await onDelete(target.ownerId, target.mode);
    pendingRef.current = false;
    if (deleted) onClose();
    else setDeleting(false);
  };
  return <div className="overlay" onClick={e => { if (e.target === e.currentTarget) close(); }}>
    <div className="dialog" role="dialog" aria-modal="true" aria-labelledby="delete-dialog-title" aria-describedby="delete-dialog-name" aria-busy={deleting}>
      <div className="dialog-title" id="delete-dialog-title">{tr(target.mode === "chat" ? "conversation.deleteChat" : "conversation.deleteSession")}</div>
      <p id="delete-dialog-name" className="delete-dialog-name">{target.title}</p>
      <div className="dialog-row">
        <button ref={cancelRef} className="dialog-cancel ui-button" disabled={deleting} onClick={close}>{tr("common.cancel")}</button>
        <button className="dialog-confirm dialog-danger ui-button" disabled={deleting} onClick={remove}>{tr("common.delete")}</button>
      </div>
    </div>
  </div>;
}

function NewChatDialog({ onCreate, onClose }) {
  const [name, setName] = useState(tr("conversation.newChat"));
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const pendingRef = useRef(false);
  const ref = useRef(null);
  const close = () => { if (!pendingRef.current) onClose(); };
  useDialogLifecycle(close, ref);
  useEffect(() => { ref.current?.select(); }, []);
  const create = async () => {
    if (!name.trim() || pendingRef.current) return;
    pendingRef.current = true;
    setCreating(true); setError("");
    try { await onCreate(name.trim()); onClose(); }
    catch (failure) { setError(errorMessage(failure, tr("conversation.createFailed"))); }
    finally { pendingRef.current = false; setCreating(false); }
  };
  return (
    <div className="overlay" onClick={e => { if (e.target===e.currentTarget) close(); }}>
      <div className="dialog chat-dialog" role="dialog" aria-modal="true" aria-labelledby="new-chat-dialog-title">
        <div className="dialog-title" id="new-chat-dialog-title">{tr("conversation.startChat")}</div>
        <input ref={ref} value={name} onChange={e => setName(e.target.value)}
          onKeyDown={e => { if (e.key==="Enter") create(); }} />
        {error && <div className="ws-validation" role="alert">{error}</div>}
        <div className="dialog-row">
          <button className="dialog-cancel ui-button" onClick={close}>{tr("common.cancel")}</button>
          <button className="dialog-confirm ui-button" onClick={create} disabled={!name.trim() || creating}>
            {creating ? tr("common.creating") : tr("conversation.createChat")}
          </button>
        </div>
      </div>
    </div>);}

/* ── Workspace dialog (session creation requires a workspace) ─────── */
function WorkspaceDialog({ onClose, createSession }) {
  const [path, setPath] = useState("");
  const [title, setTitle] = useState(tr("conversation.newSession"));
  const [val, setVal] = useState(null);
  const [checking, setChecking] = useState(false);
  const [creating, setCreating] = useState(false);
  const [err, setErr] = useState("");
  const [completions, setCompletions] = useState([]);
  const [compIdx, setCompIdx] = useState(-1);
  const inputRef = useRef(null);
  const popupRef = useRef(null);
  const compTimer = useRef(null);
  const pathRef = useRef("");
  const validationRef = useRef({seq:0, controller:null});
  const completionRef = useRef({seq:0, controller:null});
  const mountedRef = useRef(true);
  const creatingRef = useRef(false);
  const close = () => { if (!creatingRef.current) onClose(); };
  useDialogLifecycle(close, inputRef);
  useEffect(() => () => {
    mountedRef.current = false;
    validationRef.current.controller?.abort();
    completionRef.current.controller?.abort();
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
    if (!mountedRef.current || p !== pathRef.current) return;
    validationRef.current.controller?.abort();
    const seq = ++validationRef.current.seq;
    const controller = new AbortController();
    validationRef.current.controller = controller;
    const current = () => mountedRef.current && seq === validationRef.current.seq && p === pathRef.current;
    if (!p.trim()) { setVal(null); setChecking(false); return; }
    setChecking(true);
    try {
      const value = await requestJson("/workspace/validate?path="+encodeURIComponent(p), {signal:controller.signal});
      if (current()) setVal({...value, input:p});
    } catch(e) { if (current()) setVal(null); }
    if (current()) setChecking(false);
  };

  const fetchCompletions = async (v) => {
    if (!mountedRef.current || v !== pathRef.current) return;
    completionRef.current.controller?.abort();
    const seq = ++completionRef.current.seq;
    const controller = new AbortController();
    completionRef.current.controller = controller;
    const current = () => mountedRef.current && seq === completionRef.current.seq && v === pathRef.current;
    if (!v.trim()) { setCompletions([]); return; }
    try {
      const data = await requestJson("/workspace/list?prefix="+encodeURIComponent(v), {signal:controller.signal});
      if (current()) setCompletions(Array.isArray(data) ? data : []);
    } catch(e) { if (current()) setCompletions([]); }
  };

  const changePath = value => {
    pathRef.current = value;
    validationRef.current.seq += 1; completionRef.current.seq += 1;
    validationRef.current.controller?.abort(); completionRef.current.controller?.abort();
    setPath(value); setVal(null); setChecking(false); setCompletions([]); setErr("");
  };

  const scheduleComplete = (v) => {
    if (compTimer.current) clearTimeout(compTimer.current);
    setCompIdx(-1);
    compTimer.current = setTimeout(() => fetchCompletions(v), 150);
  };

  const pickCompletion = (item) => {
    setCompletions([]);
    setCompIdx(-1);
    changePath(item.path);
    setTimeout(() => validate(item.path), 50);
  };

  const create = async () => {
    if (creatingRef.current) return;
    if (checking || !val || !val.valid || val.input !== pathRef.current) { setErr(tr("workspace.existingRequired")); return; }
    creatingRef.current = true;
    setCreating(true); setErr("");
    try {
      await createSession(val.resolved, title.trim()||tr("conversation.newSession"));
      onClose();
    } catch(e) { setErr(errorMessage(e,tr("conversation.createSessionFailed"))); }
    setCreating(false);
    creatingRef.current = false;
  };

  return (
    <div className="overlay" onClick={e=>{if(e.target===e.currentTarget) close();}}>
      <div className="dialog ws-dialog" role="dialog" aria-modal="true" aria-labelledby="workspace-dialog-title">
        <div className="dialog-title" id="workspace-dialog-title">{tr("workspace.select")}</div>
        <div className="settings-field" style={{position:"relative"}}>
          <label>{tr("workspace.directory")}</label>
          <input ref={inputRef} value={path} spellCheck={false}
                 onChange={e=>{changePath(e.target.value); scheduleComplete(e.target.value);}}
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
                  <span className="ws-comp-icon"><Icon name="folder" size={16}/></span>
                  <span className="ws-comp-name">{c.name}</span>
                  <span className="ws-comp-path">{c.path}</span>
                </div>
              ))}
            </div>
          )}
        </div>
        {(checking || val) && <div className="ws-validation">
          {checking ? <span className="ws-checking">{tr("settings.auth.checking")}</span>
           : val && val.valid ? <span className="ws-ok">{tr("workspace.valid")} <span className="ws-resolved">{val.resolved}</span></span>
           : val ? <span className="ws-err">{tr("workspace.invalid")}</span>
           : null}
        </div>}
        <div className="settings-field">
          <label>{tr("workspace.title")}</label>
          <input value={title} onChange={e=>setTitle(e.target.value)} placeholder={tr("conversation.newSession")}/>
        </div>
        {err && <div className="ws-validation"><span className="ws-err">{err}</span></div>}
        <div className="dialog-row">
          <button className="dialog-cancel ui-button" onClick={close}>{tr("common.cancel")}</button>
          <button className="dialog-confirm ui-button" onClick={create} disabled={creating || checking || !(val && val.valid && val.input === path)}>{creating?tr("common.creating"):tr("conversation.createSession")}</button>
        </div>
      </div>
    </div>
  );
}

/* ── Slash command completion popup ─────────────────────────────── */
function CommandPopup({items, selected, onSelect, popupRef}) {
  if (!items || items.length === 0) return null;
  return (
    <div className="cmd-popup" ref={popupRef} role="listbox" aria-label={tr("command.listLabel")}>
      {items.map((it, i) => (
        <div key={i} className={"cmd-item"+(i===selected?" active":"")} role="option"
          aria-selected={i===selected} onClick={()=>onSelect(i)}>
          <span className="cmd-label">{it.label}</span>
          {it.detail ? <span className="cmd-detail">{messageText(it.detail_ui,it.detail)}</span> : null}
        </div>
      ))}
    </div>
  );
}

const PERMISSION_MODES = ["ask", "accept_edits", "plan", "full"].map(value=>({value,labelKey:`permissions.${value}`}));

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
        title={tr("composer.permissionMode")}>
        <span>{tr(selected.labelKey)}</span>
      </button>
      {open && (
        <div className="perm-mode-menu" id="permission-mode-listbox" role="listbox" aria-label={tr("composer.permissionMode")}>
          {PERMISSION_MODES.map((item, index) => (
            <button key={item.value} ref={node => { optionRefs.current[index] = node; }} type="button" role="option"
              aria-selected={item.value === selected.value}
              className={"perm-mode-option" + (item.value === selected.value ? " active" : "")}
              onClick={() => choose(item.value)}>
              <span className="perm-mode-option-copy">
                <strong>{tr(item.labelKey)}</strong>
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
    label={modelLabel(catalog, selection)}
    title={tr("composer.model")} options={options} disabled={disabled}
    onChange={option=>onChange(selectionForModel(option.entry,effort))}
    footer={<div className="model-effort-control">
      <div className="model-effort-head"><span>{tr("models.effortLabel")}</span><strong>{tr(`models.effort.${effort}`)}</strong></div>
      <input type="range" min="0" max={EFFORT_LEVELS.length-1} step="1" value={effortIndex}
        aria-label={tr("models.effortAria")} aria-valuetext={tr(`models.effort.${effort}`)} disabled={disabled || !selection}
        onChange={event=>onChange({...selection,effort:EFFORT_LEVELS[Number(event.target.value)]})}/>
      <div className="model-effort-labels" aria-hidden="true">
        {EFFORT_LEVELS.map(value=><span key={value}>{tr(`models.effort.${value}`)}</span>)}
      </div>
    </div>}/>;
}

/* ── App ──────────────────────────────────────────────────────────── */
function App() {
  // Chat is the neutral entry point; switching to Session is an explicit action
  // from the centered mode control rather than a persisted startup context.
  const [mode, setModeState] = useState("chat");
  const [sessions, setSessionsState] = useState([]);
  const [chats, setChatsState] = useState([]);
  const collectionRevisionsRef = useRef({chat:0, session:0});
  const listRequestsRef = useRef({chat:0, session:0});
  const setSessions = useCallback(update => {collectionRevisionsRef.current.session++; setSessionsState(update);}, []);
  const setChats = useCallback(update => {collectionRevisionsRef.current.chat++; setChatsState(update);}, []);
  const [currentByMode, setCurrentByMode] = useState({session:"", chat:""});
  const currentId = currentByMode[mode] || "";
  const currentKey = ownerKey(mode, currentId);
  const {
    messages, dispatchMsg, dispatchOwnerMsg, messageRevisionsRef, runsByOwner, runsByOwnerRef,
    setRunsByOwner, currentRun, currentKeyRef, streamAbortControllersRef,
    setOwnerRun, clearOwnerRun,
  } = useConversationState(currentKey);
  const pendingApproval = currentRun?.pendingApproval || null;
  const pendingAsk = currentRun?.pendingAsk || null;
  const [pendingCommands, setPendingCommands] = useState({});
  const pendingCommand = pendingCommands[currentKey] || null;
  const loading = !!currentRun;
  const streaming = currentRun?.status === "streaming";
  const cursorActive = loading && !pendingApproval && !pendingAsk && currentRun?.status !== "finishing";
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
  const [askDraft, setAskDraft] = useState(""); // free-text answer for the ask_user card
  const [permMode, setPermMode] = useState("ask"); // permission mode (Phase 2)
  const [modelCatalog, setModelCatalog] = useState(null);
  const [modelSelection, setModelSelection] = useState(null);
  const [notice, setNotice] = useState(""); // positive transient toast (auto-approved, rule added)
  const [permTimeout, setPermTimeout] = useState(300); // approval timeout (s), from /permissions (Phase 3)
  const [approvalCountdown, setApprovalCountdown] = useState(0); // live countdown for the pending banner
  const [showTasks, setShowTasks] = useState(false); // scheduler task panel
  const [tasks, setTasks] = useState([]);
  const [taskDraft, setTaskDraft] = useState(defaultTaskDraft);
  const [creatingTask, setCreatingTask] = useState(false);
  const creatingTaskRef = useRef(false);
  const [taskRuns, setTaskRuns] = useState({}); // task_id -> runs[] (expanded)
  const [ctxMenu, setCtxMenu] = useState(null); // { ownerId, mode, x, y } or null
  const [renameTarget, setRenameTarget] = useState(null);
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [showSettings, setShowSettings] = useState(false);
  const [settingsTab, setSettingsTab] = useState("ui");
  const [showWorkspace, setShowWorkspace] = useState(false);
  const [showNewChat, setShowNewChat] = useState(false);
  const [previewAtt, setPreviewAtt] = useState(null);
  const [theme, setThemeState] = useState(() => normalizeTheme(UI_CONFIG && UI_CONFIG.default_theme));
  const [accent, setAccentState] = useState(() => normalizeAccent(UI_CONFIG && UI_CONFIG.default_accent));
  const [dropActive, setDropActive] = useState(false);
  // Which owner a file is on the wire for, and how far along. Keyed because
  // the progress bar is view state: an unkeyed counter left a frozen bar on
  // whichever context the user switched to.
  const [uploads, setUploads] = useState([]);
  const uploadTicketsRef = useRef(new Map());
  const nextUploadRef = useRef(0);
  const composerRevisionRef = useRef(0);
  const draftsRef = useRef(undefined);
  if (draftsRef.current === undefined) draftsRef.current = loadDrafts();
  const draftSaveTimerRef = useRef(0);
  const activeDraftKey = useCallback(() => draftKey(mode, currentId), [mode, currentId]);
  const persistDraftsSoon = useCallback(() => {
    if (draftSaveTimerRef.current) clearTimeout(draftSaveTimerRef.current);
    draftSaveTimerRef.current = setTimeout(() => {
      draftSaveTimerRef.current = 0;
      saveDrafts(draftsRef.current);
    }, 200);
  }, []);
  const flushDrafts = useCallback(() => {
    if (draftSaveTimerRef.current) {
      clearTimeout(draftSaveTimerRef.current);
      draftSaveTimerRef.current = 0;
    }
    saveDrafts(draftsRef.current);
  }, []);
  useEffect(() => {
    const flush = () => flushDrafts();
    const onVisibility = () => { if (document.visibilityState === "hidden") flushDrafts(); };
    window.addEventListener("beforeunload", flush);
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      window.removeEventListener("beforeunload", flush);
      document.removeEventListener("visibilitychange", onVisibility);
      flushDrafts();
    };
  }, [flushDrafts]);
  // The workspace stage owns the page scrollbar; keeping the ref on that
  // viewport preserves auto-scroll while leaving the message column centered.
  const convRef = useRef(null);
  const composingRef = useRef(false);
  const composerResizeFrameRef = useRef(0);
  const composerResizeRequestRef = useRef(null);
  const refreshAbortRef = useRef(new Map());
  const unsavedOwnersRef = useRef(new Set());
  const attachmentRevisionsRef = useRef({});
  const attachmentRequestsRef = useRef({});
  const contextSwitchSeqRef = useRef(0);
  const modelWritesRef = useRef(new Map());
  const pendingModelSelectionsRef = useRef(new Map());
  const permissionWritesRef = useRef(new Map());
  const commandRequestSeqRef = useRef(0);
  const nextRunGenerationRef = useRef(0);
  const permissionRequestSeqRef = useRef(0);
  const creatingChatRef = useRef(false);
  const creatingChatPromiseRef = useRef(null);
  const menuRef = useRef(null);
  const dropCounter = useRef(0);
  const taskStatusRef = useRef({}); // owner key -> { task_id: status }
  const taskRequestsRef = useRef(0);
  const taskRefreshPendingRef = useRef(new Set()); // owner keys awaiting a refresh
  const sessionBusyRef = useRef(false);
  const uiRevisionRef = useRef(Number(UI_CONFIG && UI_CONFIG.revision) || 0);
  const uiSaveChainRef = useRef(Promise.resolve());
  const sendInFlightRef = useRef(new Set());
  // Interaction ids with a decision on the wire. The optimistic clear below is
  // synchronous, so a double click would otherwise read the same pending card
  // twice and submit it twice.
  const resolvingRef = useRef(new Set());
  const [cmd, setCmd] = useState({open:false, items:[], replaceFrom:0, selected:0});
  const cmdTimer = useRef(null);
  const cmdPopupRef = useRef(null);
  const dispatchingRef = useRef(new Set()); // re-entry guard for slash dispatch (across the async boundary)

  const activeItems = useMemo(() => mode === "chat" ? chats : sessions, [mode, chats, sessions]);
  const validMessages = useMemo(
    () => messages.filter(m => m && m.type),
    [messages],
  );
  const [mathTick, setMathTick] = useState(0); // bumped once when lazy KaTeX becomes ready
  const renderedMessages = useMemo(
    () => groupToolRuns(groupImageRuns(groupRunMessages(dropRedundantAttachmentChips(validMessages)))),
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

  // SJTU auth completion: the Settings Authentication flow navigates to
  // /?entry=webgui&auth=complete&site=<site> after login; the desktop shell
  // snapshots the session cookies on that navigation, then this app reopens
  // Settings on the Authentication tab with a toast. Strip the marker from the
  // URL so a refresh does not re-trigger.
  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    if (params.get("auth") === "complete") {
      setSettingsTab("auth");
      setShowSettings(true);
      params.delete("auth");
      params.delete("site");
      const next = params.toString();
      window.history.replaceState({}, "", window.location.pathname + (next ? "?" + next : ""));
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // IME composition produces several transient input events for one Chinese
  // character.  Do not resize within that transaction: Qt WebEngine moves the
  // candidate window whenever the textarea's box changes.  For normal typing,
  // coalesce resize work into a single animation frame.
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

  const setComposerValue = useCallback((value, options = {}) => {
    composerRevisionRef.current += 1;
    const next = String(value || "");
    if (taRef.current) {
      taRef.current.value = next;
      if (!composingRef.current) {
        resizeComposerTextarea(taRef.current, mode, {forceMeasure:true});
        taRef.current.scrollTop = next ? taRef.current.scrollHeight : 0;
      }
    }
    setHasText(next.trim().length > 0);
    if (options.save !== false) {
      setDraftText(draftsRef.current, activeDraftKey(), next);
      persistDraftsSoon();
    }
  }, [activeDraftKey, mode, persistDraftsSoon]);

  useEffect(() => {
    // KaTeX loads lazily (lib/markdown.js). When it becomes ready, bump
    // mathTick so completed messages re-render with real math.
    whenMathReady(() => setMathTick(t => t + 1));
    loadSessions(); loadChats(); loadPermissions();
  }, []);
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
  }, [messages, loading, streaming, currentId, pendingCommand]);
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

  // Single-slot toasts: a new message replaces the current one. Track the
  // dismiss timer per slot so a stale timer cannot cut a newer message's
  // display short (each toast always shows for its full 4.5s).
  const toastTimerRef = useRef(null);
  const noticeTimerRef = useRef(null);
  const noticeQueueRef = useRef([]);
  const flash = useCallback((msg) => {
    setToast(msg);
    if (toastTimerRef.current) clearTimeout(toastTimerRef.current);
    toastTimerRef.current = setTimeout(() => { setToast(""); toastTimerRef.current = null; }, 4500);
  }, []);
  const showNotice = useCallback((msg) => {
    if (!msg) return;
    // One toast slot, but several tasks can finish in the same poll pass.
    if (noticeTimerRef.current) { noticeQueueRef.current.push(msg); return; }
    const showNext = () => {
      const queued = noticeQueueRef.current.shift();
      if (queued) { setNotice(queued); noticeTimerRef.current = setTimeout(showNext, 3000); }
      else { setNotice(""); noticeTimerRef.current = null; }
    };
    setNotice(msg);
    noticeTimerRef.current = setTimeout(showNext, 4500);
  }, []);

  // Expire a pending approval: the card goes, the run goes back to streaming,
  // and only for the request that actually expired.
  const dropExpiredApproval = useCallback((key, approvalId, message) => {
    setRunsByOwner(prev => clearPending(prev, key, "approval", approvalId));
    if (currentKeyRef.current === key) { setRejecting(false); setRejectDraft(""); }
    if (message) showNotice(message);
  }, [showNotice]);

  // Countdown is presentation only; the backend owns interaction expiry.
  useEffect(() => {
    if (!pendingApproval) { setApprovalCountdown(0); return; }
    if (permTimeout <= 0) { setApprovalCountdown(0); return; }
    const deadline = (pendingApproval.receivedAt || Date.now()) + permTimeout * 1000;
    const remaining = () => Math.max(0, Math.ceil((deadline - Date.now()) / 1000));
    setApprovalCountdown(remaining());
    const id = setInterval(() => {
      setApprovalCountdown(remaining());
      if (remaining() <= 0) {
        clearInterval(id);
        // Only backend events/decisions can finish an interaction.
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
    if (toolName === "write_file" || toolName === "edit_file") return a.path || "";
    if (toolName === "copy_attachment_to_workspace") return a.target_path || "";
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
      flash(errorMessage(error,tr("conversation.catalogFailed")));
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
        console.error(e);
        // Pull back whatever did land: the value snapping back says more than a
        // sentence about revisions, and the failure itself gets one sentence.
        try { await reloadUiPreferences(); }
        catch (reloadError) { console.error(reloadError); }
        flash(errorMessage(e,tr("settings.saveFailed")));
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

  // Language is applied once at module load, so switching means writing the
  // preference and reloading. The alternative is a UI half in one language and
  // half in another, and the Qt shell rebuilds its native tray menu anyway.
  const changeLocale = useCallback((value) => {
    const next = normalizeLocale(value);
    if (next === currentLocale()) return;
    void persistUiPreference({default_locale: next}).then(() => window.location.reload());
  }, [persistUiPreference]);

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    document.documentElement.style.colorScheme = THEMES.find(t => t.id === theme)?.tone || "dark";
  }, [theme]);
  useEffect(() => {
    const root = document.documentElement;
    root.setAttribute("data-accent", accent);
    // Read back what the cascade applied instead of trusting one source: the
    // picker also carries colours from config and the two can disagree.
    const applied = getComputedStyle(root);
    const contrast = contrastWithWhite(applied.getPropertyValue("--accent"));
    if (contrast === null) { root.style.removeProperty("--accent-ink"); return; }
    const dark = applied.getPropertyValue("--accent-ink-dark").trim();
    root.style.setProperty("--accent-ink",
      contrast >= WHITE_INK_MIN_CONTRAST ? "#ffffff" : (dark || "#101214"));
  }, [accent, theme]);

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
    const key = ownerKey(mode, currentId);
    const seq = permissionRequestSeqRef.current;
    try {
      const item = await api(base + currentId);
      if (key !== currentKeyRef.current || seq !== permissionRequestSeqRef.current) return;
      setPermMode(item.approval_mode || "ask");
    } catch (e) {
      if (key === currentKeyRef.current && seq === permissionRequestSeqRef.current) setPermMode("ask");
    }
  }, [api, currentId, mode, modelCatalog]);

  // ── Scheduled tasks (scheduler via Gateway /tasks) ──────────────────────
  // Refresh the task list. `open=false` refreshes in place without pulling a
  // drawer the user closed back over the conversation.
  const openTasks = useCallback(async (open = true) => {
    const key = ownerKey(mode, currentId), seq = ++taskRequestsRef.current;
    if (!key) { if (open) setShowTasks(true); setTasks([]); return; }
    if (key !== currentKeyRef.current) return;
    if (open) setShowTasks(true);
    const qs = taskFilterQuery(mode, currentId);
    const current = () => key === currentKeyRef.current && seq === taskRequestsRef.current;
    try {const d=await api("/tasks"+qs); if (current()) setTasks(Array.isArray(d) ? d : []);}
    catch {if (current()) setTasks([]);}
  }, [api, currentId, mode]);

  const createTask = useCallback(async () => {
    if (creatingTaskRef.current) return;
    if (!currentId) { flash(tr("tasks.ownerRequired")); return; }
    const d = taskDraft;
    if (!d.name.trim()) { flash(tr("tasks.nameRequired")); return; }
    const body = {
      name: d.name.trim(),
      prompt: d.prompt.trim() || d.name.trim(),
    };
    if (mode === "chat") body.chat_id = currentId;
    else body.session_id = currentId;
    if (d.kind === "once") {
      if (!d.once_date || !d.once_time) { flash(tr("tasks.dateRequired")); return; }
      const out = localDateTimeToIso(d.once_date, d.once_time);
      if (out.error) { flash(out.error); return; }
      body.run_at = out.iso;
    } else {
      const out = buildRecurringSchedule(d);
      if (out.error) { flash(out.error); return; }
      body.cron_expression = out.cron;
    }
    creatingTaskRef.current = true;
    setCreatingTask(true);
    let created = false;
    try {
      const r = await fetch(API+"/tasks", {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(body)});
      if (!r.ok) throw await responseError(r);
      setTaskDraft(defaultTaskDraft());
      created = true;
    } catch (e) { flash(errorMessage(e,tr("tasks.createFailed"))); }
    finally { creatingTaskRef.current = false; setCreatingTask(false); }
    if (created) await openTasks(false);
  }, [currentId, taskDraft, flash, mode, openTasks]);

  const cancelTask = useCallback(async (tid) => {
    try { await api("/tasks/"+tid, {method:"DELETE"}); await openTasks(false); }
    catch (e) { flash(errorMessage(e, tr("tasks.cancelFailed"))); }
  }, [flash, openTasks]);

  const triggerTaskNow = useCallback(async (tid) => {
    try { await api("/tasks/"+tid+"/trigger", {method:"POST"}); showNotice(tr("tasks.triggered")); }
    catch (e) { flash(errorMessage(e, tr("tasks.triggerFailed"))); }
  }, [flash, showNotice]);

  const toggleTaskRuns = useCallback(async (tid) => {
    if (taskRuns[tid]) { setTaskRuns(r => { const n={...r}; delete n[tid]; return n; }); return; }
    try { const d = await api("/tasks/"+tid+"/runs"); setTaskRuns(r => ({...r, [tid]: Array.isArray(d)?d:[]})); }
    catch (e) { flash(errorMessage(e,tr("tasks.historyFailed"))); }
  }, [api, taskRuns, flash]);

  const changeMode = useCallback(async (permMode) => {
    const requestSeq = ++permissionRequestSeqRef.current;
    const requestKey = currentKeyRef.current;
    setPermMode(permMode);
    let write;
    try {
      // Dispatch /approval <mode> so the backend command path is the single
      // source of truth (shared with the slash-command popup). Send the active
      // context (session_id + context_type) so the backend persists the mode
      // to the right session/chat (per-context approval mode).
      write = (permissionWritesRef.current.get(requestKey) || Promise.resolve()).catch(()=>{}).then(()=>requestJson(API+"/commands/dispatch", {method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({input:"/approval "+permMode, session_id:currentId||null, context_type:mode})})).then(outcome => {
          if (outcome.kind === "error") throw new Error(messageText(outcome, tr("conversation.switchFailed")));
          return outcome;
        });
      permissionWritesRef.current.set(requestKey, write);
      await write;
    } catch(e) {
      if (permissionWritesRef.current.get(requestKey) === write && currentKeyRef.current === requestKey) {
        flash(errorMessage(e,tr("conversation.permissionFailed")));
        restorePermissionMode();
      }
    }
    finally {
      if (permissionWritesRef.current.get(requestKey) === write) permissionWritesRef.current.delete(requestKey);
    }
  }, [flash, restorePermissionMode, currentId, mode]);

  const changeModelSelection = useCallback(async (nextSelection) => {
    if (!nextSelection || loading || streaming || pendingApproval || pendingAsk) return;
    if (!currentId) {
      setModelSelection(nextSelection);
      return;
    }
    const previous = modelSelection;
    const requestKey = ownerKey(mode, currentId);
    if (runsByOwnerRef.current[ownerKey(mode, currentId)]) return;
    setModelSelection(nextSelection);
    pendingModelSelectionsRef.current.set(requestKey, nextSelection);
    let write;
    const base = mode === "chat" ? "/chats/" : "/sessions/";
    try {
      write = (modelWritesRef.current.get(requestKey) || Promise.resolve()).catch(()=>{}).then(()=>api(base+currentId, {
        method:"PATCH", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({model_selection:nextSelection}),
      }));
      modelWritesRef.current.set(requestKey, write);
      const item = await write;
      if (modelWritesRef.current.get(requestKey) === write && currentKeyRef.current === requestKey) {
        setModelSelection(item.model_selection || nextSelection);
      }
      if (modelWritesRef.current.get(requestKey) === write) {
        if (mode === "chat") setChats(items=>items.map(value=>value.chat_id===currentId?{...value,...item}:value));
        else setSessions(items=>items.map(value=>value.session_id===currentId?{...value,...item}:value));
      }
    } catch (error) {
      if (modelWritesRef.current.get(requestKey) === write && currentKeyRef.current === requestKey) {
        setModelSelection(previous);
      }
      if (modelWritesRef.current.get(requestKey) === write && currentKeyRef.current === requestKey) flash(error?.status===409 ? tr("conversation.modelBusy") : errorMessage(error,tr("conversation.modelFailed")));
    }
    finally {
      if (modelWritesRef.current.get(requestKey) === write) {modelWritesRef.current.delete(requestKey); pendingModelSelectionsRef.current.delete(requestKey);}
    }
  }, [api, currentId, flash, loading, mode, modelSelection, pendingApproval, streaming]);

  const alwaysAllow = async () => {
    if (!pendingApproval) return;
    const {approval_id, tool_name, arguments: args} = pendingApproval;
    const signature = signatureFor(tool_name, args);
    const pattern = signature ? literalGlob(signature) : "";
    if (!pattern) { resolveApproval("approve"); return; } // nothing to pin a rule to
    try {
      await api("/approvals/rules", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({kind:"allow", tool:tool_name, pattern, scope:"persistent"}),
      });
    } catch (e) { /* the rule is a bonus; the approval below still stands */ }
    resolveApproval("approve");
  };

  const resolveApproval = async (decision, reason) => {
    if (!pendingApproval) return;
    const aid = pendingApproval.approval_id;
    if (resolvingRef.current.has(aid)) return;
    resolvingRef.current.add(aid);
    const key = currentKey;
    const interaction = pendingApproval;
    const generation = currentRun?.generation;
    setRunsByOwner(prev => clearPending(prev, key, "approval", aid));
    setRejecting(false);
    setRejectDraft("");
    try {
      await api("/approvals/"+aid+"/"+decision, {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify(decision === "reject" ? {reason: (reason||"").trim() || "rejected by user"} : {}),
      });
    } catch(e) {
      // The run is still parked on this request, so nothing will resume it. Put
      // the card back - unless a newer request already took its place - rather
      // than leaving a stream that can never stream.
      if (e?.status !== 404 && e?.status !== 409) setRunsByOwner(prev => restorePending(prev, key, "approval", interaction, generation));
      flash(e?.status === 404
        ? tr("approval.unknown")
        : tr("approval.sendFailed"));
    } finally {
      resolvingRef.current.delete(aid);
    }
  };

  const resolveAsk = async (answer) => {
    if (!pendingAsk) return;
    const aid = pendingAsk.ask_id;
    if (resolvingRef.current.has(aid)) return;
    resolvingRef.current.add(aid);
    const key = currentKey;
    const interaction = pendingAsk;
    const generation = currentRun?.generation;
    setRunsByOwner(prev => clearPending(prev, key, "ask", aid));
    setAskDraft("");
    try {
      await api("/asks/"+aid+"/answer", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body: JSON.stringify({answer}),
      });
    } catch(e) {
      if (e?.status !== 404 && e?.status !== 409) setRunsByOwner(prev => restorePending(prev, key, "ask", interaction, generation));
      flash(e?.status === 404
        ? tr("interaction.unknown")
        : tr("interaction.sendFailed"));
    } finally {
      resolvingRef.current.delete(aid);
    }
  };

  const loadSessions = useCallback(async () => {
    const seq = ++listRequestsRef.current.session, revision = collectionRevisionsRef.current.session;
    try { const d=await api("/sessions"); if (seq === listRequestsRef.current.session && revision === collectionRevisionsRef.current.session && Array.isArray(d)) setSessions(d); } catch (e) { flash(errorMessage(e,tr("conversation.gatewayFailed"))); }
  }, [api, flash]);

  const loadChats = useCallback(async () => {
    const seq = ++listRequestsRef.current.chat, revision = collectionRevisionsRef.current.chat;
    try { const d=await api("/chats"); if (seq === listRequestsRef.current.chat && revision === collectionRevisionsRef.current.chat && Array.isArray(d)) setChats(d); } catch (e) { flash(errorMessage(e,tr("conversation.chatsFailed"))); }
  }, [api, flash]);

  const refreshMessages = useCallback(async (id, targetMode=mode) => {
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    const targetKey = ownerKey(targetMode, id);
    const revision = messageRevisionsRef.current[targetKey] || 0;
    const previousController = refreshAbortRef.current.get(targetKey);
    if (previousController) previousController.abort();
    const controller = new AbortController();
    refreshAbortRef.current.set(targetKey, controller);
    try {
      const item=await api(base+id, {signal:controller.signal});
      // A running owner has an optimistic, event-backed local buffer. The
      // server history is intentionally one turn behind until the runner
      // persists its final result, so never replace an active buffer with it.
      if (!unsavedOwnersRef.current.has(targetKey) && !runsByOwnerRef.current[targetKey] && revision === (messageRevisionsRef.current[targetKey] || 0) && refreshAbortRef.current.get(targetKey) === controller) {
        dispatchOwnerMsg(targetKey, {type:"set", msgs:Array.isArray(item.messages)?item.messages:[], preserve_commands:true});
      }
    } catch(e) {
      // Refresh is best effort; stale and aborted requests stay quiet.
    } finally {
      if (refreshAbortRef.current.get(targetKey) === controller) {
        refreshAbortRef.current.delete(targetKey);
      }
    }
  }, [api, dispatchOwnerMsg, mode, runsByOwnerRef]);

  useEffect(() => {
    sessionBusyRef.current = loading || streaming || pendingApproval;
  }, [loading, streaming, pendingApproval]);

  useEffect(() => {
    if (!currentId) return;
    const ownerTaskKey = ownerKey(mode, currentId);
    let cancelled = false;
    const pollTasks = async () => {
      try {
        const d = await api("/tasks"+taskFilterQuery(mode, currentId));
        if (cancelled) return;
        const list = Array.isArray(d) ? d : [];
        if (showTasks) setTasks(list);

        // Snapshots are per owner; returning to a conversation must still
        // report what finished while it was off screen.
        const snapshots = taskStatusRef.current;
        const prev = snapshots[ownerTaskKey] || {};
        const next = {};
        let shouldRefreshMessages = false;
        for (const task of list) {
          const tid = task.task_id;
          const status = task.status || "waiting";
          next[tid] = status;
          const old = prev[tid];
          if (!old || old === status) continue;
          if (status === "queued") {
            showNotice(tr("tasks.queued",{name:task.name}));
          } else if (status === "running") {
            showNotice(tr("tasks.started",{name:task.name}));
          } else if (status === "completed") {
            showNotice(tr("tasks.completed",{name:task.name}));
            shouldRefreshMessages = true;
          } else if (status === "failed" || status === "limited" || status === "canceled" || status === "cancelled") {
            const cancelledTask = status === "canceled" || status === "cancelled";
            (cancelledTask ? showNotice : flash)(tr(cancelledTask ? "tasks.cancelled" : `tasks.${status}`,{name:task.name}));
            shouldRefreshMessages = true;
          }
        }
        snapshots[ownerTaskKey] = next;
        const owners = Object.keys(snapshots);
        for (const stale of owners.slice(0, Math.max(0, owners.length - 20))) delete snapshots[stale];

        if (shouldRefreshMessages) {
          if (!sessionBusyRef.current) {
            await refreshMessages(currentId, mode);
            if (mode === "chat") await loadChats();
            else await loadSessions();
          } else {
            taskRefreshPendingRef.current.add(ownerTaskKey);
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
    api, currentId, mode, showTasks,
    refreshMessages, loadChats, loadSessions, showNotice, flash,
  ]);

  useEffect(() => {
    if (!currentId || loading || streaming || pendingApproval) return;
    const key = ownerKey(mode, currentId);
    if (!taskRefreshPendingRef.current.has(key)) return;
    taskRefreshPendingRef.current.delete(key);
    refreshMessages(currentId, mode);
    if (mode === "chat") loadChats();
    else loadSessions();
  }, [loading, streaming, pendingApproval, currentId, mode, refreshMessages, loadChats, loadSessions]);

  const startContext = useCallback(() => {
    if (mode === "chat") setShowNewChat(true);
    else { setShowWorkspace(true); }
  }, [mode]);

  const onSessionCreated = async (s, ticket, draftRevision, migrateFrom=null) => {
    setSessions(p => [...p, s]);
    if (ticket === contextSwitchSeqRef.current) await switchContext(s.session_id, "session", ticket, draftRevision, migrateFrom);
  };

  const switchContext = async (id, targetMode=mode, requestSeq=++contextSwitchSeqRef.current, draftRevision=null, migrateFrom=null) => {
    setCtxMenu(null);
    commandRequestSeqRef.current++;
    if (cmdTimer.current) clearTimeout(cmdTimer.current);
    setCmd({open:false, items:[], replaceFrom:0, selected:0});
    permissionRequestSeqRef.current += 1;
    if (id === currentByMode[targetMode] && targetMode === mode) return true;
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    const targetKey = ownerKey(targetMode, id);
    const revision = messageRevisionsRef.current[targetKey] || 0;
    // Defer setCurrentId until the session validates; a 404 (typo / stale id)
    // must leave the UI on the previous session, not a phantom one.
    try {
      const item = await api(base+id);
      if (requestSeq !== contextSwitchSeqRef.current) return false;
      const sourceIsNew = !!migrateFrom && migrateFrom.startsWith(`${targetMode}:`) && migrateFrom.endsWith(":new");
      if (sourceIsNew && draftRevision !== null && composerRevisionRef.current !== draftRevision) {
        setDraftText(draftsRef.current, targetKey, taRef.current ? taRef.current.value : "");
        removeDraftKey(draftsRef.current, migrateFrom);
      } else if (sourceIsNew) {
        migrateDraft(draftsRef.current, migrateFrom, targetKey);
      }
      const draft = draftsRef.current[targetKey];
      setPreviewAtt(null);
      setModeState(targetMode);
      setCurrentByMode(prev => ({...prev, [targetMode]: id}));
      currentKeyRef.current = targetKey;
      setComposerValue(draft ? draft.text : "", {save:false});
      setStagedAttachments(draft ? draft.attachments : []);
      setPermMode(item.approval_mode || "ask");
      setModelSelection(pendingModelSelectionsRef.current.get(targetKey) || effectiveSelection(modelCatalog, item.model_selection));
      setRejecting(false);
      setRejectDraft("");
      setDropActive(false); dropCounter.current = 0;
      persistDraftsSoon();
      // The ref, not the render closure: a run that started or finished since
      // this render must be seen the same way refreshMessages sees it.
      if (!unsavedOwnersRef.current.has(targetKey) && !runsByOwnerRef.current[targetKey] && revision === (messageRevisionsRef.current[targetKey] || 0)) {
        dispatchOwnerMsg(targetKey, {type:"set", msgs:Array.isArray(item.messages)?item.messages:[], preserve_commands:true});
      }
      await loadAttachments(id, targetMode, requestSeq);
      return true;
    } catch(e) { flash(errorMessage(e,tr("conversation.loadFailed",{mode:tr(`mode.${targetMode}`)}))); }
    return false;
  };

  const changeContextMode = async (targetMode) => {
    if (targetMode === mode) return;
    const requestSeq = ++contextSwitchSeqRef.current;
    commandRequestSeqRef.current++;
    if (cmdTimer.current) clearTimeout(cmdTimer.current);
    permissionRequestSeqRef.current += 1;
    setShowTasks(false);
    setDropActive(false); dropCounter.current = 0;
    setPreviewAtt(null);
    setAttachments([]);
    setModeState(targetMode);
    setCmd({open:false, items:[], replaceFrom:0, selected:0});
    const id = selectedContextForMode(currentByMode, targetMode);
    if (id && await switchContext(id, targetMode, requestSeq)) return;
    if (requestSeq !== contextSwitchSeqRef.current) return;
    setCurrentByMode(prev => ({...prev, [targetMode]: ""}));
    currentKeyRef.current = "";
    // With no context selected the view resolves to the empty owner key; never
    // dispatch a message-set here or a background run can be wiped.
    const draft = draftsRef.current[draftKey(targetMode, "")];
    setComposerValue(draft ? draft.text : "", {save:false});
    setStagedAttachments(draft ? draft.attachments : []);
    setPermMode("ask");
    setModelSelection(effectiveSelection(modelCatalog, null));
    setRejecting(false);
    setRejectDraft("");
  };

  const renameContext = async (ownerId, newName, targetMode=mode) => {
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    try {
      await api(base+ownerId, { method:"PATCH", headers:{"Content-Type":"application/json"}, body:JSON.stringify({title:newName}) });
      if (targetMode === "chat") setChats(p => p.map(c => c.chat_id===ownerId ? {...c, title:newName} : c));
      else setSessions(p => p.map(s => s.session_id===ownerId ? {...s, title:newName} : s));
      setCtxMenu(null);
    } catch(e) { flash(errorMessage(e,tr("conversation.renameFailed"))); }
  };

  const deleteContext = async (ownerId, targetMode=mode, ev) => {
    ev && ev.stopPropagation();
    setCtxMenu(null);
    contextSwitchSeqRef.current += 1;
    permissionRequestSeqRef.current += 1;
    const base = targetMode === "chat" ? "/chats/" : "/sessions/";
    try {
      await api(base+ownerId, { method:"DELETE" });
      if (targetMode === "chat") setChats(p => p.filter(c => c.chat_id!==ownerId));
      else setSessions(p => p.filter(s => s.session_id!==ownerId));
      // Everything below is scoped to the deleted owner: the user may have
      // opened another context while the DELETE was in flight, and the view
      // state belongs to whoever is on screen now.
      const deletedKey = ownerKey(targetMode, ownerId);
      removeDraftKey(draftsRef.current, deletedKey);
      persistDraftsSoon();
      dispatchOwnerMsg(deletedKey, {type:"set", msgs:[]});
      setCurrentByMode(prev => selectionAfterDelete(prev, targetMode, ownerId));
      if (currentKeyRef.current !== deletedKey) return true;
      currentKeyRef.current = "";
      setComposerValue("", {save:false});
      setPreviewAtt(null);
      setAttachments([]);
      setStagedAttachments([]);
      setPermMode("ask");
      setModelSelection(effectiveSelection(modelCatalog, null));
      return true;
    } catch(e) { flash(errorMessage(e,tr("conversation.deleteFailed",{mode:tr(`mode.${targetMode}`)}))); return false; }
  };

  /* ── Session creation (shared by the dialog and /session new) ─────── */
  const createSession = async (workspace, title) => {
    const ticket = ++contextSwitchSeqRef.current;
    const draftRevision = composerRevisionRef.current;
    const migrateFrom = currentKeyRef.current || draftKey("session", "");
    const s = await requestJson("/sessions", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({workspace, title: title || tr("conversation.newSession"), model_selection:modelSelection || effectiveSelection(modelCatalog, null)})});
    await onSessionCreated(s, ticket, draftRevision, migrateFrom);
    return s;
  };

  const createChat = async (title) => {
    const ticket = ++contextSwitchSeqRef.current;
    const draftRevision = composerRevisionRef.current;
    const migrateFrom = currentKeyRef.current || draftKey("chat", "");
    const chat = await api("/chats", {method:"POST", headers:{"Content-Type":"application/json"},
      body:JSON.stringify({title: title || tr("conversation.newChat"), model_selection:modelSelection || effectiveSelection(modelCatalog, null)})});
    setChats(p => [...p, chat]);
    if (ticket === contextSwitchSeqRef.current) await switchContext(chat.chat_id, "chat", ticket, draftRevision, migrateFrom);
    return chat;
  };

  const ensureChat = async (title=tr("conversation.newChat")) => {
    if (mode === "chat" && currentId) return {chat_id: currentId};
    if (!creatingChatPromiseRef.current) {
      creatingChatPromiseRef.current = createChat(title)
        .finally(() => { creatingChatPromiseRef.current = null; });
    }
    return creatingChatPromiseRef.current;
  };

  /* ── Slash commands (Runtime-owned: complete + dispatch via Gateway) ── */
  const scheduleComplete = (v) => {
    commandRequestSeqRef.current++;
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
    const seq = commandRequestSeqRef.current, key = currentKeyRef.current;
    const revision = composerRevisionRef.current;
    try {
      const r = await fetch(API+"/commands/complete?input="+encodeURIComponent(v));
      if (!r.ok) return;
      const res = await r.json();
      if (seq !== commandRequestSeqRef.current || key !== currentKeyRef.current || revision !== composerRevisionRef.current || taRef.current?.value !== v) return;
      const items = res.items || [];
      if (!items.length || res.kind === "none") {
        setCmd({open:false, items:[], replaceFrom:0, selected:0});
      } else {
        setCmd({open:true, items, replaceFrom:res.replace_from||0, selected:0});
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
      flash(tr("command.chatRestricted"));
      return;
    }
    const commandKey = currentKey;
    const targetId = currentId;
    const targetMode = mode;
    if (dispatchingRef.current.has(commandKey)) return;
    dispatchingRef.current.add(commandKey);
    setPendingCommands(previous => ({...previous, [commandKey]:{name:commandName, startedAt:Date.now()}}));
    setCmd({open:false, items:[], replaceFrom:0, selected:0});
    setComposerValue("");
    const restore = () => {
      if (currentKeyRef.current === commandKey && !(taRef.current?.value || "").trim()) setComposerValue(text);
    };
    const reportError = message => {
      if (commandKey) dispatchOwnerMsg(commandKey, {type:"add-error", content:message, local_command:true});
      else flash(message);
      restore();
    };
    try {
      const outcome = await requestJson(API+"/commands/dispatch", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify({input:text, session_id:targetId || null, context_type:targetMode}),
      });
      if (outcome.kind === "error") { reportError(messageText(outcome, tr("command.unknown"))); return; }
      if (outcome.kind === "result") {
        dispatchOwnerMsg(commandKey, {type:"add-cmd", result:outcome.result || {}, local_command:true});
        if (commandName !== "/compact" && currentKeyRef.current === commandKey && targetId) loadAttachments(targetId, targetMode);
      } else if (outcome.kind === "intent" && outcome.intent) {
        const it = outcome.intent;
        if (it.kind === "skill_run") {
          if (!targetId) { reportError(tr("command.sessionRequired")); return; }
          if (currentKeyRef.current !== commandKey) { reportError(tr("command.sessionChanged")); return; }
          send(it.task, it.skill_name);
          return;
        }
        reportError(tr("command.unknownAction"));
      }
    } catch (error) {
      reportError(errorMessage(error,tr("command.failed")));
    } finally {
      dispatchingRef.current.delete(commandKey);
      setPendingCommands(previous => {
        const next = {...previous}; delete next[commandKey]; return next;
      });
    }
  };
  const submitInput = () => {
    const v = taRef.current ? taRef.current.value : "";
    if (!v.trim()) return;
    if (!modelReady) { flash(tr("conversation.chooseModel")); return; }
    if (hasPendingUploads(currentKey)) { flash(tr("composer.uploadPending")); return; }
    if (loading || dispatchingRef.current.has(currentKey)) return;  // don't dispatch/send while a chat stream or command dispatch is active
    if (v.trim().startsWith("/") && (mode === "session" || v.trim().split(/\s+/, 1)[0] === "/compact")) dispatchSlashCommand(v);
    else send(v);
  };

  const loadAttachments = async (id, targetMode=mode, requestSeq=contextSwitchSeqRef.current) => {
    const targetKey = ownerKey(targetMode, id);
    const revision = attachmentRevisionsRef.current[targetKey] || 0;
    const seq = (attachmentRequestsRef.current[targetKey] || 0) + 1;
    attachmentRequestsRef.current[targetKey] = seq;
    const isCurrent = () => requestSeq === contextSwitchSeqRef.current && currentKeyRef.current === targetKey
      && revision === (attachmentRevisionsRef.current[targetKey] || 0) && seq === attachmentRequestsRef.current[targetKey];
    try {
      const d=await api("/attachments?"+ownerQuery(targetMode, id));
      if (isCurrent()) {
        const list=Array.isArray(d)?d:[];
        setAttachments(list);
        setStagedAttachments(reconcileDraft(draftsRef.current, targetKey, list));
        persistDraftsSoon();
      }
    } catch(e) {
      if (isCurrent()) setAttachments([]);
    }
  };

  /* ── Upload (click + drag-drop) ───────────────────────────────── */
  const hasPendingUploads = key => Array.from(uploadTicketsRef.current.values())
    .some(ticket => ticket.key === (key || "chat:new"));
  const publishUploads = () => setUploads(Array.from(uploadTicketsRef.current.values(), ticket => ({key:ticket.key, percent:ticket.percent})));
  const uploadFile = useCallback(async (file, source) => {
    if (!file || (!currentId && mode !== "chat")) return;
    const ticketId = ++nextUploadRef.current;
    const ticket = {key:currentKeyRef.current || "chat:new", percent:1};
    uploadTicketsRef.current.set(ticketId, ticket);
    publishUploads();
    let uploadOwnerId = currentId;
    const uploadMode = mode;
    try {
      if (!uploadOwnerId) {
        const chat = await ensureChat(file.name ? tr("conversation.attachmentTitle",{filename:file.name}).slice(0, 48) : tr("conversation.newChat"));
        uploadOwnerId = chat.chat_id;
      }
      const uploadKey = ownerKey(uploadMode, uploadOwnerId);
      ticket.key = uploadKey;
      publishUploads();
      const attachment = await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        const fd = new FormData();
        fd.append("file", file);
        xhr.upload.onprogress = event => {
          if (event.lengthComputable) {
            ticket.percent = Math.max(1, Math.round(100 * event.loaded / event.total));
            publishUploads();
          }
        };
        xhr.onload = () => {
          if (xhr.status < 200 || xhr.status >= 300) {
            const response = new Response(xhr.responseText, {status:xhr.status || 500,
              headers:{"Content-Type":xhr.getResponseHeader("Content-Type") || "text/plain"}});
            responseError(response).then(reject, reject);
            return;
          }
          try { resolve(JSON.parse(xhr.responseText)); } catch (error) { reject(error); }
        };
        xhr.onerror = () => reject(new ApiError("", {code:"errors.connectionUnavailable"}));
        xhr.onabort = () => reject(new ApiError("", {code:"composer.uploadFailed"}));
        xhr.open("POST", API+"/attachments?"+ownerQuery(uploadMode, uploadOwnerId)+"&source="+encodeURIComponent(source||"web_upload"));
        xhr.send(fd);
      });
      attachmentRevisionsRef.current[uploadKey] = (attachmentRevisionsRef.current[uploadKey] || 0) + 1;
      const draft = addDraftAttachment(draftsRef.current, uploadKey, attachment);
      persistDraftsSoon();
      if (currentKeyRef.current === uploadKey) {
        setAttachments(items => [...items.filter(item => item.attachment_id !== attachment.attachment_id), attachment]);
        setStagedAttachments(draft ? draft.attachments : []);
        if (isNativePreview(attachment)) setPreviewAtt(attachment);
      }
      dispatchOwnerMsg(uploadKey, {type:"add-uploaded", attachment});
      return attachment;
    } catch (error) {
      flash(errorMessage(error, tr("composer.uploadFailed")));
    } finally {
      uploadTicketsRef.current.delete(ticketId);
      publishUploads();
    }
  }, [currentId, dispatchOwnerMsg, flash, mode, ensureChat, persistDraftsSoon]);

  const removeStagedAttachment = useCallback(async (attachment) => {
    if (!attachment || !currentId) return;
    const key = ownerKey(mode, currentId);
    try {
      const response = await fetch(
        API+"/attachments/"+encodeURIComponent(attachment.attachment_id)+"?"+ownerQuery(mode, currentId),
        {method:"DELETE"},
      );
      if (!response.ok) throw await responseError(response);
      attachmentRevisionsRef.current[key] = (attachmentRevisionsRef.current[key] || 0) + 1;
      removeDraftAttachment(draftsRef.current, key, attachment.attachment_id);
      persistDraftsSoon();
      if (currentKeyRef.current !== key) return;
      setStagedAttachments(items => items.filter(item => item.attachment_id !== attachment.attachment_id));
      setAttachments(items => items.filter(item => item.attachment_id !== attachment.attachment_id));
      setPreviewAtt(current => current?.attachment_id === attachment.attachment_id ? null : current);
    } catch (e) {
      flash(errorMessage(e,tr("attachments.removeFailed")));
    }
  }, [currentId, flash, mode, previewAtt, persistDraftsSoon]);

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
  const onDragEnter = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    if (!currentId && mode !== "chat") return;
    dropCounter.current++;
    setDropActive(true);
  }, [currentId, mode]);
  const onDragOver = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    if (!currentId && mode !== "chat") return;
    e.dataTransfer.dropEffect = "copy";
  }, [currentId, mode]);
  const onDragLeave = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    dropCounter.current--;
    if (!e.currentTarget.contains(e.relatedTarget)) dropCounter.current = 0;
    if (dropCounter.current <= 0) { dropCounter.current = 0; setDropActive(false); }
  }, []);
  const onDrop = useCallback((e) => {
    e.preventDefault(); e.stopPropagation();
    dropCounter.current = 0; setDropActive(false);
    if (!currentId && mode !== "chat") return;
    const files = Array.from(e.dataTransfer.files||[]);
    for (const f of files) uploadFile(f, "drag_drop");
  }, [currentId, mode, uploadFile]);

  useEffect(() => {
    const reset = () => { dropCounter.current = 0; setDropActive(false); };
    window.addEventListener("dragend", reset);
    window.addEventListener("blur", reset);
    return () => { window.removeEventListener("dragend", reset); window.removeEventListener("blur", reset); };
  }, []);

  /* ── Abort ─────────────────────────────────────────────────────── */
  const abortChat = useCallback(async () => {
    if (!currentId || (!loading && !streaming && !pendingApproval)) return;
    const controller = streamAbortControllersRef.current.get(currentKey);
    const runId = runsByOwnerRef.current[currentKey]?.run_id;
    if (!runId) {controller?.abort(); return;}
    // Let the server finish cancellation and persistence first. The SSE
    // stream will close after ConversationRunner emits its terminal events;
    // aborting the browser request here would make finally() refresh stale
    // history before the cancelled turn has been saved.
    const fallback = controller ? setTimeout(() => controller.abort(), 10000) : null;
    try {
      const response = await fetch(API+"/chat/abort", {
        method:"POST", headers:{"Content-Type":"application/json"},
        body:JSON.stringify(mode === "chat"
          ? {chat_id:currentId, context_type:"chat", run_id:runId}
          : {session_id:currentId, context_type:"session", run_id:runId}),
      });
      const result = await response.json().catch(() => ({}));
      if (!response.ok || result.ok === false) controller?.abort();
    } catch(e) {
      controller?.abort();
    } finally {
      if (fallback) clearTimeout(fallback);
    }
  }, [currentId, currentKey, loading, streaming, pendingApproval, mode, streamAbortControllersRef]);

  /* ── Streaming send ────────────────────────────────────────────── */
  const send = async (text, skillName) => {
    if (!text || !text.trim()) return;
    if (hasPendingUploads(currentKeyRef.current)) { flash(tr("composer.uploadPending")); return; }
    const runMode = mode;
    const body = text.trim();
    const viewAtSubmit = currentKeyRef.current;
    const sourceDraftKey = viewAtSubmit || `${runMode}:new`;
    const submittedAttachmentIds = (draftsRef.current[sourceDraftKey]?.attachmentIds || []).slice();
    let runOwnerId = currentId;
    if (!runOwnerId && runMode === "chat") {
      if (creatingChatRef.current) return;
      creatingChatRef.current = true;
      try {
        const created = await ensureChat(body.slice(0, 48) || tr("conversation.newChat"));
        runOwnerId = created.chat_id;
      } catch (e) {
        flash(errorMessage(e,tr("conversation.startFailed")));
        return;
      } finally {
        creatingChatRef.current = false;
      }
    }
    if (!runOwnerId) { flash(tr("workspace.required")); return; }
    const runKey = ownerKey(runMode, runOwnerId);
    if (hasPendingUploads(runKey) || hasPendingUploads(viewAtSubmit)) { flash(tr("composer.uploadPending")); return; }
    // React state is updated asynchronously. Keep a synchronous owner gate as
    // well, otherwise two rapid clicks can both pass the runsByOwner check and
    // append duplicate optimistic messages before RunRegistry rejects one.
    if (runsByOwnerRef.current[runKey] || sendInFlightRef.current.has(runKey)) return;
    sendInFlightRef.current.add(runKey);
    try {
      while (true) {
        const writes = [modelWritesRef.current.get(runKey), permissionWritesRef.current.get(runKey)].filter(Boolean);
        if (!writes.length) break;
        await Promise.all(writes);
      }
    } catch {sendInFlightRef.current.delete(runKey); return;}
    if (hasPendingUploads(runKey)) {sendInFlightRef.current.delete(runKey); return;}
    const isViewingRun = () => currentKeyRef.current === runKey;
    unsavedOwnersRef.current.delete(runKey);
    dispatchOwnerMsg(runKey, {type:"add", msg:{type:"user", content:body}});
    dispatchOwnerMsg(runKey, {type:"add", msg:{type:"assistant", content:""}}); // placeholder for streaming
    // Clear the draft the user submitted, not whatever is in the box now: a
    // chat created during the await may have let them open another context and
    // start a different draft. The submitted text and ids are consumed, while
    // anything typed or uploaded after submit stays as the next draft.
    consumeDraft(draftsRef.current, runKey, body, submittedAttachmentIds);
    if (sourceDraftKey !== runKey) {
      consumeDraft(draftsRef.current, sourceDraftKey, body, submittedAttachmentIds);
    }
    flushDrafts();
    if (currentKeyRef.current === runKey || currentKeyRef.current === sourceDraftKey) {
      if ((taRef.current ? taRef.current.value : "") === body) setComposerValue("", {save:false});
      setStagedAttachments(items => items.filter(attachment => !submittedAttachmentIds.includes(attachment.attachment_id)));
    }
    const generation = ++nextRunGenerationRef.current;
    setOwnerRun(runKey, {generation, run_id:null, status:"streaming", mode:runMode, ownerId:runOwnerId, pendingApproval:null, startedAt:Date.now()});
    const controller = new AbortController();
    streamAbortControllersRef.current.set(runKey, controller);
    let queuedText = "";
    let frameId = 0;
    let lastFlushMs = 0;
    // Coalesce renders to at most one per STREAM_RENDER_INTERVAL_MS. Dispatch
    // stays RAF-batched; the interval additionally skips the actual render when
    // one just happened (e.g. a burst frame), deferring to the next frame. The
    // value (32ms) measured at ~73% fewer burst renders and ~73% lower parse
    // amplification — see prompts/markdown.md §16.
    const scheduleFlush = () => {
      if (frameId) return;
      frameId = requestAnimationFrame(() => {
        frameId = 0;
        if (!queuedText) return;
        const now = performance.now();
        if (now - lastFlushMs < STREAM_RENDER_INTERVAL_MS) {
          scheduleFlush(); // too soon: coalesce into the next frame
          return;
        }
        lastFlushMs = now;
        const textChunk = queuedText;
        queuedText = "";
        dispatchOwnerMsg(runKey, {type:"widen", text:textChunk});
      });
    };
    const flushTextNow = () => {
      // Terminal events (tool_call/done/finally) must not be throttled.
      if (frameId) { cancelAnimationFrame(frameId); frameId = 0; }
      if (!queuedText) return;
      const textChunk = queuedText;
      queuedText = "";
      dispatchOwnerMsg(runKey, {type:"widen", text:textChunk});
    };
    const queueText = (textChunk) => {
      queuedText += String(textChunk || "");
      scheduleFlush();
    };
    let terminalError = "";
    let serverPersistedError = false;
    let persistenceFailed = false;
    let lastActivity = null;
    let runEnded = false;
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
      if (!resp.ok) throw await responseError(resp);
      const reader = resp.body.getReader();
      for await (const ev of parseSSE(reader)) {
        if (ev.type === "run_activity") {
          flushTextNow();
          const run = {run_id:ev.run_id, started_at:ev.started_at, status:ev.status, duration_ms:ev.duration_ms};
          lastActivity = run;
          setOwnerRun(runKey, {run_id:ev.run_id, retrying:false});
          runEnded = ev.phase === "end";
          dispatchOwnerMsg(runKey, {type:ev.phase === "start" ? "run-start" : ev.phase === "response" ? "run-response" : "run-end", run});
        } else if (ev.type === "run_retry") {
          dispatchOwnerMsg(runKey, {type:"run-retry", run_id:ev.run_id});
        } else if (ev.type === "text") {
          setRunsByOwner(prev => {
            const run = prev[runKey];
            if (!run || run.status === "streaming") return prev;
            return {...prev, [runKey]: {...run, status:"streaming"}};
          });
          queueText(ev.text);
        } else if (ev.type === "tool_call") {
          flushTextNow();
          setRunsByOwner(prev => {
            const run = prev[runKey];
            if (!run || run.status === "tool") return prev;
            return {...prev, [runKey]: {...run, status:"tool"}};
          });
          dispatchOwnerMsg(runKey, {type:"add-tool", tool_call_id:ev.tool_call_id, tool_name:ev.tool_name, arguments:ev.arguments});
        } else if (ev.type === "tool_result") {
          flushTextNow();
          // The ask_user tool's answer (or expiry/abort) surfaces as its
          // tool_result; clear the pending question card for that call.
          setRunsByOwner(prev => {
            const run = prev[runKey];
            if (run && run.pendingAsk && run.pendingAsk.tool_call_id === ev.tool_call_id) {
              return {...prev, [runKey]: {...run, pendingAsk:null, status:"streaming"}};
            }
            return prev;
          });
          dispatchOwnerMsg(runKey, {type:"add-result", tool_call_id:ev.tool_call_id, tool_name:ev.tool_name, result:ev.result, is_error:ev.is_error});
        } else if (ev.type === "done") {
          flushTextNow();
          if(ev.ui_message){dispatchOwnerMsg(runKey,{type:"add-error",content:ev.full_text,ui_message:ev.ui_message});continue;}
          if (typeof ev.full_text === "string" && ev.full_text.trim()) dispatchOwnerMsg(runKey, {type:"finalize", text:ev.full_text});
        } else if (ev.type === "image") {
          dispatchOwnerMsg(runKey, {type:"add-image", attachment_id:ev.attachment_id, filename:ev.filename, mime_type:ev.mime_type});
          attachmentRevisionsRef.current[runKey] = (attachmentRevisionsRef.current[runKey] || 0) + 1;
          if (isViewingRun()) {
            setAttachments(a => [...a, {attachment_id:ev.attachment_id, filename:ev.filename, mime_type:ev.mime_type, size:0}]);
          }
        } else if (ev.type === "error") {
          terminalError = messageText(ev,tr("run.unknownError"));
          // The runner persists the failed turn (user message + error notice),
          // so the card below is backed by server history after the refresh.
          persistenceFailed = ["errors.historySave", "errors.historyConflict"].includes(ev.code);
          serverPersistedError = ev.persisted === true;
          if (persistenceFailed) unsavedOwnersRef.current.add(runKey);
          dispatchOwnerMsg(runKey, {type:"add-error", content:terminalError,ui_message:ev});
          if (!isViewingRun()) flash(tr("run.backgroundFailed",{mode:tr(`mode.${runMode}`)}));
        } else if (ev.type === "status") {
          const backendStatus = String(ev.status || "");
          const statusMap = {Thinking:"thinking", "Calling Tool":"tool", Idle:"finishing"};
          const nextStatus = statusMap[backendStatus];
          if (nextStatus) {
            setRunsByOwner(prev => {
              const run = prev[runKey];
              if (!run || run.status === nextStatus) return prev;
              return {...prev, [runKey]: {...run, status:nextStatus}};
            });
          }
        } else if (ev.type === "approval_required") {
          setOwnerRun(runKey, {
            generation, status:"approval",
            mode:runMode,
            ownerId:runOwnerId,
            pendingApproval:{approval_id: ev.approval_id, tool_name: ev.tool_name, arguments: ev.arguments, risk_hint: ev.risk_hint || "", risk_hint_ui:ev.risk_hint_ui, receivedAt:Date.now()},
          });
        } else if (ev.type === "ask_user") {
          setOwnerRun(runKey, {
            generation, status:"ask",
            mode:runMode,
            ownerId:runOwnerId,
            pendingAsk:{ask_id: ev.ask_id, tool_call_id: ev.tool_call_id, question: ev.question, options: ev.options || [], allow_chat: ev.allow_chat !== false},
          });
        } else if (ev.type === "approval_expired") {
          dropExpiredApproval(runKey, ev.approval_id, isViewingRun()
            ? tr("approval.expired",{time:formatRunDuration(ev.timeout_seconds*1000,currentLocale())})
            : "");
        }
      }
      flushTextNow();
      if (runMode === "chat") await loadChats();
      else await loadSessions();
    } catch(er) {
      if (er.name !== "AbortError") {
        terminalError = errorMessage(er,tr("run.connectionFailed"));
        dispatchOwnerMsg(runKey, {type:"add-error", content:terminalError});
        if (!isViewingRun()) flash(tr("run.backgroundFailed",{mode:tr(`mode.${runMode}`)}));
      }
    } finally {
      if (frameId) cancelAnimationFrame(frameId);
      flushTextNow();
      if (lastActivity && !runEnded) {
        dispatchOwnerMsg(runKey, {type:"run-end", run:{...lastActivity,
          status:terminalError ? "failed" : "cancelled",
          duration_ms:Math.max(0, Date.now() - Date.parse(lastActivity.started_at))}});
      }
      if (streamAbortControllersRef.current.get(runKey) === controller) {
        streamAbortControllersRef.current.delete(runKey);
      }
      sendInFlightRef.current.delete(runKey);
      if (runsByOwnerRef.current[runKey]?.generation === generation) clearOwnerRun(runKey);
      // Normalize the finished owner whether or not it is on screen. Its
      // optimistic stream buffer is not the canonical history, and a background
      // owner would otherwise keep it - command cards, upload rows and mid-run
      // attachments - until someone switched back.
      if (!persistenceFailed) await refreshMessages(runOwnerId, runMode);
      // History refresh intentionally replaces optimistic stream messages.
      // Runner-reported errors are persisted server-side now, so the refreshed
      // history already contains the error card; only reconnect-level failures
      // (nothing reached the runner) need the SSE diagnostic re-added, and only
      // if no newer run took this owner over in the meantime.
      if (terminalError && !serverPersistedError && !persistenceFailed && !runsByOwnerRef.current[runKey]) {
        dispatchOwnerMsg(runKey, {type:"add-error", content:terminalError});
      }
      if (isViewingRun()) {
        // Attachment chips are view state, so they only matter while watching.
        await loadAttachments(runOwnerId, runMode);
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

  const empty = messages.length===0 && !loading && !pendingCommand;
  const visibleUploads = uploads.filter(upload => upload.key === (currentKey || "chat:new"));
  const uploadPercent = visibleUploads.length ? visibleUploads.reduce((sum, upload) => sum + upload.percent, 0) / visibleUploads.length : 0;
  return (
    <>
      <aside className="sidebar">
        <div className="brand">
          <span className="brand-mark">
            <img className="brand-symbol" src="/static/openclaw.svg" alt="OpenClaw" />
            <span className="brand-copy"><strong>SJTUClaw</strong></span>
          </span>
        </div>
        <div className="side-top">
          <button className={"side-btn new-sess "+(mode==="chat"?"new-chat":"")} onClick={startContext}>
            <span aria-hidden="true"><Icon name="plus"/></span>
            <span>{mode === "chat" ? tr("nav.newChat") : tr("nav.newSession")}</span>
          </button>
          <button className="side-btn tasks" onClick={() => openTasks()} title={tr("nav.tasks")}>
            <span aria-hidden="true"><Icon name="tasks"/></span>
            <span>{tr("nav.tasks")}</span>
          </button>
        </div>
        <div className="drawer-label">{tr("nav.recents")}</div>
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
                {mode !== "chat" && wsName && <span className="session-ws"><Icon name="folder" size={13}/><span>{wsName}</span></span>}
              </div>
              {ownerRun && <span className={"run-badge "+runKind}>{runKind === "approval" ? tr("session.approval") : tr("session.running")}</span>}
              <button className="more-btn" onClick={(e)=>showCtx(ownerId,mode,e)}
                aria-label={tr("session.moreOptions", { title: item.title })} title={tr("common.moreOptions")}><Icon name="more" size={18}/></button>
            </div>
            );
          })}
        </div>
        <div className="side-footer">
          <button className="side-btn settings" onClick={() => setShowSettings(true)}>
            <span aria-hidden="true"><Icon name="settings"/></span>
            <span>{tr("nav.settings")}</span>
          </button>
        </div>
      </aside>

      {/* context menu */}
      {ctxMenu && (
        <div ref={menuRef} className="ctx-menu" role="menu" style={{left:ctxMenu.x+"px",top:ctxMenu.y+"px"}}>
          <button className="ctx-item" role="menuitem" onClick={()=>{
            const source = ctxMenu.mode === "chat" ? chats : sessions;
            setCtxMenu(null);
            setRenameTarget({item:source.find(x=>contextId(x,ctxMenu.mode)===ctxMenu.ownerId)||null, mode:ctxMenu.mode});
          }}>{tr("common.rename")}</button>
          <button className="ctx-item danger" role="menuitem" onClick={()=>{
            const source = ctxMenu.mode === "chat" ? chats : sessions;
            const item = source.find(x=>contextId(x,ctxMenu.mode)===ctxMenu.ownerId);
            setDeleteTarget({ownerId:ctxMenu.ownerId, mode:ctxMenu.mode, title:item?.title || ""});
            setCtxMenu(null);
          }}>{tr("common.delete")}</button>
        </div>
      )}
      {renameTarget && renameTarget.item && <RenameDialog item={renameTarget.item} mode={renameTarget.mode}
        onRename={(id,name)=>renameContext(id,name,renameTarget.mode)} onClose={()=>setRenameTarget(null)}/>}
      {deleteTarget && <DeleteContextDialog target={deleteTarget} onDelete={deleteContext} onClose={()=>setDeleteTarget(null)}/>}
      {showNewChat && <NewChatDialog onCreate={createChat} onClose={()=>{contextSwitchSeqRef.current += 1; setShowNewChat(false);}}/>}
      {showSettings && (
        <SettingsDialog onClose={()=>setShowSettings(false)} theme={theme} setTheme={setTheme} initialTab={settingsTab} onLocaleChange={changeLocale}
          accent={accent} setAccent={setAccent} flash={flash} notice={showNotice}/>
      )}
      {showWorkspace && <WorkspaceDialog
        onClose={()=>{contextSwitchSeqRef.current += 1; setShowWorkspace(false); }}
        createSession={createSession}/>}

      <main className="main" onDragEnter={onDragEnter} onDragOver={onDragOver} onDragLeave={onDragLeave} onDrop={onDrop} onPaste={onPaste}>
        <header className="topbar">
          <nav className="topbar-mode-switch" role="tablist" aria-label={tr("conversation.modeAria")}>
            <button role="tab" aria-selected={mode==="chat"} className={mode==="chat"?"active":""}
              onClick={()=>changeContextMode("chat")}>{tr("mode.chat")}</button>
            <button role="tab" aria-selected={mode==="session"} className={mode==="session"?"active":""}
              onClick={()=>changeContextMode("session")}>{tr("mode.session")}</button>
          </nav>
        </header>
        <div className="workspace-stage" ref={convRef}>
          <div className="conversation" key={currentKey || mode+":new"}>
            <div className={"drop-zone"+(dropActive?" active":"")}>{tr("dropzone.files")}</div>
            {!currentId && empty ? (mode === "chat" ? <ChatHero/> : <Hero onStart={startContext}/>) : empty ? null : (
              <>
                {renderedMessages.map((m,i,grouped) => {
                  const isLast = i===grouped.length-1;
                  const s = cursorActive && isLast && m.type==="assistant";
                  if (m.type === "run_group") return <RunGroup key={currentKey+":"+m.section_id} group={m} ownerId={currentId} ownerType={mode} onPreviewImage={setPreviewAtt} mathTick={mathTick}/>;
                  if (m.type === "tool_group") return <MemoizedToolGroup key={i} group={m}/>;
                  if (m.type === "image_group") return <MemoizedImageGroup key={i} group={m} ownerId={currentId} ownerType={mode} onPreviewImage={setPreviewAtt}/>;
                  return <MemoizedStep key={i} msg={m} streaming={s} ownerId={currentId} ownerType={mode} onPreviewImage={setPreviewAtt} mathTick={mathTick}/>;
                })}
                {cursorActive && (!renderedMessages.length || !["assistant", "run_group"].includes(renderedMessages[renderedMessages.length - 1].type)) && <StreamingCursor/>}
              </>
            )}
            {pendingCommand && <CommandProgress command={pendingCommand}/>}
          </div>
        </div>
        {(mode === "chat" || currentId) && <div className={"composer "+mode+"-composer"}>
          {cmd.open && cmd.items.length>0 && (
            <CommandPopup items={cmd.items} selected={cmd.selected} onSelect={pickCmd} popupRef={cmdPopupRef}/>
          )}
          {pendingApproval && (
          <div className="approval-banner" role="dialog" aria-label={tr("approval.dialog")}>
            <div className="ab-text">
              <div className="ab-head">
                <span className="ab-tool"><Icon name="tool" size={16}/> {pendingApproval.tool_name === "select_skill"
                  ? tr("approval.skill",{name:(pendingApproval.arguments||{}).skill_name || "?"})
                  : pendingApproval.tool_name}</span>
                {approvalCountdown > 0 &&
                  <span className="ab-countdown"><Icon name="tasks" size={13}/> {formatRunDuration(approvalCountdown*1000,currentLocale())}</span>}
              </div>
              <ApprovalDetails tool_name={pendingApproval.tool_name}
                arguments={pendingApproval.arguments} riskHint={pendingApproval.risk_hint_ui ? {ui:pendingApproval.risk_hint_ui} : pendingApproval.risk_hint}
                ownerType={mode} ownerId={currentId} attachments={attachments} />
            </div>
            {rejecting ? (
              <div className="ab-reject-form">
                <input className="ab-reason" placeholder={tr("approval.rejectWhy")} value={rejectDraft}
                  onChange={(e)=>setRejectDraft(e.target.value)}
                  onKeyDown={(e)=>{ if(e.key==="Enter"){e.preventDefault(); resolveApproval("reject", rejectDraft);} if(e.key==="Escape"){setRejecting(false); setRejectDraft("");} }}
                  autoFocus />
                <button className="ab-confirm-reject ui-button" onClick={()=>resolveApproval("reject", rejectDraft)}>{tr("common.confirm")}</button>
                <button className="ab-cancel ui-button" onClick={()=>{setRejecting(false); setRejectDraft("");}}>{tr("common.cancel")}</button>
              </div>
            ) : (
              <div className="ab-actions">
                {signatureFor(pendingApproval.tool_name, pendingApproval.arguments) &&
                  <button className="ab-always ui-button" onClick={alwaysAllow}
                          title={tr("approval.alwaysTitle",{tool:pendingApproval.tool_name})}>{tr("approval.always")}</button>}
                <button className="ab-approve ui-button" onClick={()=>resolveApproval("approve")}>{tr("approval.approve")}</button>
                <button className="ab-reject ui-button" onClick={()=>setRejecting(true)}>{tr("approval.reject")}</button>
              </div>
            )}
          </div>
          )}
          {pendingAsk && (
          <div className="ask-banner" role="dialog" aria-label={tr("interaction.dialog")}>
            <div className="ab-text">
              <div className="ab-head">
                <span className="ab-tool"><Icon name="help" size={16}/> {tr("interaction.needsInput")}</span>
              </div>
              <div className="ask-question">{pendingAsk.question}</div>
            </div>
            <div className="ask-actions">
              {(pendingAsk.options || []).map((opt, i) => (
                <button key={i} className="ask-option ui-button" onClick={()=>resolveAsk(opt)}>{opt}</button>
              ))}
              {pendingAsk.allow_chat && (
                <div className="ask-chat">
                  <input className="ask-input" placeholder={tr("interaction.placeholder")} value={askDraft}
                    onChange={(e)=>setAskDraft(e.target.value)}
                    onKeyDown={(e)=>{ if(e.key==="Enter"){e.preventDefault(); if(askDraft.trim()) resolveAsk(askDraft.trim());} }}
                    autoFocus />
                  <button className="ask-send ui-button" disabled={!askDraft.trim()}
                    onClick={()=>resolveAsk(askDraft.trim())}>{tr("common.send")}</button>
                </div>
              )}
            </div>
          </div>
          )}
          {uploadPercent>0 && <div className="upload-progress"><div className="upload-progress-fill" style={{transform:`scaleX(${uploadPercent/100})`}}></div></div>}
          <div className="composer-row">
            {stagedAttachments.length > 0 && (
              <div className="composer-attachments" aria-label={tr("composer.attachments")}>
                {stagedAttachments.map(attachment => (
                  <div className="composer-attachment" key={attachment.attachment_id}>
                    <button className="composer-attachment-open" type="button"
                      onClick={()=>isNativePreview(attachment) && setPreviewAtt(attachment)}
                      disabled={!isNativePreview(attachment)}
                      title={isNativePreview(attachment) ? tr("preview.attachment") : attachment.filename}>
                      <Icon name="files" size={15}/>
                      <span>{attachment.filename}</span>
                    </button>
                    <button className="composer-attachment-remove" type="button"
                      onClick={()=>removeStagedAttachment(attachment)}
                      title={tr("composer.removeAttachment")} aria-label={tr("composer.removeFile", {name: attachment.filename})}>
                      <Icon name="close" size={14}/>
                    </button>
                  </div>
                ))}
              </div>
            )}
            <textarea ref={taRef} defaultValue=""
                      aria-label={mode === "chat" ? tr("composer.ariaChat") : tr("composer.ariaSession")}
                      onChange={e => {
                        composerRevisionRef.current += 1;
                        setHasText(e.target.value.trim().length > 0);
                        setDraftText(draftsRef.current, activeDraftKey(), e.target.value);
                        persistDraftsSoon();
                        const inputType = e.nativeEvent?.inputType || "";
                        scheduleComposerResize(e.currentTarget, {allowShrink:inputType.startsWith("delete")});
                        scheduleComplete(e.target.value);
                      }}
                      onKeyDown={onKey}
                      onCompositionStart={() => {
                        composingRef.current = true;
                        // Keep the current composition line reachable while
                        // resize is paused. Qt WebEngine otherwise clips a
                        // wrapped candidate at Chat's compact height.
                        taRef.current?.classList.add("is-composing");
                        if (composerResizeFrameRef.current) cancelAnimationFrame(composerResizeFrameRef.current);
                        composerResizeFrameRef.current = 0;
                        composerResizeRequestRef.current = null;
                      }}
                      onCompositionEnd={e => {
                        const textarea = e.currentTarget;
                        composingRef.current = false;
                        // One size measurement after the candidate is committed is
                        // enough; doing it for every intermediate candidate flashes.
                        scheduleComposerResize(textarea, {forceMeasure:true});
                        // Leave the temporary overflow policy in place until the
                        // queued measurement has run, avoiding a one-frame clip.
                        requestAnimationFrame(() => textarea.classList.remove("is-composing"));
                      }}
                      placeholder={mode === "chat" ? tr("composer.placeholder") : ""}
                      rows={1}/>
            <div className="composer-actions">
              <div className="composer-leading">
              <label className="attach-btn" title={tr("composer.attach")}>
                <span><Icon name="paperclip"/></span>
                <input type="file" onChange={onFileInput}/>
              </label>
              {previewableAttachments.length > 0 && (
                <button className={"files-btn"+(previewAtt?" active":"")} type="button"
                  onClick={()=>setPreviewAtt(previewAtt ? null : previewableAttachments[previewableAttachments.length-1])}
                  title={previewAtt ? tr("composer.closePreview") : tr("composer.previewFiles")}>
                  <span className="files-btn-mark"><Icon name="files" size={16}/></span>
                  <small>{previewableAttachments.length}</small>
                </button>
              )}
              {currentId && <PermissionPicker value={permMode} onChange={changeMode}/>}
              </div>
              <div className="composer-trailing">
                <ModelPicker catalog={modelCatalog} selection={modelSelection}
                  onChange={changeModelSelection}
                  disabled={!modelCatalog||loading||streaming||!!pendingApproval||!!pendingAsk||!!pendingCommand}/>
                <button className={"send-btn"+(loading||streaming||pendingApproval||pendingAsk?" running":"")}
                    onClick={loading||streaming||pendingApproval||pendingAsk ? abortChat : submitInput}
                    disabled={!!pendingCommand || ((loading||streaming||!!pendingApproval||!!pendingAsk) ? false : (!hasText||!modelReady||visibleUploads.length>0))}
                    title={loading||streaming?tr("composer.abort"):(pendingApproval||pendingAsk)?tr("composer.abortPending"):tr("composer.send")}>
                  {loading||streaming||pendingApproval||pendingAsk ? <Icon name="stop" size={16}/> : <Icon name="send" size={18}/>}
                </button>
              </div>
            </div>
          </div>
        </div>}
      </main>
      {toast && <div className="toast" role="alert">{toast}</div>}
      {notice && <div className="toast toast-ok" role="status" aria-live="polite">{notice}</div>}
      {previewAtt && <AttachmentPreviewPanel att={previewAtt} attachments={attachments}
        ownerId={currentId} ownerType={mode} onSelect={setPreviewAtt} onClose={()=>setPreviewAtt(null)}/>}
      {showTasks && (
        <div className="hist-overlay" onClick={()=>setShowTasks(false)}>
          <div className="hist-panel tasks-panel" role="dialog" aria-modal="true"
            aria-labelledby="tasks-dialog-title" onClick={e=>e.stopPropagation()}>
            <div className="hist-head">
              <span id="tasks-dialog-title">{tr("tasks.dialogTitle")}</span>
              <button className="hist-refresh ui-icon-button" onClick={() => openTasks()} title={tr("common.refresh")} aria-label={tr("tasks.refresh")}><Icon name="refresh" size={18}/></button>
              <button className="hist-close ui-icon-button" onClick={()=>setShowTasks(false)} aria-label={tr("tasks.close")}><Icon name="close" size={18}/></button>
            </div>
            <div className="hist-list">
              {/* Create form */}
              <div className="task-create">
                <fieldset className="task-create-inner settings-edit-fields" disabled={creatingTask}>
                  <div className="task-create-top">
                    <div className="task-toggle" role="tablist" aria-label={tr("tasks.kind")}>
                      <button type="button" role="tab" aria-selected={taskDraft.kind==="once"}
                        className={taskDraft.kind==="once"?"active":""}
                        onClick={()=>setTaskDraft(d=>({...d, kind:"once"}))}>{tr("tasks.once")}</button>
                      <button type="button" role="tab" aria-selected={taskDraft.kind==="recurring"}
                        className={taskDraft.kind==="recurring"?"active":""}
                        onClick={()=>setTaskDraft(d=>({...d, kind:"recurring"}))}>{tr("tasks.recurring")}</button>
                    </div>
                  </div>
                  <div className="task-fields">
                    <label className="task-field wide">
                      <span>{tr("tasks.name")}</span>
                      <input className="task-input" placeholder={tr("tasks.namePlaceholder")} value={taskDraft.name}
                        onChange={e=>setTaskDraft(d=>({...d, name:e.target.value}))} />
                    </label>
                    <label className="task-field wide">
                      <span>{tr("tasks.prompt")}</span>
                      <input className="task-input" value={taskDraft.prompt}
                        onChange={e=>setTaskDraft(d=>({...d, prompt:e.target.value}))} />
                    </label>
                  </div>
                  {taskDraft.kind === "once" ? (
                    <div className="task-once">
                      <div className="task-grid two">
                        <label className="task-field">
                          <span>{tr("tasks.date")}</span>
                          <input className="task-input" type="date" value={taskDraft.once_date}
                            onChange={e=>setTaskDraft(d=>({...d, once_date:e.target.value}))} />
                        </label>
                        <label className="task-field">
                          <span>{tr("tasks.time")}</span>
                          <input className="task-input" type="time" value={taskDraft.once_time}
                            onChange={e=>setTaskDraft(d=>({...d, once_time:e.target.value}))} />
                        </label>
                      </div>
                      <div className="task-quick">
                        {[
                          ["hour", tr("tasks.inHour")],
                          ["today", tr("tasks.laterToday")],
                          ["tonight", tr("tasks.tonight")],
                          ["tomorrow", tr("tasks.tomorrow")],
                        ].map(([preset, label]) => (
                          <button type="button" key={preset} onClick={()=>setTaskDraft(d=>({...d, ...presetOnceTime(preset)}))}>{label}</button>
                        ))}
                      </div>
                    </div>
                  ) : (
                    <div className="task-recurring">
                      <div className="task-grid two">
                        <label className="task-field">
                          <span>{tr("tasks.repeat")}</span>
                          <select className="task-kind" value={taskDraft.repeat_mode}
                            onChange={e=>setTaskDraft(d=>({...d, repeat_mode:e.target.value}))}>
                            <option value="minutes">{tr("tasks.minutes")}</option>
                            <option value="hours">{tr("tasks.hours")}</option>
                            <option value="daily">{tr("tasks.daily")}</option>
                            <option value="weekdays">{tr("tasks.weekdays")}</option>
                            <option value="weekly">{tr("tasks.weekly")}</option>
                            <option value="monthly">{tr("tasks.monthly")}</option>
                            <option value="advanced">{tr("tasks.advanced")}</option>
                          </select>
                        </label>
                        {(taskDraft.repeat_mode === "minutes" || taskDraft.repeat_mode === "hours") && (
                          <label className="task-field">
                            <span>{tr("tasks.every")}</span>
                            <input className="task-input" type="number" min="1"
                              max={taskDraft.repeat_mode === "minutes" ? "59" : "23"}
                              value={taskDraft.interval}
                              onChange={e=>setTaskDraft(d=>({...d, interval:e.target.value}))} />
                          </label>
                        )}
                        {(taskDraft.repeat_mode === "daily" || taskDraft.repeat_mode === "weekdays") && (
                          <label className="task-field">
                            <span>{tr("tasks.at")}</span>
                            <input className="task-input" type="time" value={taskDraft.daily_time}
                              onChange={e=>setTaskDraft(d=>({...d, daily_time:e.target.value}))} />
                          </label>
                        )}
                        {taskDraft.repeat_mode === "monthly" && (
                          <>
                            <label className="task-field">
                              <span>{tr("tasks.day")}</span>
                              <input className="task-input" type="number" min="1" max="31" value={taskDraft.monthly_day}
                                onChange={e=>setTaskDraft(d=>({...d, monthly_day:e.target.value}))} />
                            </label>
                            <label className="task-field">
                              <span>{tr("tasks.at")}</span>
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
                            <span>{tr("tasks.at")}</span>
                            <input className="task-input" type="time" value={taskDraft.weekly_time}
                              onChange={e=>setTaskDraft(d=>({...d, weekly_time:e.target.value}))} />
                          </label>
                        </>
                      )}
                    </div>
                  )}
                  {schedulePreview.text && <div className={"task-preview"+(schedulePreview.error?" error":"")+(schedulePreview.muted?" muted":"")}>
                    <span className="task-preview-dot"></span>
                    <span>{schedulePreview.text}</span>
                  </div>}
                  <button className="task-create-btn ui-button" onClick={createTask}
                          disabled={!currentId || creatingTask}>
                    <span>{tr(creatingTask ? "common.creating" : "tasks.add")}</span>
                    <Icon name="plus" size={16}/>
                  </button>
                </fieldset>
              </div>
              {/* Task list */}
              {tasks.length === 0 && <div className="hist-empty">{tr("tasks.empty")}</div>}
              {tasks.map(t => (
                <div className={"hist-row st-"+(t.status||"waiting")} key={t.task_id}>
                  <div className="hist-row-top">
                    <span className="hist-tool">{t.name}</span>
                    <span className={"hist-status st-"+(t.status||"waiting")}>{taskStatusLabel(t.status)}</span>
                  </div>
                  <div className="hist-meta">
                    {describeTaskSchedule(t)}
                    {t.next_run_at && " · "+tr("tasks.next",{time:fmtTaskTime(t.next_run_at)})}
                  </div>
                  <div className="hist-meta">{t.prompt}</div>
                  <div className="task-actions">
                    <button className="task-mini ui-button ui-compact" onClick={()=>triggerTaskNow(t.task_id)}>{tr("tasks.runNow")}</button>
                    <button className="task-mini ui-button ui-compact" onClick={()=>toggleTaskRuns(t.task_id)}>{taskRuns[t.task_id] ? tr("tasks.hideRuns") : tr("tasks.runs")}</button>
                    <button className="task-mini danger ui-button ui-compact" onClick={()=>cancelTask(t.task_id)}>{tr("common.cancel")}</button>
                  </div>
                  {taskRuns[t.task_id] && (
                    <div className="task-runs">
                      {taskRuns[t.task_id].length === 0 && <div className="hist-meta">{tr("tasks.noRuns")}</div>}
                      {taskRuns[t.task_id].slice().reverse().map(r => (
                        <div className="task-run" key={r.run_id}>
                          <span className={"hist-status st-"+(r.status||"")} style={{display:"inline-block"}}>{taskStatusLabel(r.status)}</span>
                          <span className="hist-meta"> {fmtTime(r.started_at)}</span>
                          {r.reply && <div className="hist-reason">{messageText(r.reply_ui,String(r.reply).slice(0,200))}</div>}
                          {r.error && <div className="hist-reason" style={{color:"var(--ember)"}}>{messageText(r.error_ui,r.error)}</div>}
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
