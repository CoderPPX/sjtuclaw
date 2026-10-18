import {t as tr} from "./i18n.js";
export const EFFORT_LEVELS = Object.freeze(["low", "medium", "high", "xhigh"]);
export const DEFAULT_EFFORT = "medium";

export function modelEntries(catalog) {
  const entries = [];
  for (const [providerId, provider] of Object.entries(catalog?.providers || {})) {
    for (const [modelName, model] of Object.entries(provider.models || {})) {
      entries.push({providerId, modelName, provider, model});
    }
  }
  return entries;
}

export function findModel(catalog, selection) {
  if (!catalog || !selection) return null;
  const provider = catalog.providers?.[selection.provider_id];
  const model = provider?.models?.[selection.model_name];
  return provider && model ? {provider, model} : null;
}

export function effectiveSelection(catalog, selection) {
  const value = selection || catalog?.default;
  return value ? {...value, effort:value.effort || DEFAULT_EFFORT} : null;
}

export function modelLabel(catalog, selection) {
  return findModel(catalog, selection) ? selection.model_name : tr("models.unavailable");
}

export function selectionForModel(entry, effort = DEFAULT_EFFORT) {
  return {
    provider_id: entry.providerId,
    model_name: entry.modelName,
    effort: EFFORT_LEVELS.includes(effort) ? effort : DEFAULT_EFFORT,
  };
}

export function validateCatalogDraft(catalog) {
  if (!catalog || catalog.version !== 3) return tr("validation.catalogVersion");
  const providers = catalog.providers || {};
  if (!Object.keys(providers).length) return tr("validation.providerRequired");
  for (const [providerId, provider] of Object.entries(providers)) {
    if (!providerId.trim()) return tr("validation.providerId");
    if (!String(provider.name || "").trim()) return tr("validation.providerName",{provider:providerId});
    if (!String(provider.base_url || "").trim()) return tr("validation.providerUrl",{provider:providerId});
    const models = provider.models || {};
    if (!Object.keys(models).length) return tr("validation.modelsRequired",{provider:providerId});
    for (const [modelName, model] of Object.entries(models)) {
      if (!modelName.trim()) return tr("validation.modelName",{provider:providerId});
      const outputTokens = parseContextSize(model.max_tokens ?? 50000);
      if (!outputTokens) return tr("validation.outputTokens",{model:`${providerId}/${modelName}`});
      const size = parseContextSize(model.context_size ?? 1000000);
      const threshold = parseContextSize(model.compaction_threshold ?? Math.floor(size * .9));
      if (!size || !threshold || threshold >= size) return tr("validation.context",{model:`${providerId}/${modelName}`});
      if (outputTokens + Math.min(2048, Math.max(1, Math.floor(size/100))) >= size) return tr("validation.inputReserve",{model:`${providerId}/${modelName}`});
      const reasoning = model.reasoning || {};
      if (reasoning.wire_format === "anthropic_thinking") {
        const missing = EFFORT_LEVELS.find(effort => !(Number(reasoning.budgets?.[effort]) > 0));
        if (missing) return tr("validation.budget",{model:`${providerId}/${modelName}`,effort:tr(`models.effort.${missing}`)});
      }
    }
  }
  return findModel(catalog, catalog.default)
    ? ""
    : tr("validation.defaultModel");
}

export function parseContextSize(value) {
  if (typeof value !== "number" && typeof value !== "string") return NaN;
  const text = String(value);
  if (text.length > 256) return NaN;
  const match = text.match(/^\s*(\d+)(?:\.(\d+))?\s*([kKmM]?)\s*$/);
  if (!match) return NaN;
  const decimals = match[2] || "";
  const numerator = BigInt(match[1] + decimals) * ({"":1n,k:1000n,m:1000000n}[match[3].toLowerCase()]);
  const denominator = 10n ** BigInt(decimals.length);
  if (numerator % denominator) return NaN;
  const n = numerator / denominator;
  return n > 0n && n <= 1000000n ? Number(n) : NaN;
}

export function formatContextSize(value) {
  if (typeof value !== "number") return value;
  return value >= 1000000 ? `${value / 1000000}M` : value >= 1000 ? `${value / 1000}K` : String(value);
}
