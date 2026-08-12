#!/usr/bin/env bash
# scripts/build-katex-chunk.sh
#
# Build the lazily-loaded KaTeX chunk: app/webgui/lib/katex-entry.js ->
# app/webgui/katex-chunk.js (ESM, minified). markdown.js dynamic-imports this
# chunk at runtime when math content is first detected, so no-math users never
# download KaTeX (~270KB) or its fonts.
#
# The output is committed (like katex.css) and guarded by check-webgui-bundle.sh.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/app/webgui/lib/katex-entry.js"
OUT="$ROOT/app/webgui/katex-chunk.js"
ESBUILD="$ROOT/node_modules/.bin/esbuild"

if [ ! -x "$ESBUILD" ]; then
  echo "esbuild not found. Install it with:  npm install" >&2
  exit 1
fi
if [ ! -f "$SRC" ]; then
  echo "source not found: $SRC" >&2
  exit 1
fi

# ESM format so it can be loaded with dynamic import() from the IIFE app.js.
"$ESBUILD" "$SRC" --bundle --platform=browser --format=esm \
  --target=es2020 --minify --outfile="$OUT"

echo "✓ built $OUT ($(wc -c < "$OUT") bytes)"
