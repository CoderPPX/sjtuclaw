// UI strings. The catalogs are the same JSON files Python reads at runtime
// (app/i18n/locales), so the Web GUI and the Qt shell cannot drift apart.
//
// Changing language persists the preference and reloads the page: the desktop
// shell rebuilds native tray menus, and a half-re-rendered app is worse than a
// brief reload.
import en from "../../i18n/locales/en.json" with { type: "json" };
import zhCN from "../../i18n/locales/zh_CN.json" with { type: "json" };
import zhTW from "../../i18n/locales/zh_TW.json" with { type: "json" };

export const LOCALES = ["en", "zh_CN", "zh_TW"];
export const DEFAULT_LOCALE = "en";
export const BASE_LOCALE = "en";

export const LOCALE_LABELS = {
  en: "English",
  zh_CN: "简体中文",
  zh_TW: "繁體中文",
};

const HTML_LANG = { en: "en", zh_CN: "zh-Hans", zh_TW: "zh-Hant" };
const CATALOGS = { en, zh_CN: zhCN, zh_TW: zhTW };

let current = DEFAULT_LOCALE;

export function normalizeLocale(value) {
  if (typeof value === "string") {
    const candidate = value.trim().replace(/-/g, "_");
    if (LOCALES.includes(candidate)) return candidate;
    const lowered = candidate.toLowerCase();
    if (lowered.startsWith("zh")) {
      return /tw|hk|hant/.test(lowered) ? "zh_TW" : "zh_CN";
    }
    if (lowered.startsWith("en")) return "en";
  }
  return DEFAULT_LOCALE;
}

export function currentLocale() {
  return current;
}

export function setLocale(value) {
  current = normalizeLocale(value);
  if (typeof document !== "undefined") {
    document.documentElement.lang = HTML_LANG[current];
  }
  return current;
}

export function t(key, params) {
  const text = CATALOGS[current]?.[key] ?? CATALOGS[BASE_LOCALE]?.[key];
  // An unknown key surfaces as the key itself: visible and greppable.
  if (text === undefined) return key;
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (match, name) =>
    Object.prototype.hasOwnProperty.call(params, name) ? String(params[name]) : match);
}

/**
 * Translate a key that is only sometimes defined, e.g. one composed from a
 * config-supplied id. Falls back to ``label`` instead of printing the key.
 */
export function tOr(key, label) {
  const text = t(key);
  return text === key ? label : text;
}

export function intlLocale() {
  return {en:"en", zh_CN:"zh-CN", zh_TW:"zh-TW"}[current];
}

// Only explicit descriptors are translated. Strings supplied by users/models
// remain data, even when they happen to match a catalog key or an English label.
export function messageText(message, fallback = "") {
  if (!message || typeof message !== "object") return fallback;
  const reason = [message.message, message.detail].find(value => typeof value === "string" && value.trim()) || fallback;
  if (typeof message.code !== "string") return reason;
  // Generic failure codes must not replace the actual cause, including older history.
  if (["errors.agentFailed", "errors.requestFailed", "run.unknownError"].includes(message.code)) return reason;
  const params = Object.fromEntries(Object.entries(message.params || {}).map(([key, value]) =>
    [key, value && typeof value === "object" && typeof value.code === "string" ? messageText(value) : value]));
  const text = t(message.code, params);
  return text === message.code ? reason : text;
}
