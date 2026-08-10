#!/usr/bin/env bash
# Verify that the tracked browser bundle was generated from the current JSX.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ESBUILD="$ROOT/node_modules/.bin/esbuild"
TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT
"$ESBUILD" "$ROOT/app/webgui/app.jsx" \
  --bundle --platform=browser --format=iife --target=es2020 --minify \
  --sourcemap --outfile="$TMP_DIR/app.js" >/dev/null
"$ESBUILD" "$ROOT/node_modules/katex/dist/katex.min.css" \
  --bundle --minify \
  --loader:.woff2=dataurl --loader:.woff=empty --loader:.ttf=empty \
  --outfile="$TMP_DIR/katex.css" >/dev/null
if ! cmp -s "$TMP_DIR/app.js" "$ROOT/app/webgui/app.js" || \
   ! cmp -s "$TMP_DIR/katex.css" "$ROOT/app/webgui/katex.css" || \
   ! test -s "$ROOT/app/webgui/app.js.map" || \
   ! grep -q 'lib/markdown.js' "$ROOT/app/webgui/app.js.map" || \
   ! grep -q 'lib/messages.js' "$ROOT/app/webgui/app.js.map"; then
  echo "Web UI bundle is stale. Run: npm run build:webgui" >&2
  exit 1
fi
echo "✓ Web UI source and generated bundle are in sync"
