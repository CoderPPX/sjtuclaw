import {currentLocale, intlLocale, t as tr} from "./i18n.js";
// Pure context, attachment and task-formatting helpers shared by the Web UI.
// Keeping these functions side-effect free makes context switching and task
// forms easier to test without mounting the application.

export function fmtSize(n) {
  const value = Number(n) || 0;
  if (value < 1024) return value + " B";
  if (value < 1048576) return (value / 1024).toFixed(1) + " KB";
  return (value / 1048576).toFixed(1) + " MB";
}

export function short(id) { return id ? String(id).slice(0, 8) : ""; }

export function contextId(item, mode) {
  return item ? (mode === "chat" ? item.chat_id : item.session_id) : "";
}

export function ownerKey(mode, id) { return id ? `${mode}:${id}` : ""; }

// Rules remain globs; GUI-generated "exact" rules quote every metacharacter.
export function literalGlob(value) {
  const escapes = {"*":"[*]", "?":"[?]", "[":"[[]", "]":"[]]"};
  return Array.from(String(value), ch => escapes[ch] || ch).join("");
}

/**
 * Return only a context the user explicitly selected in this browser session.
 * An empty mode must stay on its landing page; callers must not substitute the
 * most recently updated persisted Chat/Session.
 */
export function selectedContextForMode(currentByMode, mode) {
  if (mode !== "chat" && mode !== "session") return "";
  const value = currentByMode && currentByMode[mode];
  return typeof value === "string" ? value : "";
}

export function ownerQuery(mode, id) {
  return (mode === "chat" ? "chat_id=" : "session_id=") + encodeURIComponent(id || "");
}

/**
 * The selection after an owner is deleted.
 *
 * A DELETE takes a round trip, and the user may have opened another context in
 * the meantime; only the mode that still points at the deleted owner gives it
 * up. Returns the same object when nothing should change.
 */
export function selectionAfterDelete(currentByMode, mode, ownerId) {
  if (!currentByMode || currentByMode[mode] !== ownerId) return currentByMode;
  return { ...currentByMode, [mode]: "" };
}

export function approvalImageIds(args) {
  // Model-supplied attachment_ids for image-carrying tool approvals
  // (reply_shuiyuan). Normalize defensively: the args come from the model.
  const raw = args && Array.isArray(args.attachment_ids) ? args.attachment_ids : [];
  return raw.map(value => String(value || "").trim()).filter(Boolean).slice(0, 4);
}

export function isNativePreview(att) {
  if (!att) return false;
  const mime = (att.mime_type || "").toLowerCase();
  const name = (att.filename || "").toLowerCase();
  return isRasterAttachment(att) || mime === "application/pdf" || name.endsWith(".pdf") || isTextAttachment(att);
}

export function isRasterAttachment(att) {
  return /^image\/(?:png|jpeg|gif|webp)$/i.test(att?.mime_type || "");
}

export function isTextAttachment(att) {
  const mime = (att?.mime_type || "").toLowerCase();
  return mime.startsWith("text/") || /^application\/(?:json|xml|javascript|x-javascript|yaml|x-yaml)$/.test(mime) || /\+(?:json|xml)$/.test(mime)
    || /\.(txt|md|markdown|csv|tsv|json|xml|svg|html?|css|js|jsx|mjs|ts|tsx|py|sh|bash|sql|c|cpp|h|hpp|yaml|yml|toml|ini|log)$/i.test(att?.filename || "");
}

export function fmtTime(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    return d.toLocaleString(intlLocale(), {
      month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit",
    });
  } catch (e) { return iso; }
}

export function fmtTaskTime(iso) {
  if (!iso) return "";
  try {
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return iso;
    return d.toLocaleString(intlLocale(), { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" });
  } catch (e) { return iso; }
}

export const WEEKDAYS = ["mon","tue","wed","thu","fri","sat","sun"].map((value,index)=>({
  value,
  get short(){return new Intl.DateTimeFormat(intlLocale(),{weekday:"short",timeZone:"UTC"}).format(new Date(Date.UTC(2024,0,index+1)));},
  get long(){return new Intl.DateTimeFormat(intlLocale(),{weekday:"long",timeZone:"UTC"}).format(new Date(Date.UTC(2024,0,index+1)));},
}));

export function pad2(n) { return String(n).padStart(2, "0"); }

export function localDateInputValue(d) {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

export function localTimeInputValue(d) {
  return `${pad2(d.getHours())}:${pad2(d.getMinutes())}`;
}

export function isoWithLocalOffset(d) {
  const offset = -d.getTimezoneOffset();
  const sign = offset >= 0 ? "+" : "-";
  const abs = Math.abs(offset);
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}T${pad2(d.getHours())}:${pad2(d.getMinutes())}:00${sign}${pad2(Math.floor(abs / 60))}:${pad2(abs % 60)}`;
}

export function localDateTimeToIso(date, time) {
  const value = new Date(`${date}T${time || "00:00"}:00`);
  if (Number.isNaN(value.getTime())) return { error: tr("tasks.schedule.validTime") };
  if (value.getTime() <= Date.now()) return { error: tr("tasks.schedule.future") };
  return { iso: isoWithLocalOffset(value) };
}

// Duration is stored as milliseconds; display at most two adjacent units.
export function formatRunDuration(milliseconds, locale = currentLocale()) {
  const seconds = Math.max(0, Math.floor((Number(milliseconds) || 0) / 1000));
  const chinese = locale.startsWith("zh");
  if (seconds < 1) return chinese ? "<1秒" : "<1s";
  const units = chinese ? [[86400,"天"],[3600,"小时"],[60,"分"],[1,"秒"]]
    : [[86400,"d"],[3600,"h"],[60,"min"],[1,"s"]];
  if (locale === "zh_TW") units[1][1] = "小時";
  const start = units.findIndex(([size]) => seconds >= size);
  return units.slice(start, start + 2).map(([size, suffix], i) => {
    const value = i === 0 ? Math.floor(seconds / size) : Math.floor((seconds % units[start][0]) / size);
    return value ? `${value}${suffix}` : "";
  }).filter(Boolean).join(chinese ? "" : " ");
}
