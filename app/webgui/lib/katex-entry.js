// app/webgui/lib/katex-entry.js
//
// Separate esbuild entry for the KaTeX chunk (app/webgui/katex-chunk.js).
// app/webgui/lib/markdown.js imports this chunk lazily (dynamic import of the
// runtime-derived /static/katex-chunk.js URL) the first time math content is
// detected, so no-math users never download KaTeX.
//
// Keeping the plugin export here (instead of importing it in markdown.js)
// guarantees esbuild does not pull katex into the main app.js bundle.
export { katex as markdownItKatex } from "@mdit/plugin-katex";
