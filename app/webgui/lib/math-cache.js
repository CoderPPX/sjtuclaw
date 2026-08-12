// app/webgui/lib/math-cache.js
//
// Phase 3 (prompts/markdown.md §19-§22): only-complete-math rendering + a
// bounded LRU cache of KaTeX HTML output.
//
// The ONLY incomplete-math case that makes KaTeX emit a parse-error span is an
// unclosed block $$...$$ at EOF (verified: unclosed inline $, \(, \[ produce no
// math token at all). We detect it with a source-level state machine (§19.1)
// and neutralize the opening $$ so the plugin renders the raw latex instead of
// error-falling-back on every flush. The renderer-rule wrappers then cache
// complete-math output (spec §21) keyed by `d|latex` / `i|latex`.

export const KATEX_CACHE_LIMIT = 300;

/**
 * Bounded LRU cache for KaTeX renderToString output.
 * @param {number} limit
 * @returns {{ get: (key: string) => string|undefined,
 *             set: (key: string, value: string) => void,
 *             clear: () => void,
 *             size: () => number }}
 */
export function createKatexCache(limit = KATEX_CACHE_LIMIT) {
  const map = new Map();
  return {
    get(key) {
      if (!map.has(key)) return undefined;
      const value = map.get(key);
      map.delete(key); // touch -> MRU
      map.set(key, value);
      return value;
    },
    set(key, value) {
      if (map.has(key)) map.delete(key);
      map.set(key, value);
      if (map.size > limit) map.delete(map.keys().next().value);
    },
    clear() {
      map.clear();
    },
    size() {
      return map.size;
    },
  };
}

/**
 * Spec §19.1 source-level math state machine.
 * States: TEXT / INLINE_MATH / BLOCK_MATH / CODE (fence) / INLINE_CODE.
 * Conservative: errs toward `incompleteBlock=true` (an unnecessary
 * neutralization shows raw latex — never wrong math, never an error).
 * @param {string} source
 * @returns {{hasMath: boolean, incompleteBlock: boolean, blockOpenIdx: number}}
 */
export function scanMath(source) {
  let inFence = false;
  let fenceChar = "";
  let inInlineCode = false;
  let inBlockMath = false;
  let hasMath = false;
  let blockOpenIdx = -1;
  let i = 0;
  const n = source.length;
  while (i < n) {
    const ch = source[i];
    if (inFence) {
      if (ch === fenceChar && source.startsWith(fenceChar.repeat(3), i)) {
        let j = i + 3;
        while (j < n && source[j] === fenceChar) j++;
        inFence = false;
        i = j;
      } else {
        i++;
      }
      continue;
    }
    if (inInlineCode) {
      if (ch === "`") inInlineCode = false;
      i++;
      continue;
    }
    if (inBlockMath) {
      if (source.startsWith("$$", i)) {
        inBlockMath = false;
        hasMath = true;
        i += 2;
      } else {
        i++;
      }
      continue;
    }
    // TEXT state
    if (source.startsWith("```", i) || source.startsWith("~~~", i)) {
      inFence = true;
      fenceChar = source[i];
      i += 3;
      continue;
    }
    if (ch === "`") {
      // Inline code only when a closing backtick exists on the same line;
      // markdown-it renders an unclosed ` as literal text, and treating it as
      // open would swallow a later ``` fence (e.g. in malformed streaming).
      const lineEnd = source.indexOf("\n", i);
      const close = source.indexOf("`", i + 1);
      if (close !== -1 && (lineEnd === -1 || close < lineEnd)) {
        inInlineCode = true;
        i++;
        continue;
      }
      i++; // unclosed backtick: literal text
      continue;
    }
    if (source.startsWith("$$", i)) {
      inBlockMath = true;
      hasMath = true;
      blockOpenIdx = i;
      i += 2;
      continue;
    }
    if (ch === "$" || (ch === "\\" && i + 1 < n && "()[]".includes(source[i + 1]))) {
      hasMath = true; // inline math candidate (no error risk when unclosed)
    }
    i++;
  }
  return { hasMath, incompleteBlock: inBlockMath, blockOpenIdx };
}

/**
 * Escape the opening $$ of an unclosed block-math region so the katex plugin
 * treats it as literal text (renders the raw latex, no parse-error span).
 * @param {string} source
 * @param {number} openIdx index of the opening $$
 * @returns {string}
 */
export function neutralizeIncompleteMath(source, openIdx) {
  if (openIdx < 0) return source;
  return source.slice(0, openIdx) + "\\$\\$" + source.slice(openIdx + 2);
}

/**
 * Wrap markdown-it's math renderer rules with a bounded LRU cache. Cache key is
 * `d|latex` / `i|latex` (display/inline + content, spec §21). Wrapper hooks:
 * onKatex(latex, ms, displayMode), onMathCacheHit, onMathCacheMiss.
 * @param {import("markdown-it").MarkdownIt} md
 * @param {{onKatex?: Function, onMathCacheHit?: Function, onMathCacheMiss?: Function}} hooks
 * @param {{get: Function, set: Function}} cache
 */
export function installMathRendererWrappers(md, hooks, cache) {
  const origBlock = md.renderer.rules.math_block;
  const origInline = md.renderer.rules.math_inline;
  md.renderer.rules.math_block = function (tokens, idx, options, env, self) {
    const latex = tokens[idx].content;
    const key = "d|" + latex;
    const hit = cache.get(key);
    if (hit !== undefined) {
      if (hooks.onMathCacheHit) hooks.onMathCacheHit();
      return hit;
    }
    const start = performance.now();
    const html = origBlock.call(self, tokens, idx, options, env, self);
    const ms = performance.now() - start;
    if (hooks.onKatex) hooks.onKatex(latex, ms, true);
    if (hooks.onMathCacheMiss) hooks.onMathCacheMiss();
    cache.set(key, html);
    return html;
  };
  md.renderer.rules.math_inline = function (tokens, idx, options, env, self) {
    const latex = tokens[idx].content;
    const key = "i|" + latex;
    const hit = cache.get(key);
    if (hit !== undefined) {
      if (hooks.onMathCacheHit) hooks.onMathCacheHit();
      return hit;
    }
    const start = performance.now();
    const html = origInline.call(self, tokens, idx, options, env, self);
    const ms = performance.now() - start;
    if (hooks.onKatex) hooks.onKatex(latex, ms, false);
    if (hooks.onMathCacheMiss) hooks.onMathCacheMiss();
    cache.set(key, html);
    return html;
  };
}
