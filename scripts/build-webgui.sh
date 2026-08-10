#!/usr/bin/env bash
# scripts/build-webgui.sh
#
# Compile app/webgui/app.jsx (JSX) -> app/webgui/app.js with esbuild.
# Runtime dependencies (React, ReactDOM, marked and the local syntax
# highlighter) are bundled into the browser asset so the Web UI does not depend
# on third-party CDNs at runtime.
#
# Usage:
#   ./scripts/build-webgui.sh          # one-shot build (run after editing app.jsx)
#   ./scripts/build-webgui.sh --watch  # rebuild automatically on every change
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/app/webgui/app.jsx"
OUT="$ROOT/app/webgui/app.js"
KATEX_SRC="$ROOT/node_modules/katex/dist/katex.min.css"
KATEX_OUT="$ROOT/app/webgui/katex.css"
ESBUILD="$ROOT/node_modules/.bin/esbuild"

if [ ! -x "$ESBUILD" ]; then
  echo "esbuild not found. Install it with:  npm install" >&2
  exit 1
fi
if [ ! -f "$SRC" ]; then
  echo "source not found: $SRC" >&2
  exit 1
fi
if [ ! -f "$KATEX_SRC" ]; then
  echo "KaTeX CSS not found. Install dependencies with: npm install" >&2
  exit 1
fi

# Vendor KaTeX styling into one local CSS asset. WOFF2 fonts are embedded so
# the runtime remains self-contained and does not require node_modules or a CDN.
"$ESBUILD" "$KATEX_SRC" --bundle --minify \
  --loader:.woff2=dataurl --loader:.woff=empty --loader:.ttf=empty \
  --outfile="$KATEX_OUT"

# The .jsx extension auto-applies the JSX loader; no --loader flag needed.
ARGS=(--bundle --platform=browser --format=iife --target=es2020 --minify --sourcemap --outfile="$OUT")
if [ "${1:-}" = "--watch" ]; then
  ARGS+=(--watch)
fi

# Bundle all imports into one browser-ready local script.
"$ESBUILD" "$SRC" "${ARGS[@]}"

if [ "${1:-}" != "--watch" ]; then
  echo "✓ built $OUT and $KATEX_OUT"
fi
