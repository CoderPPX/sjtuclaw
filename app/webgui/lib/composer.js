// Composer sizing stays outside React so the textarea can remain uncontrolled.
// That is important for IME input: React must not rewrite the value while a
// Chinese/Japanese/Korean composition candidate is active.
export const COMPOSER_LIMITS = Object.freeze({
  chat: Object.freeze({ min: 42, max: 152, expandedAt: 48 }),
  session: Object.freeze({ min: 82, max: 236, expandedAt: 0 }),
});

export function resizeComposerTextarea(textarea, mode = "chat", options = {}) {
  if (!textarea) return { height: 0, expanded: mode === "session", scrollable: false };
  const limits = COMPOSER_LIMITS[mode] || COMPOSER_LIMITS.chat;
  const { allowShrink = false, forceMeasure = false } = options;

  // A fixed textarea height already lets scrollHeight grow.  Only temporarily
  // reset it when a deletion may have made it smaller.  Resetting to `auto`
  // for every IME update forces Chromium/Qt WebEngine to lay out the composer
  // twice, which makes a Chinese candidate window visibly jump.
  const previousHeight = Number.parseFloat(textarea.style.height);
  let contentHeight = Math.max(limits.min, Number(textarea.scrollHeight) || limits.min);
  if (forceMeasure || (allowShrink && Number.isFinite(previousHeight) && contentHeight <= previousHeight)) {
    textarea.style.height = "auto";
    contentHeight = Math.max(limits.min, Number(textarea.scrollHeight) || limits.min);
  }
  const height = Math.min(contentHeight, limits.max);
  const scrollable = contentHeight > limits.max;
  const expanded = mode === "session" || height > limits.expandedAt;

  if (textarea.style.height !== `${height}px`) textarea.style.height = `${height}px`;
  textarea.classList.toggle("is-scrollable", scrollable);
  textarea.closest?.(".composer-row")?.classList.toggle("is-expanded", expanded);
  return { height, expanded, scrollable };
}
