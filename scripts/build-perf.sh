#!/usr/bin/env bash
# scripts/build-perf.sh
#
# Bundle perf/browser/perf-entry.js -> perf/browser/perf-bundle.js with esbuild.
# This bundles the REAL app/webgui/lib/markdown.js (and its node_modules deps)
# so the browser perf harness measures production rendering code.
#
# The output is a dev-only artifact: gitignored, rebuilt on every perf run.
# It lives entirely outside the guarded app.js build (scripts/build-webgui.sh)
# so `npm run check:webgui` is unaffected.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SRC="$ROOT/perf/browser/perf-entry.js"
OUT="$ROOT/perf/browser/perf-bundle.js"
ESBUILD="$ROOT/node_modules/.bin/esbuild"

if [ ! -x "$ESBUILD" ]; then
  echo "esbuild not found. Install it with:  npm install" >&2
  exit 1
fi
if [ ! -f "$SRC" ]; then
  echo "source not found: $SRC" >&2
  exit 1
fi

"$ESBUILD" "$SRC" --bundle --platform=browser --format=iife \
  --target=es2020 --minify --outfile="$OUT"

echo "✓ built $OUT"
