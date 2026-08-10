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
  return findModel(catalog, selection) ? selection.model_name : "Unavailable model";
}

export function selectionForModel(entry, effort = DEFAULT_EFFORT) {
  return {
    provider_id: entry.providerId,
    model_name: entry.modelName,
    effort: EFFORT_LEVELS.includes(effort) ? effort : DEFAULT_EFFORT,
  };
}

export function validateCatalogDraft(catalog) {
  if (!catalog || catalog.version !== 3) return "Catalog version must be 3.";
  const providers = catalog.providers || {};
  if (!Object.keys(providers).length) return "Add at least one provider.";
  for (const [providerId, provider] of Object.entries(providers)) {
    if (!providerId.trim()) return "Provider IDs cannot be empty.";
    if (!String(provider.name || "").trim()) return `Provider ${providerId} needs a name.`;
    if (!String(provider.base_url || "").trim()) return `Provider ${providerId} needs a base URL.`;
    const models = provider.models || {};
    if (!Object.keys(models).length) return `Provider ${providerId} needs at least one model.`;
    for (const [modelName, model] of Object.entries(models)) {
      if (!modelName.trim()) return `Models in ${providerId} need a name.`;
      if (!Number.isInteger(model.max_tokens) || model.max_tokens < 1) return `${providerId}/${modelName} needs a positive max token count.`;
      const reasoning = model.reasoning || {};
      if (reasoning.wire_format === "anthropic_thinking") {
        const missing = EFFORT_LEVELS.find(effort => !(Number(reasoning.budgets?.[effort]) > 0));
        if (missing) return `${providerId}/${modelName} needs a token budget for ${missing}.`;
      }
    }
  }
  return findModel(catalog, catalog.default)
    ? ""
    : "Choose an available default provider and model.";
}
