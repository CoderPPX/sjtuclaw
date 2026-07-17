#!/usr/bin/env bash
# scripts/build-webgui.sh
#
# Compile app/webgui/app.jsx (JSX) -> app/webgui/app.js (plain JS) with esbuild.
# This replaces the runtime @babel/standalone transpilation that was slow to load.
#
# React, ReactDOM and marked stay as global UMD scripts (loaded via <script> tags
# in index.html), so NO bundling or imports are needed: esbuild only transpiles
# JSX -> React.createElement (classic transform).
#
# Usage:
#   ./scripts/build-webgui.sh          # one-shot build (run after editing app.jsx)
#   ./scripts/build-webgui.sh --watch  # rebuild automatically on every change
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/app/webgui/app.jsx"
OUT="$ROOT/app/webgui/app.js"
ESBUILD="$ROOT/node_modules/.bin/esbuild"

if [ ! -x "$ESBUILD" ]; then
  echo "esbuild not found. Install it with:  npm install" >&2
  exit 1
fi
if [ ! -f "$SRC" ]; then
  echo "source not found: $SRC" >&2
  exit 1
fi

# The .jsx extension auto-applies the JSX loader; no --loader flag needed.
ARGS=(--target=es2020 --minify --sourcemap --outfile="$OUT")
if [ "${1:-}" = "--watch" ]; then
  ARGS+=(--watch)
fi

# Classic JSX transform (default): JSX -> React.createElement, relying on the
# global React from the UMD build. No bundling.
"$ESBUILD" "$SRC" "${ARGS[@]}"

if [ "${1:-}" != "--watch" ]; then
  echo "✓ built $OUT"
fi
