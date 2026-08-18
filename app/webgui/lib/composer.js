// Composer sizing stays outside React so the textarea can remain uncontrolled.
// That is important for IME input: React must not rewrite the value while a
// Chinese/Japanese/Korean composition candidate is active.
export const COMPOSER_LIMITS = Object.freeze({
  // Chat switches to the bottom-controls layout after it wraps, then grows to
  // roughly six lines. The measurement below always uses compact width so the
  // layout change cannot feed back into the line count.
  chat: Object.freeze({ min: 42, max: 176, expandedAt: 48 }),
  // Session is intentionally expanded from the start and leaves room for
  // several lines of instructions before falling back to an inner scrollbar.
  session: Object.freeze({ min: 112, max: 240, expandedAt: 0 }),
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
  const row = textarea.closest?.(".composer-row");
  const wasExpanded = mode === "chat" && Boolean(row?.classList?.contains?.("is-expanded"));

  // Chat's expanded layout gives the textarea a different width. Temporarily
  // measure at compact width, then restore the previous layout before applying
  // the final state. Otherwise a long line can alternate between one and two
  // wrapped lines while Backspace is pressed.
  if (wasExpanded) row.classList.remove("is-expanded");
  let contentHeight;
  if (mode === "chat" || forceMeasure || (allowShrink && Number.isFinite(previousHeight) && Number(textarea.scrollHeight) <= previousHeight)) {
    textarea.style.height = "auto";
    contentHeight = Math.max(limits.min, Number(textarea.scrollHeight) || limits.min);
  } else {
    contentHeight = Math.max(limits.min, Number(textarea.scrollHeight) || limits.min);
  }
  if (wasExpanded) row.classList.add("is-expanded");
  const height = Math.min(contentHeight, limits.max);
  const scrollable = contentHeight > limits.max;
  const expanded = mode === "session" || height > limits.expandedAt;

  if (textarea.style.height !== `${height}px`) textarea.style.height = `${height}px`;
  textarea.classList.toggle("is-scrollable", scrollable);
  textarea.closest?.(".composer-row")?.classList.toggle("is-expanded", expanded);
  return { height, expanded, scrollable };
}
