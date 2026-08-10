// Composer sizing stays outside React so the textarea can remain uncontrolled.
// That is important for IME input: React must not rewrite the value while a
// Chinese/Japanese/Korean composition candidate is active.
export const COMPOSER_LIMITS = Object.freeze({
  chat: Object.freeze({ min: 42, max: 152, expandedAt: 48 }),
  session: Object.freeze({ min: 82, max: 236, expandedAt: 0 }),
});

export function resizeComposerTextarea(textarea, mode = "chat") {
  if (!textarea) return { height: 0, expanded: mode === "session", scrollable: false };
  const limits = COMPOSER_LIMITS[mode] || COMPOSER_LIMITS.chat;

  // Reset first so scrollHeight can shrink after content is deleted.
  textarea.style.height = "auto";
  const contentHeight = Math.max(limits.min, Number(textarea.scrollHeight) || limits.min);
  const height = Math.min(contentHeight, limits.max);
  const scrollable = contentHeight > limits.max;
  const expanded = mode === "session" || height > limits.expandedAt;

  textarea.style.height = `${height}px`;
  textarea.classList.toggle("is-scrollable", scrollable);
  textarea.closest?.(".composer-row")?.classList.toggle("is-expanded", expanded);
  return { height, expanded, scrollable };
}
