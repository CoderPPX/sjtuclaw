// Per-owner composer drafts. Attachment bytes stay in the server store; only
// text and attachment ids are persisted, and only ids that still exist are
// restored into the composer.

export const DRAFT_STORAGE_KEY = "sjtuclaw.composerDrafts.v1";
const MAX_DRAFTS = 200;
const MAX_TEXT_CHARS = 200000;

export function draftKey(mode, id) {
  return id ? `${mode}:${id}` : `${mode}:new`;
}

export function isDraftEmpty(draft) {
  return !draft || (!String(draft.text || "").trim() && !(draft.attachmentIds || []).length);
}

function normalizeAttachmentIds(value) {
  if (!Array.isArray(value)) return [];
  return [...new Set(value.filter(id => typeof id === "string" && id))];
}

function normalizeDraft(value) {
  if (!value || typeof value !== "object") return null;
  const text = typeof value.text === "string" ? value.text : "";
  const attachmentIds = normalizeAttachmentIds(value.attachmentIds);
  if (!text.trim() && !attachmentIds.length) return null;
  return {
    text,
    attachmentIds,
    attachments: [],
    updatedAt: Number(value.updatedAt) || 0,
  };
}

export function loadDrafts(storage = globalThis.localStorage) {
  try {
    const raw = storage ? storage.getItem(DRAFT_STORAGE_KEY) : null;
    if (!raw) return {};
    const parsed = JSON.parse(raw);
    if (!parsed || parsed.version !== 1 || !parsed.drafts || typeof parsed.drafts !== "object") return {};
    const drafts = {};
    for (const [key, value] of Object.entries(parsed.drafts)) {
      if (!key) continue;
      const draft = normalizeDraft(value);
      if (draft) drafts[key] = draft;
    }
    return drafts;
  } catch (e) {
    return {};
  }
}

function capDrafts(drafts) {
  const entries = Object.entries(drafts).sort((a, b) => (b[1].updatedAt || 0) - (a[1].updatedAt || 0));
  let textBudget = MAX_TEXT_CHARS;
  const kept = [];
  for (const [key, draft] of entries) {
    if (kept.length >= MAX_DRAFTS) break;
    if (!draft || isDraftEmpty(draft)) continue;
    const text = String(draft.text || "");
    if (text.length > textBudget) continue;
    textBudget -= text.length;
    kept.push([key, {text, attachmentIds: normalizeAttachmentIds(draft.attachmentIds), updatedAt: draft.updatedAt || 0}]);
  }
  return Object.fromEntries(kept);
}

export function saveDrafts(drafts, storage = globalThis.localStorage) {
  try {
    if (!storage) return;
    const payload = {version: 1, drafts: capDrafts(drafts)};
    storage.setItem(DRAFT_STORAGE_KEY, JSON.stringify(payload));
  } catch (e) {
    // Storage can be unavailable or full; the in-memory drafts still work.
  }
}

function ensureDraft(drafts, key) {
  if (!drafts[key]) drafts[key] = {text: "", attachmentIds: [], attachments: [], updatedAt: 0};
  return drafts[key];
}

function cleanupDraft(drafts, key, draft) {
  draft.attachmentIds = normalizeAttachmentIds(draft.attachmentIds);
  const ids = new Set(draft.attachmentIds);
  draft.attachments = (draft.attachments || []).filter(att => att && ids.has(att.attachment_id));
  if (isDraftEmpty(draft)) delete drafts[key];
}

export function setDraftText(drafts, key, text) {
  if (!key) return null;
  const value = String(text || "");
  const draft = drafts[key];
  if (!value.trim() && !(draft && draft.attachmentIds.length)) {
    delete drafts[key];
    return null;
  }
  const target = ensureDraft(drafts, key);
  target.text = value;
  target.updatedAt = Date.now();
  return target;
}

export function addDraftAttachment(drafts, key, attachment) {
  if (!key || !attachment || typeof attachment.attachment_id !== "string" || !attachment.attachment_id) return null;
  const draft = ensureDraft(drafts, key);
  draft.attachmentIds = [...new Set([...draft.attachmentIds, attachment.attachment_id])];
  draft.attachments = [...(draft.attachments || []).filter(att => att.attachment_id !== attachment.attachment_id), attachment];
  draft.updatedAt = Date.now();
  return draft;
}

export function removeDraftAttachment(drafts, key, attachmentId) {
  const draft = drafts[key];
  if (!draft || !attachmentId) return;
  draft.attachmentIds = draft.attachmentIds.filter(id => id !== attachmentId);
  draft.attachments = (draft.attachments || []).filter(att => att.attachment_id !== attachmentId);
  draft.updatedAt = Date.now();
  cleanupDraft(drafts, key, draft);
}

export function consumeDraft(drafts, key, text, attachmentIds) {
  const draft = drafts[key];
  if (!draft) return;
  if (draft.text === String(text || "")) draft.text = "";
  const consumed = new Set(normalizeAttachmentIds(attachmentIds));
  draft.attachmentIds = draft.attachmentIds.filter(id => !consumed.has(id));
  draft.attachments = (draft.attachments || []).filter(att => !consumed.has(att.attachment_id));
  draft.updatedAt = Date.now();
  cleanupDraft(drafts, key, draft);
}

export function migrateDraft(drafts, from, to) {
  if (!from || !to || from === to) return;
  const source = drafts[from];
  if (!source) return;
  const target = ensureDraft(drafts, to);
  if (source.text) target.text = source.text;
  target.attachmentIds = [...new Set([...target.attachmentIds, ...source.attachmentIds])];
  const attachments = new Map((target.attachments || []).map(att => [att.attachment_id, att]));
  for (const att of source.attachments || []) attachments.set(att.attachment_id, att);
  target.attachments = target.attachmentIds.map(id => attachments.get(id)).filter(Boolean);
  target.updatedAt = Math.max(target.updatedAt || 0, source.updatedAt || 0, Date.now());
  delete drafts[from];
}

export function removeDraftKey(drafts, key) {
  delete drafts[key];
}

export function reconcileDraft(drafts, key, available) {
  const draft = drafts[key];
  if (!draft) return [];
  const byId = new Map((available || []).map(att => [att.attachment_id, att]));
  const attachments = draft.attachmentIds.map(id => byId.get(id)).filter(Boolean);
  draft.attachmentIds = attachments.map(att => att.attachment_id);
  draft.attachments = attachments;
  draft.updatedAt = Date.now();
  cleanupDraft(drafts, key, draft);
  return attachments;
}
